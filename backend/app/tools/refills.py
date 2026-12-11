"""Member-specific medication refill schedules."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.db.models import Refill
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register


class RefillArgs(BaseModel):
    """Refill lookup takes no member-supplied arguments."""

    model_config = ConfigDict(extra="forbid")


def get_my_refills(
    ctx: ToolContext,
    _: RefillArgs,
) -> ToolResult:
    """Return only the authenticated member's refill schedules."""

    if ctx.member is None:
        return ToolResult(
            ok=False,
            error="This is only available to members.",
        )

    rows = ctx.db.scalars(
        select(Refill)
        .where(Refill.member_id == ctx.member.member_id)
        .order_by(Refill.next_due, Refill.id)
    ).all()

    today = date.today()
    refills = []

    for row in rows:
        days_until_due = (row.next_due - today).days

        if days_until_due < 0:
            status = "overdue"
        elif days_until_due == 0:
            status = "due_today"
        elif days_until_due <= 7:
            status = "due_soon"
        else:
            status = "upcoming"

        refills.append(
            {
                "drug_name": row.drug_name,
                "last_fill": row.last_fill.isoformat(),
                "next_due": row.next_due.isoformat(),
                "days_until_due": days_until_due,
                "status": status,
            }
        )

    return ToolResult(
        ok=True,
        data={
            "refills": refills,
            "count": len(refills),
            "due_soon_count": sum(
                1 for item in refills if item["status"] in ("overdue", "due_today", "due_soon")
            ),
            "notice": (
                "These are recorded refill schedules, "
                "not medication or dosing instructions. "
                "Confirm refill availability with your pharmacy."
            ),
        },
    )


register(
    Tool(
        name="get_my_refills",
        description=(
            "Retrieve the authenticated member's medication "
            "refill dates, overdue refills and upcoming reminders. "
            "Use for questions about when a medication refill is due. "
            "Do not provide dosing advice."
        ),
        args_model=RefillArgs,
        roles=frozenset({"member"}),
        handler=get_my_refills,
    )
)
