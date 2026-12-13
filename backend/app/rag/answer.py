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


def expand_query(question: str, *, original_question: str = "") -> tuple[str, tuple[str, ...]]:
    """Append the plan's benefit-category wording for any procedure named.

    Returns:
        The expanded query and the benefit categories that were added.
    """
    benefits: list[str] = []
    codes = list(dict.fromkeys(match_procedures(question) + match_procedures(original_question)))
    for code in codes:
        benefit = code_benefits()[code].benefit_name
        if benefit not in benefits:
            benefits.append(benefit)
    if not benefits:
        return question, ()
    selected = tuple(benefits[:2])
    missing = [b for b in selected if b.lower() not in question.lower()]
    expanded = f"{question} ({'; '.join(missing)})" if missing else question
    return expanded, selected


def search(
    question: str,
    *,
    plan_id: str | None,
    top_k: int = 5,
    bm25_index=None,
    original_question: str = "",
) -> SearchOutcome:
    """Retrieve passages for a question under one member's plan.

    Args:
        question: A standalone question.
        plan_id: The plan from the verified session.
    """
    from app.rag.confidence import confidence_verdict
    from app.rag.retrieve import retrieve

    expanded, benefits = expand_query(question, original_question=original_question)
    results = retrieve(expanded, plan_id=plan_id, top_k=top_k, bm25_index=bm25_index)

    # Confidence must use scores from the same question.
    # Benefit-only fallback searches supplement evidence, not confidence.
    verdict = confidence_verdict(results)

    for benefit in benefits[:1]:
        if not plan_id or plan_id == "ALL" or top_k < 2:
            break

        phrase = benefit.lower().removeprefix("outpatient ")

        def relevant(hit, phrase=phrase):
            return hit.chunk.plan_id == plan_id and phrase in hit.chunk.text.lower()

        if any(relevant(hit) for hit in results):
            continue

        candidates = retrieve(
            benefit,
            plan_id=plan_id,
            top_k=max(top_k, 10),
            bm25_index=bm25_index,
        )

        existing = {hit.chunk.chunk_id for hit in results}
        matches = [
            hit for hit in candidates if relevant(hit) and hit.chunk.chunk_id not in existing
        ]

        if matches:
            results = results[: top_k - 1] + matches[:1]

    # Therapy limits may be documented under a related benefit.
    limit_question = f"{question} {original_question}".lower()

    if (
        plan_id
        and plan_id != "ALL"
        and top_k >= 3
        and "Outpatient Rehabilitation Services" in benefits
        and any(
            word in limit_question
            for word in ("limit", "visits", "sessions", "per year", "how many")
        )
    ):

        def therapy_limit(hit):
            text = hit.chunk.text.lower()
            return (
                hit.chunk.plan_id == plan_id
                and "visit" in text
                and "combined" in text
                and "therap" in text
            )

        if not any(therapy_limit(hit) for hit in results):
            candidates = retrieve(
                "Therapy services combined annual visit limits",
                plan_id=plan_id,
                top_k=max(top_k, 10),
                bm25_index=bm25_index,
            )

            existing = {hit.chunk.chunk_id for hit in results}
            matches = [
                hit
                for hit in candidates
                if therapy_limit(hit) and hit.chunk.chunk_id not in existing
            ]

            if matches:
                if len(results) < top_k:
                    results = results + matches[:1]
                else:
                    replace_at = next(
                        (i for i in range(len(results) - 1, 0, -1) if not relevant(results[i])),
                        None,
                    )
                    if replace_at is not None:
                        results = results[:replace_at] + matches[:1] + results[replace_at + 1 :]

    return SearchOutcome(
        results=results,
        answerable=verdict.answerable,
        top_score=verdict.top_score,
        expanded_query=expanded,
        matched_benefits=benefits,
    )
