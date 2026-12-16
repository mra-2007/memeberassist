"""Plan matchmaker: what this year's care would have cost under each available plan.

Pure arithmetic, no language model. The member's own claims for the plan year
are replayed, in service-date order, under every plan on file for the same
year and state, starting each plan from a fresh deductible and out-of-pocket
maximum. The rules are the ones the claims were settled with
(``scripts/make_synthetic_data.adjudicate``):

* a provider's network flag decides the tier;
* an HMO or EPO plan does not pay for out-of-network care, so the member owes
  the full charge;
* a benefit the plan does not cover is the member's in full and counts toward
  neither limit;
* otherwise ``cost_sharing.settle`` (in network) or
  ``cost_sharing.settle_out_of_network`` (with the balance bill) works out
  the member's share, and the limits carry forward from claim to claim.

Claims denied for a missing prior authorization or as duplicates are left
out: those depend on paperwork, not on the plan's design. Claims denied as out
of network or not covered stay in, because another plan might pay them.

Monthly premiums are not in the data, so the comparison is out-of-pocket cost
only and says so. Past use does not predict next year's.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Claim, Member, Plan, Provider
from app.services.cost_sharing import (
    Accumulators,
    money,
    settle,
    settle_out_of_network,
)
from app.services.what_if import rule_for
from app.tools.reference import code_benefits

ZERO = Decimal("0.00")
NETWORK_RESTRICTED = frozenset({"HMO", "EPO"})
#: Denials that come from paperwork rather than plan design; never re-priced.
PROCESS_DENIALS = ("PA_MISSING", "DUPLICATE")


class PlanMatchError(Exception):
    """The comparison cannot be made; the message is safe to show."""


def _claims(db: Session, member: Member, year: int, today: dt.date) -> list[Claim]:
    rows = db.scalars(
        select(Claim)
        .where(
            Claim.member_id == member.member_id,
            Claim.service_date >= dt.date(year, 1, 1),
            Claim.service_date <= today,
        )
        .order_by(Claim.service_date, Claim.claim_id)
    ).all()
    return [
        c
        for c in rows
        if not (c.status == "DENIED" and c.denial_code in PROCESS_DENIALS)
        and c.hcpcs_code in code_benefits()
    ]


def reprice(
    db: Session, plan: Plan, claims: list[Claim], in_network: dict[str, bool]
) -> dict[str, Any]:
    """Replay ``claims`` under ``plan`` from a fresh plan year."""
    left = Accumulators(deductible_left=plan.deductible_ind, oop_left=plan.oop_max_ind)
    member_total = plan_total = ZERO
    not_paid = 0
    for claim in claims:
        benefit = code_benefits()[claim.hcpcs_code].benefit_name
        tier = "in_network" if in_network.get(claim.provider_npi, False) else "out_of_network"
        rule = rule_for(db, plan.plan_id, benefit, tier)
        allowed = money(claim.allowed)
        billed = money(max(claim.billed, claim.allowed))
        if (tier == "out_of_network" and plan.plan_type.upper() in NETWORK_RESTRICTED) or (
            not rule.is_covered
        ):
            member_total += billed
            not_paid += 1
            continue
        if tier == "in_network":
            result = settle(allowed, rule, left)
            pays, applied, counts = (
                result.member_pays,
                result.applied_to_deductible,
                result.member_pays,
            )
            plan_pays = result.plan_pays
        else:
            out = settle_out_of_network(allowed, billed, rule, left)
            pays, applied, counts = (
                out.member_pays,
                out.applied_to_deductible,
                out.counts_toward_oop,
            )
            plan_pays = out.plan_pays
        member_total += pays
        plan_total += plan_pays
        left = Accumulators(
            deductible_left=money(max(left.deductible_left - applied, ZERO)),
            oop_left=money(max(left.oop_left - counts, ZERO)),
        )
    return {
        "plan_id": plan.plan_id,
        "name": plan.name,
        "issuer": plan.issuer,
        "metal_level": plan.metal_level,
        "plan_type": plan.plan_type,
        "deductible": str(money(plan.deductible_ind)),
        "oop_max": str(money(plan.oop_max_ind)),
        "hsa_eligible": plan.hsa_eligible,
        "you_would_pay": str(money(member_total)),
        "plan_would_pay": str(money(plan_total)),
        "claims_not_paid": not_paid,
        "deductible_met": left.deductible_left == ZERO,
        "oop_max_reached": left.oop_left == ZERO,
    }


def current_date() -> dt.date:
    """Today's date; a function so the API tests can pin it."""
    return dt.date.today()


def match(db: Session, member: Member, *, today: dt.date | None = None) -> dict[str, Any]:
    """Every same-year plan, cheapest first, with this member's claims re-priced."""
    today = today or current_date()
    current = db.get(Plan, member.plan_id)
    if current is None:
        raise PlanMatchError("Your plan details are not on file yet.")
    claims = _claims(db, member, current.year, today)
    if not claims:
        raise PlanMatchError(
            "You have no claims this plan year yet, so there is nothing to compare."
        )
    plans = db.scalars(
        select(Plan).where(Plan.year == current.year, Plan.state == current.state)
    ).all()
    npis = {c.provider_npi for c in claims}
    in_network = {
        p.npi: p.in_network for p in db.scalars(select(Provider).where(Provider.npi.in_(npis)))
    }
    rows = [reprice(db, plan, claims, in_network) for plan in plans]
    for row in rows:
        row["is_current"] = row["plan_id"] == current.plan_id
    rows.sort(key=lambda r: (Decimal(r["you_would_pay"]), not r["is_current"], r["name"]))
    current_row = next(r for r in rows if r["is_current"])
    current_cost = Decimal(current_row["you_would_pay"])
    for row in rows:
        row["difference"] = str(money(Decimal(row["you_would_pay"]) - current_cost))
    best = rows[0]
    saving = money(current_cost - Decimal(best["you_would_pay"]))
    return {
        "plan_year": current.year,
        "as_of": today.isoformat(),
        "claims_compared": len(claims),
        "first_service": claims[0].service_date.isoformat(),
        "last_service": claims[-1].service_date.isoformat(),
        "current_plan_id": current.plan_id,
        "best_plan_id": best["plan_id"],
        "current_is_best": best["is_current"] or saving == ZERO,
        "saving": str(saving),
        "plans": rows,
        "notes": [
            "Out-of-pocket cost only: monthly premiums are not in our data, so add them "
            "before choosing a plan.",
            "Your claims this year, replayed under each plan's real cost sharing from a fresh "
            "deductible. Claims denied for missing paperwork are left out.",
            "Last year's care does not predict next year's. This is a guide, not advice.",
        ],
    }
