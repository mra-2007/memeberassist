"""Claim tools: one claim's status and denial reason, and the member's claim list.

**Authorization lives in the query.** Every lookup filters on the member id from
the verified session. A claim that belongs to someone else and a claim that does
not exist produce the *same* "not found" answer, so the reply cannot be used to
discover which claim ids exist.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.db.models import Claim, PaRequest, ProcedurePrice, Provider
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register
from app.services import pa
from app.tools.reference import code_benefits, icd10_titles

NOT_FOUND = "I couldn't find that claim on your account."
MEMBERS_ONLY = "This is only available to members."

_DENIAL_NEXT_STEPS = {
    "PA_MISSING": (
        "Ask the doctor's office that ordered the service to submit a prior authorization "
        "request (they can ask for a retroactive review), or file an internal appeal."
    ),
    "OUT_OF_NETWORK": (
        "Check whether the provider was in your plan's network on the service date; "
        "if you had no in-network option, you can file an internal appeal."
    ),
    "NOT_COVERED": (
        "Your plan lists this service as not covered. You can ask for a written explanation "
        "or file an internal appeal if you believe it should be covered."
    ),
    "DUPLICATE": (
        "This looks like a second submission of a claim already processed. "
        "Ask the provider's billing office to confirm whether it was sent twice."
    ),
}


class GetClaimArgs(BaseModel):
    """Arguments for ``get_claim``."""

    claim_ref: str | None = Field(
        default=None, description="the claim id or its placeholder, e.g. <CLAIM_1>"
    )
    which: Literal["latest", "latest_denied"] | None = Field(
        default=None,
        description='use "latest" or "latest_denied" when the member gives no claim id',
    )


class ListClaimsArgs(BaseModel):
    """Arguments for ``list_my_claims``."""

    status: Literal["PAID", "DENIED", "PENDING"] | None = Field(
        default=None, description='filter by status: "PAID", "DENIED" or "PENDING"'
    )
    limit: int = Field(default=5, ge=1, le=10, description="how many, newest first")

    @field_validator("status", mode="before")
    @classmethod
    def _normalise_status(cls, value: object) -> object:
        """Accept the casing a model actually sends, e.g. "denied" or "Denied"."""
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str):
            return value.strip().upper()
        return value


def _procedure_name(ctx: ToolContext, code: str) -> str:
    mapping = code_benefits().get(code)
    if mapping and mapping.notes:
        return mapping.notes
    price = ctx.db.scalar(select(ProcedurePrice).where(ProcedurePrice.hcpcs_code == code).limit(1))
    return price.description if price else "Procedure"


def _claim_view(ctx: ToolContext, claim: Claim, *, detailed: bool) -> dict[str, Any]:
    view: dict[str, Any] = {
        "claim_id": claim.claim_id,
        "service_date": claim.service_date.isoformat(),
        "procedure_code": claim.hcpcs_code,
        "procedure": _procedure_name(ctx, claim.hcpcs_code),
        "status": claim.status,
        "you_owe": f"${claim.member_resp:,.2f}",
    }
    if not detailed:
        if claim.denial_code:
            view["denial_code"] = claim.denial_code
        return view

    provider = ctx.db.get(Provider, claim.provider_npi)
    titles = icd10_titles()
    view.update(
        {
            "claim_processed": claim.status in ("PAID", "DENIED"),
            "eob_availability": "Not established by the claim record.",
            "setting": claim.place_of_service,
            "provider": provider.name if provider else "Provider on file",
            "provider_in_network": provider.in_network if provider else None,
            "diagnoses": [
                {"code": code, "meaning": titles.get(code, "")}
                for code in (claim.icd10_codes or [])
            ],
            "billed": f"${claim.billed:,.2f}",
            "plan_allowed": f"${claim.allowed:,.2f}",
            "plan_paid": f"${claim.plan_paid:,.2f}",
            "applied_to_deductible": f"${claim.applied_to_deductible:,.2f}",
            "prior_authorization_on_file": claim.pa_id,
        }
    )
    if claim.pa_id:
        authorization = ctx.db.scalar(
            select(PaRequest).where(
                PaRequest.pa_id == claim.pa_id,
                PaRequest.member_id == claim.member_id,
            )
        )
        if authorization is not None:
            view["related_prior_authorization"] = pa.pa_view(authorization)

    if claim.status == "DENIED" and claim.denial_code == "PA_MISSING":
        pending = ctx.db.scalars(
            select(PaRequest)
            .where(
                PaRequest.member_id == claim.member_id,
                PaRequest.hcpcs_code == claim.hcpcs_code,
                PaRequest.status == "PENDING",
            )
            .order_by(PaRequest.submitted_at.desc())
            .limit(5)
        ).all()

        if pending:
            view["pending_authorizations_for_same_procedure"] = [
                pa.pa_view(request) for request in pending
            ]
            view["authorization_relationship_note"] = (
                "These pending requests concern the same procedure, "
                "but are not necessarily linked to this denied claim."
            )

    if claim.status == "DENIED":
        view["denial_code"] = claim.denial_code
        view["denial_reason"] = claim.denial_reason
        view["what_you_can_do"] = _DENIAL_NEXT_STEPS.get(
            claim.denial_code or "",
            "You can file an internal appeal or ask to speak with a person.",
        )
        if view.get("pending_authorizations_for_same_procedure"):
            view["what_you_can_do"] = (
                "Contact the ordering provider to complete the missing "
                "documents on the existing pending authorization and confirm "
                "whether it applies to this claim. Ask about retroactive "
                "review or an internal appeal before the deadline."
            )
        view["appeal_deadline"] = (
            "Internal appeals must generally be filed within 180 days of the denial notice."
        )
    return view


def get_claim(ctx: ToolContext, args: GetClaimArgs) -> ToolResult:
    """Return one of the member's own claims."""
    if ctx.member is None:
        return ToolResult(ok=False, error=MEMBERS_ONLY)
    query = select(Claim).where(Claim.member_id == ctx.member.member_id)
    if args.claim_ref:
        query = query.where(Claim.claim_id == args.claim_ref.strip().upper())
    elif args.which == "latest_denied":
        query = query.where(Claim.status == "DENIED")
    claim = ctx.db.scalar(query.order_by(Claim.service_date.desc(), Claim.claim_id).limit(1))
    if claim is None:
        return ToolResult(ok=False, error=NOT_FOUND)
    return ToolResult(ok=True, data={"claim": _claim_view(ctx, claim, detailed=True)})


def list_my_claims(ctx: ToolContext, args: ListClaimsArgs) -> ToolResult:
    """Return the member's most recent claims."""
    if ctx.member is None:
        return ToolResult(ok=False, error=MEMBERS_ONLY)
    query = select(Claim).where(Claim.member_id == ctx.member.member_id)
    if args.status:
        query = query.where(Claim.status == args.status)
    claims = ctx.db.scalars(
        query.order_by(Claim.service_date.desc(), Claim.claim_id).limit(args.limit)
    ).all()
    return ToolResult(
        ok=True,
        data={
            "claims": [_claim_view(ctx, claim, detailed=False) for claim in claims],
            "count": len(claims),
        },
    )


register(
    Tool(
        name="get_claim",
        description=(
            "One of the member's own claims: status, amounts, diagnosis and procedure, "
            "and the denial reason with next steps if it was denied."
        ),
        args_model=GetClaimArgs,
        roles=frozenset({"member"}),
        handler=get_claim,
    )
)
register(
    Tool(
        name="list_my_claims",
        description="The member's recent claims, newest first.",
        args_model=ListClaimsArgs,
        roles=frozenset({"member"}),
        handler=list_my_claims,
    )
)
