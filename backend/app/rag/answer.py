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

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.tools.reference import code_benefits, match_procedures

if TYPE_CHECKING:
    from app.rag.index_store import Bm25Index
    from app.rag.retrieve import Retrieved

_REFERRAL = re.compile(r"\breferrals?\b", re.IGNORECASE)
_AUTHORIZATION = re.compile(
    r"\b(?:prior auth(?:orization)?|precertification|preauthorization)\b", re.IGNORECASE
)
_VISIT_LIMIT = re.compile(r"\b(?:limits?|visits?|sessions?|per year|how many)\b", re.IGNORECASE)
_THERAPY = re.compile(r"\b(?:therap\w*|rehabilitation)\b", re.IGNORECASE)
_COUNT_OR_LIMIT = re.compile(
    r"\b(?:(?:\d+|no)\s+(?:visit\w*|session\w*|limit\w*)|(?:visit|session)\s+limit|"
    r"limited to|combined\b.{0,100}\btherap\w*)\b",
    re.IGNORECASE,
)
_EOB = re.compile(r"\b(?:eob|explanation of benefits)\b", re.IGNORECASE)
_COMBINED_THERAPY = re.compile(
    r"\b(?:visits?|sessions?|limits?)\b[^.\n]{0,90}\bcombined\s+with\s+(?:all\s+)?other\s+therap\w*",
    re.IGNORECASE,
)
_EOB_BILL = re.compile(r"\bnot (?:necessarily )?(?:a bill|a request for payment)\b", re.IGNORECASE)
APPEAL_GUIDANCE = re.compile(
    r"\b(?:appeals?|denial reason|why\b[^?\n]{0,80}\bdenied)\b", re.IGNORECASE
)
_APPEAL_DEADLINE = re.compile(
    r"\binternal appeal\b[^\n]{0,130}\b\d+\s*(?:days|months)\b", re.IGNORECASE
)
_VISION_SURGERY = re.compile(
    r"\b(?:lasik|(?:refractive(?: eye)?|laser vision|laser eye) (?:surgery|correction))\b",
    re.IGNORECASE,
)
_VISION_EXCLUSION = re.compile(
    r"services your plan generally does not cover[\s\S]*?routine\s+eye\s+care", re.IGNORECASE
)
_VISION_COVERAGE = "refractive surgery coverage"
RELATED_EXCLUSION = "related plan exclusion"
_TRAVEL_SCOPE = re.compile(
    r"\b(?:abroad|international(?:ly)?|outside (?:the )?(?:U\.?S\.?|United States)|overseas)\b",
    re.IGNORECASE,
)
_EMERGENCY = re.compile(r"(?<!non[-\u2010\u2011 ])\bemergency\b", re.IGNORECASE)
_TRAVEL_DECISION = re.compile(
    r"\b(?:(?:is|are)\s+(?:not\s+covered|covered|excluded)|(?:we|the plan)\s+(?:will\s+)?(?:not\s+)?pay)\b",
    re.IGNORECASE,
)
_TRAVEL_CLAUSE = re.compile(r";|[.!?]\s+(?=[A-Z•])|,\s+(?:and|but)\s+")
_NON_EMERGENCY = re.compile(r"\bnon[-\u2010\u2011 ]emergency\b", re.IGNORECASE)
NON_EMERGENCY_TRAVEL = re.compile(
    r"\bnon[-\u2010\u2011 ]emergency\s+care\s+(?:when\s+)?travel(?:l?ing)\s+outside\s+the\s+U\.S\.",
    re.IGNORECASE,
)
_EMERGENCY_ABROAD = "emergency coverage abroad"


def related_exclusion_line(question: str, text: str) -> bool:
    """Identify quote units carrying the scoped exclusion, without deciding coverage."""
    if _EMERGENCY.search(question) and _TRAVEL_SCOPE.search(question):
        return bool(NON_EMERGENCY_TRAVEL.search(text))
    return bool(
        _VISION_SURGERY.search(question)
        and re.search(r"\broutine (?:adult )?eye care\b", text, re.IGNORECASE)
    )


_SHARED_EVIDENCE_QUERIES = {
    "EOB purpose": "Explanation of Benefits EOB bill",
    "internal appeal deadline": "internal appeal deadline days denial notice",
}
_DEDUCTIBLE = re.compile(r"\bdeductible\b", re.IGNORECASE)
_DEDUCTIBLE_AMOUNT = re.compile(
    r"\b(?:how much|what(?: is|'s)|annual|overall|amount)\b", re.IGNORECASE
)
_PLAN_DEDUCTIBLE = re.compile(r"\b(?:overall|individual) deductible\b", re.IGNORECASE)
_DEDUCTIBLE_PROGRESS = re.compile(
    r"\b(?:paid|spent|met|used|remaining|left|progress|so far)\b", re.IGNORECASE
)
_NETWORK_EXCLUSION = re.compile(
    r"\b(?:Non[- ]Network|Out[- ]of[- ]Network) Provider\s*(?:\([^)]*\))?"
    r"\s*[\u2014\u2013:-]\s*Not covered\s*\.?\s*$",
    re.IGNORECASE,
)


def asks_plan_deductible(question: str) -> bool:
    """Identify a question about the plan amount rather than personal progress."""
    return bool(
        _DEDUCTIBLE.search(question)
        and _DEDUCTIBLE_AMOUNT.search(question)
        and not _DEDUCTIBLE_PROGRESS.search(question)
    )


def documented_network_exclusion(plan_id: str, benefit: str) -> bool:
    """Require an explicit non-network exclusion on the same plan benefit row."""
    from app.rag.retrieve import plan_passages

    benefit_row = re.compile(rf"\bfor {re.escape(benefit)} you pay:", re.IGNORECASE)
    for hit in plan_passages(plan_id):
        if hit.chunk.plan_id != plan_id or hit.chunk.doc_type != "sbc":
            continue
        if any(
            benefit_row.search(line) and _NETWORK_EXCLUSION.search(line)
            for line in hit.chunk.text.splitlines()
        ):
            return True
    return False


@dataclass(frozen=True)
class SearchOutcome:
    """Retrieval relevance and the independently selected evidence for requested facets.

    Attributes:
        results: Reranked chunks, best first.
        answerable: Whether the primary retrieval passed the relevance cutoff.
        top_score: The top reranker score behind that verdict.
        expanded_query: The query actually searched, for the Security view.
        matched_benefits: Benefit categories added by expansion.
    """

    results: list[Retrieved]
    answerable: bool
    top_score: float
    expanded_query: str
    matched_benefits: tuple[str, ...] = ()
    requested_evidence: tuple[str, ...] = ()
    evidence_chunks: dict[str, str] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        """Whether there is evidence to inspect, including partial plan evidence."""
        return self.answerable or bool(self.evidence_chunks)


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
    if original_question and set(re.findall(r"\w+", original_question.casefold())) - set(
        re.findall(r"\w+", question.casefold())
    ):
        question = f"{question}\n{original_question}"
    selected = tuple(benefits[:2])
    missing = [b for b in selected if b.lower() not in question.lower()]
    expanded = f"{question} ({'; '.join(missing)})" if missing else question
    return expanded, selected


def _evidence_patterns(
    question: str, benefits: tuple[str, ...]
) -> list[tuple[str, re.Pattern[str]]]:
    """Use terminology to locate relevant plan sections without deciding coverage."""
    patterns = [
        (benefit, re.compile(re.escape(benefit.removeprefix("Outpatient ")), re.IGNORECASE))
        for benefit in benefits
    ]
    if _REFERRAL.search(question):
        patterns.append(("referrals", _REFERRAL))
    if _AUTHORIZATION.search(question):
        authorization = _AUTHORIZATION
        if benefits:
            services = "|".join(
                re.escape(benefit.removeprefix("Outpatient ")) for benefit in benefits
            )
            authorization = re.compile(
                rf"(?:{services})[^.\n]{{0,160}}{_AUTHORIZATION.pattern}|"
                rf"{_AUTHORIZATION.pattern}[^.\n]{{0,160}}(?:{services})",
                re.IGNORECASE,
            )
        patterns.append(("prior authorization", authorization))
    if _VISIT_LIMIT.search(question) and _THERAPY.search(question):
        patterns.append(("therapy visit limits", _COUNT_OR_LIMIT))
    if asks_plan_deductible(question):
        patterns.append(("plan deductible", _PLAN_DEDUCTIBLE))
    if _EOB.search(question):
        patterns.append(("EOB purpose", _EOB_BILL))
    if APPEAL_GUIDANCE.search(question):
        patterns.append(("internal appeal deadline", _APPEAL_DEADLINE))
    return patterns


def _evidence_match(hit: Retrieved, topic: str, pattern: re.Pattern[str], plan_id: str) -> bool:
    chunk = hit.chunk
    if topic == "EOB purpose":
        return chunk.plan_id in {plan_id, "ALL"} and bool(
            _EOB.search(chunk.text) and pattern.search(chunk.text)
        )
    if topic == "internal appeal deadline":
        return chunk.plan_id in {plan_id, "ALL"} and bool(pattern.search(chunk.text))
    if chunk.plan_id != plan_id:
        return False
    if topic == _VISION_COVERAGE:
        return any(
            pattern.search(clause) and _TRAVEL_DECISION.search(clause)
            for line in chunk.text.splitlines()
            for clause in _TRAVEL_CLAUSE.split(line)
        )
    if topic == _EMERGENCY_ABROAD:
        return any(
            pattern.search(clause) and _EMERGENCY.search(clause) and _TRAVEL_DECISION.search(clause)
            for line in chunk.text.splitlines()
            for clause in _TRAVEL_CLAUSE.split(line)
            if not _NON_EMERGENCY.search(clause)
        )
    if topic == "therapy visit limits":
        return bool(_COMBINED_THERAPY.search(chunk.text)) or any(
            _THERAPY.search(line) and pattern.search(line) for line in chunk.text.splitlines()
        )
    return bool(pattern.search(chunk.text))


def _select_evidence(
    primary: list[Retrieved],
    topics: list[tuple[str, re.Pattern[str]]],
    *,
    plan_id: str,
    top_k: int,
    bm25_index: Bm25Index | None,
) -> tuple[list[Retrieved], dict[str, str]]:
    from app.rag.retrieve import Retrieved, bm25_search, plan_passages

    selected = list(primary)
    selected_ids = {hit.chunk.chunk_id for hit in selected}
    evidence: dict[str, str] = {}
    candidates: list[Retrieved] | None = None
    for topic, pattern in topics:
        match = next(
            (hit for hit in selected if _evidence_match(hit, topic, pattern, plan_id)), None
        )
        if match is None:
            if candidates is None:
                candidates = plan_passages(plan_id)
            pool = candidates
            if topic in _SHARED_EVIDENCE_QUERIES:
                pool = [
                    *pool,
                    *(
                        Retrieved(chunk, None, None, score, rank, 0.0)
                        for rank, (chunk, score) in enumerate(
                            bm25_search(
                                _SHARED_EVIDENCE_QUERIES[topic],
                                plan_id=plan_id,
                                index=bm25_index,
                            ),
                            1,
                        )
                    ),
                ]
            match = next(
                (hit for hit in pool if _evidence_match(hit, topic, pattern, plan_id)), None
            )
        if match is None:
            continue
        chunk_id = match.chunk.chunk_id
        if chunk_id not in selected_ids:
            if len(selected) >= top_k:
                protected = set(evidence.values())
                replace_at = next(
                    (
                        i
                        for i in range(len(selected) - 1, 0, -1)
                        if selected[i].chunk.chunk_id not in protected
                    ),
                    None,
                )
                if replace_at is None:
                    continue
                selected_ids.remove(selected.pop(replace_at).chunk.chunk_id)
            selected.append(match)
            selected_ids.add(chunk_id)
        evidence[topic] = chunk_id
    return selected, evidence


def search(
    question: str,
    *,
    plan_id: str | None,
    top_k: int = 5,
    bm25_index: Bm25Index | None = None,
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

    verdict = confidence_verdict(results)
    topics = _evidence_patterns(expanded, benefits)
    emergency_abroad = bool(_EMERGENCY.search(expanded) and _TRAVEL_SCOPE.search(expanded))
    scoped_topic = None
    if emergency_abroad:
        scoped_topic = _EMERGENCY_ABROAD
        topics.extend(
            [(_EMERGENCY_ABROAD, _TRAVEL_SCOPE), (RELATED_EXCLUSION, NON_EMERGENCY_TRAVEL)]
        )
    elif _VISION_SURGERY.search(expanded):
        scoped_topic = _VISION_COVERAGE
        topics.extend([(_VISION_COVERAGE, _VISION_SURGERY), (RELATED_EXCLUSION, _VISION_EXCLUSION)])
    evidence: dict[str, str] = {}
    if plan_id and plan_id != "ALL" and topics and top_k > 0:
        results, evidence = _select_evidence(
            results, topics, plan_id=plan_id, top_k=top_k, bm25_index=bm25_index
        )

    return SearchOutcome(
        results=results,
        answerable=scoped_topic in evidence if scoped_topic else verdict.answerable,
        top_score=verdict.top_score,
        expanded_query=expanded,
        matched_benefits=benefits,
        requested_evidence=tuple(topic for topic, _ in topics),
        evidence_chunks=evidence,
    )
