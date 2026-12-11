"""Appeal-letter tool: draft an internal appeal for one of the member's denied claims.

The claim is looked up under the member from the verified session, exactly as
``get_claim`` does, so another member's claim is "not found". The letter itself
is drafted with placeholders and stored masked; see ``app.services.appeals``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Claim
from app.gateway.tool_registry import Source, Tool, ToolContext, ToolResult, register
from app.services import appeals
from app.tools.claims import MEMBERS_ONLY, NOT_FOUND


class DraftAppealArgs(BaseModel):
    """Arguments for ``draft_appeal_letter``."""

    claim_ref: str | None = Field(
        default=None, description="the claim id or its placeholder, e.g. <CLAIM_1>"
    )
    which: Literal["latest_denied"] | None = Field(
        default=None, description='use "latest_denied" when the member gives no claim id'
    )


def draft_appeal_letter(ctx: ToolContext, args: DraftAppealArgs) -> ToolResult:
    """Draft and store an appeal letter; return where the member can download it."""
    if ctx.member is None:
        return ToolResult(ok=False, error=MEMBERS_ONLY)
    query = select(Claim).where(Claim.member_id == ctx.member.member_id)
    if args.claim_ref:
        query = query.where(Claim.claim_id == args.claim_ref.strip().upper())
    else:
        query = query.where(Claim.status == "DENIED")
    claim = ctx.db.scalar(query.order_by(Claim.service_date.desc(), Claim.claim_id).limit(1))
    if claim is None:
        return ToolResult(ok=False, error=NOT_FOUND)
    if claim.status != "DENIED":
        return ToolResult(
            ok=False, error="That claim was not denied, so there is nothing to appeal."
        )
    if claim.denial_code not in appeals.APPEALABLE:
        return ToolResult(
            ok=False,
            error=(
                "This denial looks like a duplicate submission. That is usually fixed by the "
                "provider's billing office rather than by an appeal."
            ),
        )

    from app.rag import answer

    try:
        parts = appeals.gather(ctx.db, ctx.member, claim, search=answer.search)
        body, model = appeals.draft_body(parts)
    except appeals.AppealError as error:
        return ToolResult(ok=False, error=str(error))

    letter = appeals.save(
        ctx.db,
        user_id=ctx.user.id,
        claim=claim,
        conversation_id=ctx.conversation_id,
        body_masked=body,
        citations=parts.citations,
        model_used=model,
    )
    sources = [
        Source(
            label=c.label, title=c.title, section=c.section, page=c.page, url=c.url, doc_id=c.doc_id
        )
        for c in parts.citations
    ]
    return ToolResult(
        ok=True,
        data={
            "appeal_letter": {
                "letter_id": letter.id,
                "claim_id": claim.claim_id,
                "denial_code": claim.denial_code,
                "asks_the_plan_to": parts.facts["I_ask_the_plan_to"],
                "deadline": (
                    f"Internal appeals must generally be filed within "
                    f"{appeals.APPEAL_WINDOW_DAYS} days of the denial notice."
                ),
                "downloads": {
                    "pdf": f"/api/appeals/{letter.id}/pdf",
                    "docx": f"/api/appeals/{letter.id}/docx",
                },
                "before_sending": (
                    "Download the letter, check the details, sign it, and send it to the "
                    "appeals address on the denial notice with a copy of that notice. A "
                    "supporting letter from the provider, if the member can get one, makes "
                    "the appeal stronger and can be added to the Word version."
                ),
            }
        },
        sources=sources,
    )


register(
    Tool(
        name="draft_appeal_letter",
        description=(
            "Draft a formal internal-appeal letter for one of the member's denied claims, "
            "citing the plan documents, and give PDF and Word download links."
        ),
        args_model=DraftAppealArgs,
        roles=frozenset({"member"}),
        handler=draft_appeal_letter,
    )
)
