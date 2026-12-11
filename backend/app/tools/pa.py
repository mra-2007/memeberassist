"""Prior-authorization tools: PA status (members and providers), eligibility (providers).

Who may see what comes from the verified session: a member sees only their own
requests; a provider sees only members linked to their NPI. A request outside
that scope is "not found", whatever id the model passes.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.db.models import PaRequest
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register
from app.services import pa

PA_NOT_FOUND = "I couldn't find that prior authorization request."


class PaStatusArgs(BaseModel):
    """Arguments for ``get_pa_status``."""

    pa_ref: str | None = Field(
        default=None, description="the PA id or its placeholder, e.g. <PA_1>"
    )
    which: Literal["latest"] | None = Field(
        default=None, description='use "latest" when no PA id is given'
    )


def get_pa_status(ctx: ToolContext, args: PaStatusArgs) -> ToolResult:
    """Status and missing documentation of a prior authorization request."""
    visible = pa.visible_pas(ctx.db, ctx.user)
    if args.pa_ref:
        wanted = args.pa_ref.strip().upper()
        found: PaRequest | None = next((p for p in visible if p.pa_id == wanted), None)
    else:
        found = visible[0] if visible else None
    if found is None:
        return ToolResult(ok=False, error=PA_NOT_FOUND)
    return ToolResult(ok=True, data={"prior_authorization": pa.pa_view(found)})


class EligibilityArgs(BaseModel):
    """Arguments for ``check_eligibility``."""

    member_ref: str = Field(
        description="the patient's member id or its placeholder, e.g. <MEMBER_ID_1>"
    )


def check_eligibility(ctx: ToolContext, args: EligibilityArgs) -> ToolResult:
    """Coverage facts for one of the provider's linked patients."""
    try:
        member = pa.linked_member(ctx.db, ctx.user, args.member_ref)
    except pa.PaError as error:
        return ToolResult(ok=False, error=str(error))
    return ToolResult(
        ok=True,
        data={"member_id": member.member_id, "eligibility": pa.eligibility(ctx.db, member)},
    )


register(
    Tool(
        name="get_pa_status",
        description=(
            "Status of a prior authorization (pre-approval) request and any missing "
            "documentation. Members see their own; providers see their linked patients'."
        ),
        args_model=PaStatusArgs,
        roles=frozenset({"member", "provider"}),
        handler=get_pa_status,
    )
)
register(
    Tool(
        name="check_eligibility",
        description=(
            "For providers: whether a linked patient's coverage is active, their plan, and "
            "deductible and out-of-pocket left."
        ),
        args_model=EligibilityArgs,
        roles=frozenset({"provider"}),
        handler=check_eligibility,
    )
)
