"""Query expansion and the answerability decision for document questions.

This closes the gap measured in Phase 2 (docs/evaluation.md): members say
"physiotherapy" or "knee MRI" while the plan's Summary of Benefits prices
"Outpatient Rehabilitation Services" and "Imaging (CT/PET Scans, MRIs)", so the
right row was never retrieved. The verified Phase 1 tables bridge the two
vocabularies: `procedure_synonyms.csv` maps the member's words to a procedure
code and `code_to_benefit.csv` maps the code to the benefit category the plan
prices. The benefit category is appended to the search query.

The expansion is a lookup in verified tables, not a model. Retrieval itself
(`app/rag/retrieve.py`) and the confidence threshold (`app/rag/confidence.py`)
are unchanged.

Heavy imports (the embedding model, the vector store) are deferred to the first
search so that importing the tool registry stays cheap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.tools.reference import code_benefits, match_procedures

if TYPE_CHECKING:
    from app.rag.retrieve import Retrieved


@dataclass(frozen=True)
class SearchOutcome:
    """Retrieved passages and whether they may be used to answer.

    Attributes:
        results: Reranked chunks, best first.
        answerable: The confidence check's verdict.
        top_score: The top reranker score behind that verdict.
        expanded_query: The query actually searched, for the Security view.
        matched_benefits: Benefit categories added by expansion.
    """

    results: list[Retrieved]
    answerable: bool
    top_score: float
    expanded_query: str
    matched_benefits: tuple[str, ...] = ()


def expand_query(question: str) -> tuple[str, tuple[str, ...]]:
    """Append the plan's benefit-category wording for any procedure named.

    Returns:
        The expanded query and the benefit categories that were added.
    """
    benefits: list[str] = []
    for code in match_procedures(question):
        benefit = code_benefits()[code].benefit_name
        if benefit not in benefits:
            benefits.append(benefit)
    if not benefits:
        return question, ()
    return f"{question} ({'; '.join(benefits[:2])})", tuple(benefits[:2])


def search(question: str, *, plan_id: str | None) -> SearchOutcome:
    """Retrieve passages for a question under one member's plan.

    Args:
        question: A standalone question.
        plan_id: The plan from the verified session.
    """
    from app.rag.confidence import confidence_verdict
    from app.rag.retrieve import retrieve

    expanded, benefits = expand_query(question)
    results = retrieve(expanded, plan_id=plan_id)
    verdict = confidence_verdict(results)
    return SearchOutcome(
        results=results,
        answerable=verdict.answerable,
        top_score=verdict.top_score,
        expanded_query=expanded,
        matched_benefits=benefits,
    )
