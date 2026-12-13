"""Benefits balance: how much of the deductible and out-of-pocket maximum is used."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select

from app.db.models import Accumulator, Member, Plan
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register
from app.services.cost_sharing import Accumulators, money

ZERO = Decimal("0.00")


class NoArgs(BaseModel):
    """A tool that takes no arguments."""


def _load_balance_record(
    ctx: ToolContext, member: Member
) -> tuple[Plan, Decimal, Decimal, Accumulators, Accumulator | None]:
    """The member's plan, amounts used, and what is left this plan year."""
    plan = ctx.db.get(Plan, member.plan_id)
    if plan is None:
        raise LookupError(f"member's plan {member.plan_id} is missing")
    row = ctx.db.scalar(
        select(Accumulator)
        .where(
            Accumulator.member_id == member.member_id,
            Accumulator.plan_year == plan.year,
        )
        .order_by(Accumulator.plan_year.desc())
        .limit(1)
    )
    deductible_used = money(row.deductible_used) if row else ZERO
    oop_used = money(row.oop_used) if row else ZERO
    left = Accumulators(
        deductible_left=money(max(plan.deductible_ind - deductible_used, ZERO)),
        oop_left=money(max(plan.oop_max_ind - oop_used, ZERO)),
    )
    return plan, deductible_used, oop_used, left, row


def load_balance(ctx: ToolContext, member: Member) -> tuple[Plan, Decimal, Decimal, Accumulators]:
    plan, deductible_used, oop_used, left, row = _load_balance_record(ctx, member)
    if row is None:
        raise LookupError("No accumulator record for the member's plan year.")
    return plan, deductible_used, oop_used, left


def get_benefits_balance(ctx: ToolContext, _: NoArgs) -> ToolResult:
    """Return the member's deductible and out-of-pocket progress."""
    if ctx.member is None:
        return ToolResult(ok=False, error="This is only available to members.")
    plan, deductible_used, oop_used, left, row = _load_balance_record(ctx, ctx.member)
    return ToolResult(
        ok=True,
        data={
            "plan": plan.name,
            "plan_type": plan.plan_type,
            "metal_level": plan.metal_level,
            "plan_year": plan.year,
            "balance_source": (
                "Member accumulator record"
                if row
                else "Unavailable; no accumulator record for this plan year"
            ),
            "accumulator_year": row.plan_year if row else None,
            "balance_computed_at": (
                row.computed_at.isoformat() if row and row.computed_at else None
            ),
            "deductible": f"${plan.deductible_ind:,.2f}",
            "deductible_used": f"${deductible_used:,.2f}" if row else None,
            "deductible_left": f"${left.deductible_left:,.2f}" if row else None,
            "out_of_pocket_maximum": f"${plan.oop_max_ind:,.2f}",
            "out_of_pocket_used": f"${oop_used:,.2f}" if row else None,
            "out_of_pocket_left": f"${left.oop_left:,.2f}" if row else None,
        },
    )


register(
    Tool(
        name="get_benefits_balance",
        description=(
            "The member's plan name, deductible and out-of-pocket maximum, "
            "and how much of each is used and left this year."
        ),
        args_model=NoArgs,
        roles=frozenset({"member"}),
        handler=get_benefits_balance,
    )
)
