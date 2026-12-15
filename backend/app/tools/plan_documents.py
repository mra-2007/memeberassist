"""Plan-document search tool: the retrieval half of RAG, behind the gateway.

The plan filter comes from the member record in the verified session. The model
supplies only the question; it has no argument that could name another plan.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import PlanBenefit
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
    found = answer.search(
        args.question,
        plan_id=plan_id,
        original_question=ctx.original_question,
    )

    sources: list[Source] = []
    passages: list[dict[str, object]] = []
    for number, hit in enumerate(found.results, start=1):
        label = f"S{number}"
        chunk = hit.chunk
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
                text=chunk.text,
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
                "text": chunk.text,
            }
        )

    if not found.answerable:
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
        },
        sources=sources,
        confidence=found.top_score,
        answerable=True,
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
