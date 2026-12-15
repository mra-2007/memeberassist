"""Cost what-if: "if I have N of these visits at this price, what do I pay?"

Pure arithmetic, no language model. Every visit is settled by
``app.services.cost_sharing.settle`` — the same function that settles claims
and powers ``estimate_cost`` — and the member's remaining deductible and
out-of-pocket maximum carry from one visit to the next, so the series shows
exactly when the deductible is met and when the out-of-pocket cap stops all
further cost.

Inputs:

* the member's plan rule for the service's benefit category, in network
  (CMS Marketplace filings);
* the member's remaining deductible and out-of-pocket maximum (accumulator);
* a price per visit: the Medicare benchmark from the CMS fee schedules by
  default, or a price the member types in (for example a quote from their
  provider).

Nothing is written to the database; the stored balances never change.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Accumulator, Member, Plan, PlanBenefit, ProcedurePrice
from app.services.cost_sharing import Accumulators, BenefitRule, money, settle
from app.tools.reference import code_benefits

ZERO = Decimal("0.00")
MAX_VISITS = 24
MAX_PRICE = Decimal("50000.00")
NETWORK = "in_network"


class WhatIfError(Exception):
    """The what-if cannot be worked out; the message is safe to show."""


@dataclass(frozen=True, slots=True)
class Service:
    """One service the member can pick, with its benchmark price."""

    code: str
    name: str
    benefit_name: str
    setting: str
    benchmark: Decimal
    price_basis: str


def rule_for(db: Session, plan_id: str, benefit_name: str, tier: str = NETWORK) -> BenefitRule:
    """The plan's cost sharing for one benefit; "not covered" when the filing omits it."""
    row = db.scalar(
        select(PlanBenefit).where(
            PlanBenefit.plan_id == plan_id,
            PlanBenefit.benefit_name == benefit_name,
            PlanBenefit.network_tier == tier,
        )
    )
    if row is None:
        return BenefitRule(
            benefit_name, tier, None, None, False, False, "Not listed in this plan's filing"
        )
    return BenefitRule(
        benefit_name=row.benefit_name,
        network_tier=row.network_tier,
        copay=row.copay,
        coinsurance=row.coinsurance,
        after_deductible=row.after_deductible,
        is_covered=row.is_covered,
        display_text=row.display_text,
    )


def services(db: Session) -> list[Service]:
    """Every mapped service that has a real CMS benchmark price, by name."""
    prices: dict[str, list[ProcedurePrice]] = {}
    for row in db.scalars(select(ProcedurePrice).order_by(ProcedurePrice.data_year.desc())):
        prices.setdefault(row.hcpcs_code, []).append(row)
    found: list[Service] = []
    for code, mapping in code_benefits().items():
        rows = prices.get(code)
        if not rows:
            continue
        price = next((p for p in rows if p.place_of_service == mapping.place_of_service), rows[0])
        found.append(
            Service(
                code=code,
                name=mapping.notes or price.description,
                benefit_name=mapping.benefit_name,
                setting=price.place_of_service,
                benchmark=money(price.avg_allowed),
                price_basis=f"Medicare average allowed amount, {price.data_year} ({price.source})",
            )
        )
    return sorted(found, key=lambda s: s.name.lower())


def _balances(db: Session, member: Member, plan: Plan) -> Accumulators:
    row = db.scalar(
        select(Accumulator).where(
            Accumulator.member_id == member.member_id, Accumulator.plan_year == plan.year
        )
    )
    if row is None:
        raise WhatIfError("Your deductible and out-of-pocket balances aren't on file yet.")
    return Accumulators(
        deductible_left=money(max(plan.deductible_ind - row.deductible_used, ZERO)),
        oop_left=money(max(plan.oop_max_ind - row.oop_used, ZERO)),
    )


def simulate(
    price: Decimal, rule: BenefitRule, start: Accumulators, visits: int
) -> list[dict[str, Any]]:
    """Settle ``visits`` services one after another, carrying the balances forward."""
    left = start
    series: list[dict[str, Any]] = []
    for number in range(1, visits + 1):
        result = settle(price, rule, left)
        counts_to_oop = ZERO if result.not_covered else result.member_pays
        left = Accumulators(
            deductible_left=money(max(left.deductible_left - result.applied_to_deductible, ZERO)),
            oop_left=money(max(left.oop_left - counts_to_oop, ZERO)),
        )
        series.append(
            {
                "visit": number,
                "you_pay": str(result.member_pays),
                "to_deductible": str(result.applied_to_deductible),
                "plan_pays": str(result.plan_pays),
                "deductible_left_after": str(left.deductible_left),
                "oop_left_after": str(left.oop_left),
                "oop_capped": result.oop_capped,
            }
        )
    return series


def what_if(
    db: Session,
    member: Member,
    *,
    code: str,
    visits: int,
    price: Decimal | None = None,
) -> dict[str, Any]:
    """The member's cost for ``visits`` of one service at one price per visit."""
    if not 1 <= visits <= MAX_VISITS:
        raise WhatIfError(f"Choose between 1 and {MAX_VISITS} visits.")
    if price is not None and not ZERO <= price <= MAX_PRICE:
        raise WhatIfError("Enter a price between $0 and $50,000.")
    service = next((s for s in services(db) if s.code == code), None)
    if service is None:
        raise WhatIfError("I don't have a price for that service.")
    plan = db.get(Plan, member.plan_id)
    if plan is None:
        raise WhatIfError("Your plan details are not on file yet.")
    start = _balances(db, member, plan)
    rule = rule_for(db, plan.plan_id, service.benefit_name)
    if rule.kind == "unpriced":
        raise WhatIfError(
            "Your plan covers this, but its filing doesn't state a copay or coinsurance, "
            "so I can't work out your share."
        )
    per_visit = money(price) if price is not None else service.benchmark

    series = simulate(per_visit, rule, start, visits)
    total_you = sum((Decimal(v["you_pay"]) for v in series), ZERO)
    total_plan = sum((Decimal(v["plan_pays"]) for v in series), ZERO)
    deductible_met_at = next(
        (v["visit"] for v in series if Decimal(v["deductible_left_after"]) == ZERO), None
    )
    oop_reached_at = next(
        (v["visit"] for v in series if Decimal(v["oop_left_after"]) == ZERO), None
    )
    return {
        "service": {
            "code": service.code,
            "name": service.name,
            "benefit": service.benefit_name,
            "setting": service.setting,
            "benchmark": str(service.benchmark),
            "price_basis": service.price_basis,
        },
        "plan": {"name": plan.name, "year": plan.year},
        "rule": {
            "text": rule.display_text,
            "kind": rule.kind,
            "covered": rule.is_covered,
            "network": NETWORK,
        },
        "price_per_visit": str(per_visit),
        "price_is_benchmark": price is None,
        "visits": visits,
        "start": {
            "deductible_left": str(start.deductible_left),
            "oop_left": str(start.oop_left),
        },
        "series": series,
        "total": {
            "cost": str(money(per_visit * visits)),
            "you_pay": str(money(total_you)),
            "plan_pays": str(money(total_plan)),
        },
        "deductible_met_at_visit": None if start.deductible_left == ZERO else deductible_met_at,
        "oop_reached_at_visit": oop_reached_at,
        "disclaimer": (
            "An estimate, not a bill: in-network cost sharing from your plan's filing applied to "
            "the price per visit. Your provider's actual charge and your plan's contracted rate "
            "may differ. Your stored balances are not changed."
        ),
    }
