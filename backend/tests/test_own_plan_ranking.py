"""The member's own plan rows come before shared guidance in the final top five.

Constructed inputs only, so this runs in the fast suite without a model.
"""

from __future__ import annotations

from app.rag.chunk import Chunk
from app.rag.retrieve import (
    ALL_PLANS,
    OWN_PLAN_RERANK_WEIGHT,
    Retrieved,
    _cap_per_document,
    _ranking_score,
)

HERO_PLAN = "47501TX0040002"
OTHER_PLAN = "33602TX0461124"


def _result(chunk_id: str, *, plan_id: str, doc_id: str, rerank: float) -> Retrieved:
    chunk = Chunk(
        chunk_id=chunk_id,
        doc_id=doc_id,
        plan_id=plan_id,
        doc_type="sbc" if plan_id != ALL_PLANS else "coverage_policy",
        title="Title",
        section="Section",
        page=1,
        source_file="kb/files/x.pdf",
        source_url="https://example.invalid/x",
        text="text",
        kind="prose",
        word_count=1,
    )
    return Retrieved(chunk, 0.5, 1, None, None, 0.01, rerank_score=rerank)


def _final(results: list[Retrieved], plan_id: str | None) -> list[Retrieved]:
    """The same two steps the retriever runs after reranking."""
    ordered = sorted(results, key=lambda r: -_ranking_score(r, plan_id))
    return _cap_per_document(ordered, top_k=5, plan_id=plan_id)


def test_the_weight_is_a_real_preference_but_not_absolute() -> None:
    assert 1.0 < OWN_PLAN_RERANK_WEIGHT < 10.0


def test_own_plan_row_outranks_fluent_shared_text_it_trails_by_less_than_the_weight() -> None:
    """A glossary definition at 0.75 must not bury the member's own deductible row at 0.30."""
    glossary = _result("g", plan_id=ALL_PLANS, doc_id="glossary", rerank=0.75)
    own_row = _result("sbc", plan_id=HERO_PLAN, doc_id="sbc_hero", rerank=0.30)
    final = _final([glossary, own_row], HERO_PLAN)
    assert [r.chunk.chunk_id for r in final] == ["sbc", "g"]


def test_clearly_better_shared_guidance_still_wins() -> None:
    """An appeal-deadline page at 0.98 stays above an unrelated plan row at 0.05."""
    appeals = _result("a", plan_id=ALL_PLANS, doc_id="appeals", rerank=0.98)
    own_row = _result("sbc", plan_id=HERO_PLAN, doc_id="sbc_hero", rerank=0.05)
    final = _final([own_row, appeals], HERO_PLAN)
    assert final[0].chunk.chunk_id == "a"


def test_the_raw_rerank_score_is_unchanged_for_the_confidence_check() -> None:
    own_row = _result("sbc", plan_id=HERO_PLAN, doc_id="sbc_hero", rerank=0.02)
    final = _final([own_row], HERO_PLAN)
    assert final[0].rerank_score == 0.02


def test_no_boost_without_a_member_plan_or_for_shared_documents() -> None:
    shared = _result("g", plan_id=ALL_PLANS, doc_id="glossary", rerank=0.4)
    assert _ranking_score(shared, HERO_PLAN) == 0.4
    own = _result("sbc", plan_id=HERO_PLAN, doc_id="sbc_hero", rerank=0.4)
    assert _ranking_score(own, None) == 0.4
    assert _ranking_score(own, ALL_PLANS) == 0.4


def test_another_plans_chunk_is_never_boosted() -> None:
    """Defence in depth: the plan filter removes these, and the weight never favours them."""
    other = _result("o", plan_id=OTHER_PLAN, doc_id="sbc_other", rerank=0.4)
    assert _ranking_score(other, HERO_PLAN) == 0.4
