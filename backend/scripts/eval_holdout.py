"""Private, opt-in evaluation inputs. No answer or retrieval data is used here."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.config import EVAL_DIR
from app.db.models import (
    Accumulator,
    Claim,
    Member,
    PaRequest,
    Plan,
    PlanBenefit,
    ProcedurePrice,
    Refill,
)
from app.db.session import session_scope
from app.gateway.completeness import rule_text
from app.tools.plan_benefits import rule_view
from scripts.eval_harness import HERO, load_yaml

HOLDOUT = EVAL_DIR / "holdout.yaml"
PLAN = "47501TX0040002"
SIZE = 50
#: Short names used in the expected facts (``{in_dme}``, ``{out_dme}``) and the
#: benefit category in the CMS filing each stands for.
BENEFIT_KEYS = {
    "dme": "Durable Medical Equipment",
    "snf": "Skilled Nursing Facility",
    "hospice": "Hospice Services",
    "ambulance": "Emergency Transportation/Ambulance",
    "inpatient": "Inpatient Hospital Services (e.g., Hospital Stay)",
    "xray": "X-rays and Diagnostic Imaging",
    "lab": "Laboratory Outpatient and Professional Services",
    "preventive": "Preventive Care/Screening/Immunization",
    "urgent": "Urgent Care Centers or Facilities",
    "pcp": "Primary Care Visit to Treat an Injury or Illness",
    "er": "Emergency Room Services",
}
PRICED_CODES = ("70551", "71046", "72148")


def load_holdout() -> list[dict[str, Any]]:
    """Reject incomplete, reordered or foreign definitions before any database reset."""
    items = load_yaml(HOLDOUT)
    if [row.get("id") for row in items] != [f"H{i:02d}" for i in range(1, SIZE + 1)]:
        raise ValueError(f"Holdout requires H01 through H{SIZE} exactly once in order.")
    for row in items:
        if (
            row.get("user") != HERO
            or not row.get("expected_facts")
            or not row.get("turns")
            or any(src["doc_id"] != f"sbc_{PLAN}" for src in row["expected_sources"])
        ):
            raise ValueError("Holdout definitions do not match the member and plan.")
    return items


def _bound_values(db: Any, plan: Plan, balance: Accumulator) -> dict[str, str]:
    """Rates, prices and record values the later questions are graded against."""
    values: dict[str, str] = {}
    for key, benefit in BENEFIT_KEYS.items():
        rows = db.scalars(
            select(PlanBenefit).where(
                PlanBenefit.plan_id == PLAN, PlanBenefit.benefit_name == benefit
            )
        ).all()
        for row in rows:
            tier = "in" if row.network_tier == "in_network" else "out"
            values[f"{tier}_{key}"] = rule_text(rule_view(row)) or row.display_text
        if f"in_{key}" not in values:
            raise ValueError(f"The filing has no in-network rule for {benefit}.")
    deductible_left = plan.deductible_ind - balance.deductible_used
    for code in PRICED_CODES:
        price = db.scalar(
            select(ProcedurePrice.avg_allowed).where(
                ProcedurePrice.hcpcs_code == code, ProcedurePrice.place_of_service == "office"
            )
        )
        if price is None or price > deductible_left:
            raise ValueError(f"Holdout pricing assumptions changed for {code}.")
        values[f"price_{code}"] = f"${price:,.2f}"
    claim = db.get(Claim, "CLM-4521")
    refill = db.scalar(
        select(Refill).where(Refill.member_id == HERO).order_by(Refill.next_due, Refill.id).limit(1)
    )
    if claim is None or claim.member_id != HERO or refill is None:
        raise ValueError("Holdout claim or refill assumptions changed. Verify the seed.")
    values.update(
        deductible_used=f"${balance.deductible_used:,.2f}",
        deductible_left=f"${deductible_left:,.2f}",
        oop_used=f"${balance.oop_used:,.2f}",
        oop_left=f"${plan.oop_max_ind - balance.oop_used:,.2f}",
        hero_date=claim.service_date.isoformat(),
        hero_owes=f"${claim.member_resp:,.2f}",
        first_drug=refill.drug_name,
        first_due=refill.next_due.isoformat(),
    )
    return values


def resolve_holdout(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Verify the price assumptions and bind changing facts to this seed, before chat."""
    with session_scope() as db:
        member = db.get(Member, HERO)
        plan = db.get(Plan, PLAN)
        if not member or not member.is_synthetic or member.plan_id != PLAN or not plan:
            raise ValueError("Holdout requires its original synthetic member and SBC.")
        balance = db.scalar(
            select(Accumulator).where(
                Accumulator.member_id == HERO,
                Accumulator.plan_year == plan.year,
                Accumulator.is_synthetic.is_(True),
            )
        )
        if not balance:
            raise ValueError("Missing holdout accumulator.")
        remaining = min(
            plan.deductible_ind - balance.deductible_used,
            plan.oop_max_ind - balance.oop_used,
        )
        # Each scenario starts from the same balances. Neither crosses a cost-sharing limit.
        for code, benefit, quantity, rate in (
            ("74177", "Imaging (CT/PET Scans, MRIs)", 1, Decimal("300.27")),
            ("99213", "Primary Care Visit to Treat an Injury or Illness", 2, Decimal("95.19")),
        ):
            prices = db.scalars(
                select(ProcedurePrice.avg_allowed).where(
                    ProcedurePrice.hcpcs_code == code, ProcedurePrice.place_of_service == "office"
                )
            ).all()
            rule = db.scalar(
                select(PlanBenefit).where(
                    PlanBenefit.plan_id == PLAN,
                    PlanBenefit.benefit_name == benefit,
                    PlanBenefit.network_tier == "in_network",
                )
            )
            if (
                prices != [rate]
                or remaining < quantity * rate
                or not rule
                or not rule.is_covered
                or not rule.after_deductible
                or rule.coinsurance != Decimal("0.40")
            ):
                raise ValueError("Holdout pricing assumptions changed. Verify the seed.")
        claims = db.scalars(
            select(Claim).where(
                Claim.member_id == HERO, Claim.is_synthetic.is_(True), Claim.status == "PENDING"
            )
        ).all()
        pa = db.get(PaRequest, "PA-889")
        if len(claims) != 1 or (
            not pa
            or not pa.is_synthetic
            or pa.member_id != HERO
            or pa.status != "PENDING"
            or pa.hcpcs_code != "73721"
            or pa.decided_at is not None
        ):
            raise ValueError("Holdout claim or authorization assumptions changed. Verify the seed.")
        values = _bound_values(db, plan, balance) | {
            "submitted_date": pa.submitted_at.date().isoformat(),
            "pending_claim": claims[0].claim_id,
            "pending_code": claims[0].hcpcs_code,
        }
    resolved = deepcopy(items)
    for row in resolved:
        row["expected_facts"] = [fact.format_map(values) for fact in row["expected_facts"]]
    return resolved
