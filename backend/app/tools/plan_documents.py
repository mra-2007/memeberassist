"""Plan-document search tool: the retrieval half of RAG, behind the gateway.

The plan filter comes from the member record in the verified session. The model
supplies only the question; it has no argument that could name another plan.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import PlanBenefit
from app.gateway.masking import mask_text
from app.gateway.tool_registry import Source, Tool, ToolContext, ToolResult, register
from app.rag import answer


class SearchArgs(BaseModel):
    """Arguments for ``search_plan_documents``."""

    question: str = Field(
        min_length=3, max_length=400, description="a complete, standalone question"
    )


def search_plan_documents(ctx: ToolContext, args: SearchArgs) -> ToolResult:
    """Search the member's plan documents and the shared guidance documents."""
    plan_id = ctx.member.plan_id if ctx.member else None
    # Tool dispatch resolves placeholders for record lookups. A search query
    # stays masked, including when it contains an identifier from a follow-up.
    question = mask_text(args.question, ctx.vault, deny_list=ctx.deny_list).text
    found = answer.search(
        question,
        plan_id=plan_id,
        original_question=ctx.original_question,
    )

    sources: list[Source] = []
    passages: list[dict[str, object]] = []
    selected_ids = set(found.evidence_chunks.values())
    hits = (
        found.results
        if found.answerable
        else [hit for hit in found.results if hit.chunk.chunk_id in selected_ids]
    )
    evidence_labels: dict[str, str] = {}
    for number, hit in enumerate(hits, start=1):
        label = f"S{number}"
        chunk = hit.chunk
        evidence_labels.update(
            (topic, label)
            for topic, chunk_id in found.evidence_chunks.items()
            if chunk_id == chunk.chunk_id
        )
        sources.append(
            Source(
                label=label,
                title=chunk.title,
                section=chunk.section,
                page=chunk.page,
                url=chunk.source_url,
                doc_id=chunk.doc_id,
                score=hit.rerank_score,
                found_by=hit.found_by,
            )
        )
        passages.append(
            {
                "label": label,
                "document": chunk.title,
                "evidence_scope": (
                    "member_plan"
                    if plan_id and plan_id != "ALL" and chunk.plan_id == plan_id
                    else "shared_guidance"
                ),
                "section": chunk.section,
                "page": chunk.page,
                "text": answer.NON_EMERGENCY_TRAVEL.sub(
                    lambda match: " ".join(match[0].split()), chunk.text
                )
                if evidence_labels.get(answer.RELATED_EXCLUSION) == label
                else chunk.text,
            }
        )

    if not found.usable:
        return ToolResult(
            ok=False,
            error="Nothing in the member's plan documents answers this.",
            sources=[],
            confidence=found.top_score,
            answerable=False,
            data={"searched_for": found.expanded_query},
        )
    benefit_rules = []

    if plan_id and found.matched_benefits:
        rows = ctx.db.scalars(
            select(PlanBenefit).where(
                PlanBenefit.plan_id == plan_id,
                PlanBenefit.benefit_name.in_(found.matched_benefits),
            )
        ).all()

        benefit_rules = [
            {
                "benefit": row.benefit_name,
                "network": row.network_tier,
                "rule": row.display_text,
                "after_deductible": row.after_deductible,
                "coinsurance_fraction": (
                    str(row.coinsurance) if row.coinsurance is not None else None
                ),
                "covered_in_filing": row.is_covered,
            }
            for row in rows
        ]

    return ToolResult(
        ok=True,
        data={
            "passages": passages,
            "searched_for": found.expanded_query,
            "verified_benefit_rules": benefit_rules,
            "evidence_by_topic": evidence_labels,
            "topics_without_direct_match": [
                topic for topic in found.requested_evidence if topic not in evidence_labels
            ],
        },
        sources=sources,
        confidence=found.top_score,
        answerable=found.answerable,
    )


register(
    Tool(
        name="search_plan_documents",
        description=(
            "Search the member's own plan documents (benefits, cost sharing, exclusions, prior "
            "authorization rules) and shared guidance (glossary, appeals, FAQs). Use for any "
            "question about what is covered or how insurance works."
        ),
        args_model=SearchArgs,
        roles=frozenset({"member", "agent", "provider"}),
        handler=search_plan_documents,
    )
)
