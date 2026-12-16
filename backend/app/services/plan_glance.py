"""My plan at a glance: one read-only summary of the signed-in member's plan year.

Everything here is a database read plus plain date and money arithmetic. There
is no language model in this path, so nothing is masked or sent anywhere; the
member sees only their own rows, chosen by the member id on their verified
session.

What each card is, named plainly:

* **Deductible and out-of-pocket progress** — the plan's real limits (CMS
  Marketplace data) against the member's accumulator row for the plan year.
* **Year to date** — totals over the member's claims since 1 January.
* **Open prior authorizations** — requests still ``PENDING`` or ``NEEDS_INFO``.
* **Appeal deadlines** — denied claims the member can still appeal. The
  180-day internal-appeal window is the ACA rule already quoted by the claims
  tool. The denial notice date is not stored, so the countdown starts at the
  service date: the earliest the notice could be, which makes the count
  conservative (the real deadline is never earlier than the one shown).
* **Refills** — overdue and upcoming refills, with the same thresholds as the
  refill tool.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Accumulator, AppealLetter, Claim, Member, PaRequest, Plan, Refill
from app.tools.reference import code_benefits

#: Internal appeals must generally be filed within 180 days of the denial notice.
APPEAL_WINDOW_DAYS = 180
#: Countdowns at or under this many days are shown as urgent.
APPEAL_URGENT_DAYS = 30
#: Denial reasons an appeal can address; duplicates are a billing-office fix.
APPEALABLE_CODES = ("PA_MISSING", "OUT_OF_NETWORK", "NOT_COVERED")
#: Refills further away than this are left off the glance.
REFILL_HORIZON_DAYS = 30
OPEN_PA_STATUSES = ("PENDING", "NEEDS_INFO")

ZERO = Decimal("0.00")
CENT = Decimal("0.01")

_DENIAL_LABELS = {
    "PA_MISSING": "No prior authorization on file",
    "OUT_OF_NETWORK": "Out-of-network provider",
    "NOT_COVERED": "Service not covered by the plan",
}


class GlanceError(Exception):
    """The glance cannot be built; the message is safe to show."""


def _money(value: Decimal | None) -> str:
    return str((value or ZERO).quantize(CENT))


def _short_date(iso: str) -> str:
    """'2026-12-18' -> 'Dec 18' (no platform-specific strftime flags)."""
    day = dt.date.fromisoformat(iso)
    return f"{day:%b} {day.day}"


def _dollars(value: str) -> str:
    return f"${Decimal(value):,.2f}"


def _meter(limit: Decimal, used: Decimal) -> dict[str, Any]:
    """Used, left and percent for one limit. Percent is capped at 100."""
    used = min(max(used, ZERO), limit) if limit > 0 else max(used, ZERO)
    left = max(limit - used, ZERO)
    percent = 100.0 if limit <= 0 else round(float(used / limit * 100), 1)
    return {
        "limit": _money(limit),
        "used": _money(used),
        "left": _money(left),
        "percent": min(percent, 100.0),
        "met": limit <= 0 or used >= limit,
    }


def _procedure(code: str) -> str:
    """Plain procedure name from the verified code table (same wording as PA status)."""
    mapping = code_benefits().get(code)
    return (mapping.notes if mapping and mapping.notes else None) or f"Procedure {code}"


def refill_status(days_until_due: int) -> str:
    """Same thresholds as ``get_my_refills``."""
    if days_until_due < 0:
        return "overdue"
    if days_until_due == 0:
        return "due_today"
    if days_until_due <= 7:
        return "due_soon"
    return "upcoming"


def _plan_card(plan: Plan) -> dict[str, Any]:
    return {
        "name": plan.name,
        "issuer": plan.issuer,
        "metal_level": plan.metal_level,
        "plan_type": plan.plan_type,
        "year": plan.year,
        "hsa_eligible": plan.hsa_eligible,
        "source": plan.source,
    }


def _balances(db: Session, member: Member, plan: Plan) -> dict[str, Any]:
    row = db.scalar(
        select(Accumulator).where(
            Accumulator.member_id == member.member_id, Accumulator.plan_year == plan.year
        )
    )
    if row is None:
        return {"available": False, "deductible": None, "out_of_pocket": None, "as_of": None}
    return {
        "available": True,
        "deductible": _meter(plan.deductible_ind, row.deductible_used),
        "out_of_pocket": _meter(plan.oop_max_ind, row.oop_used),
        "as_of": row.computed_at.isoformat() if row.computed_at else None,
    }


def _year_to_date(db: Session, member: Member, year: int, today: dt.date) -> dict[str, Any]:
    start = dt.date(year, 1, 1)
    rows = db.execute(
        select(
            Claim.status,
            func.count(),
            func.coalesce(func.sum(Claim.billed), 0),
            func.coalesce(func.sum(Claim.plan_paid), 0),
            func.coalesce(func.sum(Claim.member_resp), 0),
        )
        .where(
            Claim.member_id == member.member_id,
            Claim.service_date >= start,
            Claim.service_date <= today,
        )
        .group_by(Claim.status)
    ).all()
    counts = dict.fromkeys(("PAID", "PENDING", "DENIED"), 0)
    billed = plan_paid = member_paid = ZERO
    for status, count, billed_sum, paid_sum, resp_sum in rows:
        counts[status] = int(count)
        billed += Decimal(str(billed_sum))
        plan_paid += Decimal(str(paid_sum))
        member_paid += Decimal(str(resp_sum))
    return {
        "claims": sum(counts.values()),
        "paid": counts["PAID"],
        "pending": counts["PENDING"],
        "denied": counts["DENIED"],
        "billed": _money(billed),
        "plan_paid": _money(plan_paid),
        "you_owe": _money(member_paid),
    }


def _open_pas(db: Session, member: Member, today: dt.date) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(PaRequest)
        .where(
            PaRequest.member_id == member.member_id,
            PaRequest.status.in_(OPEN_PA_STATUSES),
        )
        .order_by(PaRequest.submitted_at.desc())
    ).all()
    items = []
    for row in rows:
        submitted = row.submitted_at.date() if row.submitted_at else None
        items.append(
            {
                "pa_id": row.pa_id,
                "procedure": _procedure(row.hcpcs_code),
                "procedure_code": row.hcpcs_code,
                "status": row.status,
                "submitted": submitted.isoformat() if submitted else None,
                "days_waiting": (today - submitted).days if submitted else None,
                "missing_items": list(row.missing_items or []),
            }
        )
    return items


def _appeals(db: Session, member: Member, user_id: int, today: dt.date) -> list[dict[str, Any]]:
    denied = db.scalars(
        select(Claim)
        .where(
            Claim.member_id == member.member_id,
            Claim.status == "DENIED",
            Claim.denial_code.in_(APPEALABLE_CODES),
        )
        .order_by(Claim.service_date.desc())
    ).all()
    drafted = set(
        db.scalars(
            select(AppealLetter.claim_id).where(
                AppealLetter.user_id == user_id,
                AppealLetter.claim_id.in_([c.claim_id for c in denied]),
            )
        )
    )
    items: list[dict[str, Any]] = []
    for claim in denied:
        deadline = claim.service_date + dt.timedelta(days=APPEAL_WINDOW_DAYS)
        days_left = (deadline - today).days
        if days_left < 0:
            continue
        items.append(
            {
                "claim_id": claim.claim_id,
                "procedure": _procedure(claim.hcpcs_code),
                "service_date": claim.service_date.isoformat(),
                "amount": _money(claim.billed),
                "denial_code": claim.denial_code,
                "denial_label": _DENIAL_LABELS.get(claim.denial_code or "", "Denied"),
                "deadline": deadline.isoformat(),
                "days_left": days_left,
                "window_days": APPEAL_WINDOW_DAYS,
                "urgent": days_left <= APPEAL_URGENT_DAYS,
                "letter_drafted": claim.claim_id in drafted,
            }
        )
    items.sort(key=lambda item: int(item["days_left"]))
    return items


def _refills(db: Session, member: Member, today: dt.date) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Refill)
        .where(
            Refill.member_id == member.member_id,
            Refill.next_due <= today + dt.timedelta(days=REFILL_HORIZON_DAYS),
        )
        .order_by(Refill.next_due, Refill.id)
    ).all()
    items = []
    for row in rows:
        days = (row.next_due - today).days
        items.append(
            {
                "drug_name": row.drug_name,
                "last_fill": row.last_fill.isoformat(),
                "next_due": row.next_due.isoformat(),
                "days_supply": row.days_supply,
                "days_until_due": days,
                "status": refill_status(days),
            }
        )
    return items


def _next_steps(glance: dict[str, Any]) -> list[dict[str, str]]:
    """Plain rules that turn the cards into a short to-do list, most urgent first.

    Each step carries a question the member can send to the assistant in one tap.
    """
    steps: list[dict[str, str]] = []
    for appeal in glance["appeals"]:
        if not appeal["letter_drafted"]:
            steps.append(
                {
                    "kind": "appeal",
                    "tone": "urgent" if appeal["urgent"] else "normal",
                    "title": f"Appeal {appeal['claim_id']} within {appeal['days_left']} days",
                    "ask": f"Draft an appeal letter for claim {appeal['claim_id']}.",
                }
            )
    for request in glance["prior_authorizations"]:
        if request["status"] == "NEEDS_INFO" or request["missing_items"]:
            steps.append(
                {
                    "kind": "prior_authorization",
                    "tone": "urgent",
                    "title": f"{request['pa_id']} is waiting on documents from your doctor",
                    "ask": f"What is missing on prior authorization {request['pa_id']}?",
                }
            )
    for refill in glance["refills"]:
        if refill["status"] in ("overdue", "due_today", "due_soon"):
            steps.append(
                {
                    "kind": "refill",
                    "tone": "urgent" if refill["status"] == "overdue" else "normal",
                    "title": (
                        f"Refill {refill['drug_name']}"
                        + (
                            " (overdue)"
                            if refill["status"] == "overdue"
                            else f" by {_short_date(refill['next_due'])}"
                        )
                    ),
                    "ask": "When are my medication refills due?",
                }
            )
    balances = glance["balances"]
    if balances["available"] and not balances["deductible"]["met"]:
        steps.append(
            {
                "kind": "deductible",
                "tone": "normal",
                "title": (
                    f"{_dollars(balances['deductible']['left'])} left before your deductible is met"
                ),
                "ask": "What is my remaining deductible?",
            }
        )
    order = {"urgent": 0, "normal": 1}
    return sorted(steps, key=lambda step: order[step["tone"]])


def current_date() -> dt.date:
    """Today's date; a function so the API tests can pin it."""
    return dt.date.today()


def build_glance(
    db: Session, member: Member, *, user_id: int, today: dt.date | None = None
) -> dict[str, Any]:
    """The whole glance for one member. ``today`` is injectable for tests."""
    today = today or current_date()
    plan = db.get(Plan, member.plan_id)
    if plan is None:
        raise GlanceError("Your plan details are not on file yet.")
    glance: dict[str, Any] = {
        "as_of": today.isoformat(),
        "plan": _plan_card(plan),
        "balances": _balances(db, member, plan),
        "year_to_date": _year_to_date(db, member, plan.year, today),
        "prior_authorizations": _open_pas(db, member, today),
        "appeals": _appeals(db, member, user_id, today),
        "refills": _refills(db, member, today),
        "is_synthetic": bool(member.is_synthetic),
        "notes": {
            "appeal_deadline": (
                "Internal appeals must generally be filed within 180 days of the denial "
                "notice. The notice date is not on file, so the countdown starts at the "
                "service date; your real deadline is never earlier than the one shown."
            ),
            "refills": "Recorded refill schedules, not dosing instructions.",
        },
    }
    glance["next_steps"] = _next_steps(glance)
    return glance
