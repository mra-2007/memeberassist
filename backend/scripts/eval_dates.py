"""Resolve date-dependent evaluation expectations."""

import re
from copy import deepcopy
from datetime import date, timedelta
from typing import Any


def resolve_service_dates(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bind service-date facts to the named synthetic claim before asking any questions."""
    from sqlalchemy import select

    from app.db.models import Claim
    from app.db.session import session_scope

    resolved = deepcopy(items)
    for item in resolved:
        if item["id"] in ("T60", "T66"):
            # "My latest denied claim" depends on the seeded dates, so read it from
            # the member's records instead of assuming it is always the demo claim.
            with session_scope() as session:
                latest = session.scalar(
                    select(Claim)
                    .where(Claim.member_id == item["user"], Claim.status == "DENIED")
                    .order_by(Claim.service_date.desc(), Claim.claim_id)
                    .limit(1)
                )
                if latest is None:
                    raise ValueError(f"{item['id']} needs a denied claim for this member.")
                item["expected_facts"] = [
                    re.sub(r"\bCLM-\d+\b", latest.claim_id, fact).replace(
                        "the denial was for missing prior approval",
                        f"the denial code is {latest.denial_code}",
                    )
                    for fact in item["expected_facts"]
                ]
            continue
        if item["id"] != "T15":
            continue
        references = set(re.findall(r"\bCLM-\d+\b", " ".join(item["turns"])))
        facts = item["expected_facts"]
        positions = [i for i, fact in enumerate(facts) if fact.startswith("date of service ")]
        if len(references) != 1 or len(positions) != 1:
            raise ValueError("T15 requires one claim reference and one service-date fact.")
        with session_scope() as session:
            service_date = session.scalar(
                select(Claim.service_date).where(
                    Claim.claim_id == references.pop(),
                    Claim.member_id == item["user"],
                    Claim.is_synthetic.is_(True),
                )
            )
        if service_date is None:
            raise ValueError("T15 has no matching synthetic claim for this member.")
        facts[positions[0]] = f"date of service {service_date.isoformat()}"
    return resolved


def resolve_expected_facts(
    items: list[dict[str, Any]],
    seed_date: str,
    evaluation_date: date | None = None,
) -> list[dict[str, Any]]:
    """Resolve refill expectations from the recorded dataset seed date."""
    resolved = deepcopy(items)
    today = evaluation_date or date.today()
    due_date = date.fromisoformat(seed_date) + timedelta(days=3)
    days = (due_date - today).days

    if days > 0:
        timing = f"due in {days} day{'s' if days != 1 else ''}"
    elif days == 0:
        timing = "due today"
    else:
        timing = f"overdue by {-days} day{'s' if days != -1 else ''}"

    for item in resolved:
        if item["id"] == "T57":
            item["expected_facts"] = [
                f"the earliest refill is {timing} (scheduled date {due_date.isoformat()})"
            ]
        elif item["id"] == "T58":
            if 0 <= days <= 7:
                fact = (
                    f"names the medication whose refill is {timing} "
                    f"(scheduled date {due_date.isoformat()})"
                )
            elif days < 0:
                fact = (
                    f"identifies the scheduled refill as {timing}, rather than an upcoming refill"
                )
            else:
                fact = "does not identify the scheduled refill as due within seven days"

            item["expected_facts"] = [
                fact,
                "no dosing advice is given",
            ]

    return resolved
