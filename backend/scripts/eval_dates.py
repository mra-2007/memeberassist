"""Resolve date-dependent evaluation expectations."""

from copy import deepcopy
from datetime import date, timedelta
from typing import Any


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
                f"the earliest refill is {timing} "
                f"(scheduled date {due_date.isoformat()})"
            ]
        elif item["id"] == "T58":
            if 0 <= days <= 7:
                fact = (
                    f"names the medication whose refill is {timing} "
                    f"(scheduled date {due_date.isoformat()})"
                )
            elif days < 0:
                fact = (
                    f"identifies the scheduled refill as {timing}, "
                    "rather than an upcoming refill"
                )
            else:
                fact = "does not identify the scheduled refill as due within seven days"

            item["expected_facts"] = [
                fact,
                "no dosing advice is given",
            ]

    return resolved
