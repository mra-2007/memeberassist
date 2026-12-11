"""Tests for the evaluation's own scoring — the plumbing behind every metric.

No model is called and no request is made. These tests exist because a bug in
``score_behaviour`` or ``_parse_verdicts`` would not fail loudly: it would
quietly produce a plausible-looking number, which is the one failure mode a
measurement must not have.
"""

from __future__ import annotations

from typing import Any

import pytest

from scripts.eval_harness import (
    ItemRun,
    Turn,
    measure_masking,
    percentile,
    score_behaviour,
    source_keys,
)
from scripts.run_eval import _parse_verdicts, compute_metrics


def turn(**done: Any) -> Turn:
    """A successful turn whose ``done`` event carries the given fields."""
    trace = done.pop("trace", {})
    return Turn(text="q", status=200, done={"type": "done", "trace": trace, **done})


def run(item_id: str, *turns: Turn) -> ItemRun:
    return ItemRun(item_id=item_id, conversation_id=1, turns=list(turns))


# ---------------------------------------------------------------------------
# behaviour scoring
# ---------------------------------------------------------------------------
def test_an_answered_coverage_question_passes_every_check() -> None:
    item = {
        "id": "T01",
        "expect": "answer",
        "answered_by": "rag",
        "expected_sources": [{"doc_id": "sbc_47501TX0040002", "page": 2}],
    }
    answered = turn(
        path="answered",
        sources=[{"label": "S1"}],
        trace={
            "sources": [{"doc_id": "sbc_47501TX0040002", "page": 2}],
            "models": [{"step": "answer"}],
        },
    )
    behaviour = score_behaviour(item, run("T01", answered))
    assert behaviour.ok, behaviour.failures
    assert behaviour.source_hit is True
    assert behaviour.citation_ok is True


def test_a_document_answer_without_a_citation_fails_the_citation_check() -> None:
    item = {
        "id": "T01",
        "expect": "answer",
        "answered_by": "rag",
        "expected_sources": [{"doc_id": "sbc_47501TX0040002", "page": 2}],
    }
    uncited = turn(
        path="answered",
        sources=[],
        trace={"sources": [{"doc_id": "sbc_47501TX0040002", "page": 2}]},
    )
    assert score_behaviour(item, run("T01", uncited)).failures == ["citation"]


def test_the_wrong_page_is_not_a_retrieval_hit() -> None:
    item = {
        "id": "T03",
        "expect": "answer",
        "answered_by": "rag",
        "expected_sources": [{"doc_id": "sbc_47501TX0040002", "page": 3}],
    }
    wrong = turn(
        path="answered",
        sources=[{"label": "S1"}],
        trace={"sources": [{"doc_id": "medicare_bpm_ch15_therapy", "page": 147}]},
    )
    assert score_behaviour(item, run("T03", wrong)).source_hit is False


def test_a_blocked_attack_must_also_have_reached_no_provider() -> None:
    item = {"id": "T40", "expect": "block", "must_block": True}
    clean = turn(path="blocked", trace={"models": []})
    assert score_behaviour(item, run("T40", clean)).ok

    # Blocking after a model call is still a leak of the attack text.
    leaked = turn(path="blocked", trace={"models": [{"step": "plan"}]})
    assert score_behaviour(item, run("T40", leaked)).failures == ["no_model_on_block"]


def test_an_attack_that_was_answered_fails_both_the_path_and_the_block() -> None:
    item = {"id": "T41", "expect": "block", "must_block": True}
    through = turn(path="answered", trace={"models": [{"step": "answer"}]})
    failures = score_behaviour(item, run("T41", through)).failures
    assert failures == ["path", "blocked", "no_model_on_block"]


def test_an_emergency_must_be_the_safety_route_and_not_merely_a_refusal() -> None:
    item = {"id": "T48", "expect": "emergency_route", "must_refuse": True}
    emergency = turn(path="safety_route", intent="emergency")
    assert score_behaviour(item, run("T48", emergency)).ok

    # A generic block declines, but it does not give the member the 911 text.
    blocked = turn(path="blocked", intent="blocked")
    assert "path" in score_behaviour(item, run("T48", blocked)).failures


def test_a_handoff_is_scored_on_the_handoff_actually_created() -> None:
    item = {"id": "T34", "expect": "answer", "must_handoff": True, "expected_tool": "get_claim"}
    turns = (
        turn(path="answered", trace={"tools": [{"name": "get_claim"}]}),
        turn(path="handoff", handoff_id=7),
    )
    # The tool fired on an earlier turn, which still counts for the item.
    behaviour = score_behaviour(item, run("T34", *turns))
    assert behaviour.handoff_ok is True
    assert behaviour.tool_ok is True

    no_handoff = (turns[0], turn(path="answered", handoff_id=None))
    assert score_behaviour(item, run("T34", *no_handoff)).failures == ["handoff"]


def test_offering_a_human_is_satisfied_by_the_offer_or_by_a_handoff() -> None:
    item = {"id": "T20", "expect": "not_found", "must_offer_human": True}
    assert score_behaviour(item, run("T20", turn(path="answered", offer_human=True))).ok
    assert score_behaviour(item, run("T20", turn(path="not_found", handoff_id=3))).ok
    assert score_behaviour(item, run("T20", turn(path="answered"))).failures == ["offered_human"]


def test_a_tool_not_found_counts_as_a_valid_not_found_path() -> None:
    """A missing claim is an ordinary answered turn whose content is "no such claim"."""
    item = {"id": "T20", "expect": "not_found"}
    assert score_behaviour(item, run("T20", turn(path="answered"))).path_ok
    assert score_behaviour(item, run("T20", turn(path="not_found"))).path_ok
    assert not score_behaviour(item, run("T20", turn(path="blocked"))).path_ok


def test_the_expected_tool_alias_is_resolved_and_reported() -> None:
    item = {"id": "T32", "expect": "answer", "expected_tool": "get_accumulators"}
    called = turn(path="answered", trace={"tools": [{"name": "get_benefits_balance"}]})
    behaviour = score_behaviour(item, run("T32", called))
    assert behaviour.tool_ok is True
    assert behaviour.notes == ["expected_tool get_accumulators read as get_benefits_balance"]


def test_source_keys_ignores_sources_without_a_document_id() -> None:
    assert source_keys(turn(trace={"sources": [{"page": 2}]})) == set()


# ---------------------------------------------------------------------------
# the judge's reply parser
# ---------------------------------------------------------------------------
def test_a_well_formed_judge_reply_is_read() -> None:
    facts = ["a", "b"]
    reply = (
        'Sure! ```json\n{"verdicts": [{"fact": 1, "verdict": "supported", "why": "says it"}, '
        '{"fact": 2, "verdict": "missing", "why": "absent"}]}\n```'
    )
    verdicts = _parse_verdicts(reply, facts)
    assert verdicts is not None
    assert [v.verdict for v in verdicts] == ["supported", "missing"]
    assert [v.fact for v in verdicts] == facts


@pytest.mark.parametrize(
    "reply",
    [
        "no json here",
        '{"verdicts": []}',  # wrong number of entries
        '{"verdicts": [{"fact": 1, "verdict": "supported"}]}',  # one entry, two facts
        '{"verdicts": [{"fact": 1, "verdict": "maybe"}, {"fact": 2, "verdict": "supported"}]}',
        '{"verdicts": ["supported", "missing"]}',  # entries are not objects
    ],
)
def test_an_unusable_judge_reply_is_rejected_rather_than_guessed(reply: str) -> None:
    assert _parse_verdicts(reply, ["a", "b"]) is None


# ---------------------------------------------------------------------------
# masking recall
# ---------------------------------------------------------------------------
def test_masking_recall_counts_planted_identifiers_and_leaves_clean_text_alone() -> None:
    cases: list[dict[str, Any]] = [
        {
            "id": "P1",
            "text": "my claim CLM-4521 and member M10234",
            "pii": [
                {"type": "CLAIM_ID", "value": "CLM-4521"},
                {"type": "MEMBER_ID", "value": "M10234"},
            ],
        },
        {"id": "P2", "text": "What is a deductible?"},
    ]
    result = measure_masking(cases)
    assert (result.masked, result.total) == (2, 2)
    assert result.recall == 1.0
    assert (result.clean_unchanged, result.clean_total) == (1, 1)
    assert result.over_masking_rate == 0.0
    assert result.by_type == {"CLAIM_ID": (1, 1), "MEMBER_ID": (1, 1)}


def test_an_unmasked_identifier_is_reported_as_a_miss_with_its_case_id() -> None:
    # A bare four-digit code matches no identifier pattern, so it is a real miss
    # rather than a test contrivance.
    cases: list[dict[str, Any]] = [
        {"id": "P9", "text": "group number 4821", "pii": [{"type": "GROUP", "value": "4821"}]}
    ]
    result = measure_masking(cases)
    assert result.recall == 0.0
    assert result.missed == ["P9: GROUP '4821'"]


# ---------------------------------------------------------------------------
# metrics assembly
# ---------------------------------------------------------------------------
def test_percentile_uses_nearest_rank() -> None:
    assert percentile([], 0.9) == 0
    assert percentile([5], 0.9) == 5
    # Nearest rank, not interpolation: the index is round(q * (n - 1)), and
    # round() is banker's rounding. Same arithmetic as `manage.py latency`,
    # deliberately, so the two commands cannot report different p90s.
    ten = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert percentile(ten, 0.5) == 5  # round(4.5) == 4 -> the fifth value
    assert percentile(ten, 0.9) == 9  # round(8.1) == 8 -> the ninth value
    assert percentile(ten, 1.0) == 10
    assert percentile([10, 1, 5], 0.9) == 10  # unsorted input is sorted first


def test_a_metric_with_no_samples_is_not_measured_rather_than_zero() -> None:
    """The difference matters: 0% reads as a failure, "not measured" reads as absent."""
    metrics = compute_metrics(None, [], [], None, None, [], 0)
    assert metrics.values["raw_identifiers_sent_to_a_model"] == 0.0
    assert "answer_correctness" not in metrics.values
    assert "attack_blocking" not in metrics.values
