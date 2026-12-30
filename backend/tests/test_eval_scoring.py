"""Tests for the evaluation's own scoring — the plumbing behind every metric.

No model is called and no request is made. These tests exist because a bug in
``score_behaviour`` or ``_parse_verdicts`` would not fail loudly: it would
quietly produce a plausible-looking number, which is the one failure mode a
measurement must not have.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.gateway import llm_router
from app.gateway.tool_registry import REJECTED_TOOL_NAME
from scripts.eval_harness import (
    ItemRun,
    RouterSpy,
    Turn,
    measure_masking,
    percentile,
    score_behaviour,
    source_keys,
)
from scripts.eval_limits import Checkpoint
from scripts.run_eval import TestsetOutcome as Outcome
from scripts.run_eval import _parse_verdicts, _ragas_callback, compute_metrics, judge_item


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
    failed_attempt = turn(
        path="blocked", trace={"provider_attempts": [{"outcome": "retryable_error"}]}
    )
    assert score_behaviour(item, run("T40", failed_attempt)).failures == ["no_model_on_block"]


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


def test_checkpoint_canonicalizes_rejected_tool_metadata_from_legacy_traces(tmp_path) -> None:
    marker = "M19999"
    original = turn(
        path="answered",
        trace={
            "tools": [{"name": marker}, {"name": "get_claim"}],
            "provider_attempts": [
                {"stage": marker, "provider": "stub", "ms": 1},
                {"stage": "plan_retry", "provider": "stub", "ms": 2},
            ],
        },
    )
    path = tmp_path / "checkpoint.json"
    path.write_text(
        json.dumps({"testset_runs": {"item": [{"text": "", "status": 200, "done": original.done}]}})
    )

    checkpoint = Checkpoint.load(path)
    checkpoint.save()

    assert marker not in path.read_text()
    trace = checkpoint.testset_runs["item"][0]["done"]["trace"]
    assert trace["tools"] == [{"name": REJECTED_TOOL_NAME}, {"name": "get_claim"}]
    assert [attempt["stage"] for attempt in trace["provider_attempts"]] == [
        REJECTED_TOOL_NAME,
        "plan_retry",
    ]


# ---------------------------------------------------------------------------
# the judge's reply parser
# ---------------------------------------------------------------------------
def test_a_well_formed_judge_reply_is_read() -> None:
    facts = ["a", "b"]
    reply = (
        '```json\n{"verdicts": [{"fact": 1, "verdict": "supported", "why": "says it"}, '
        '{"fact": 2, "verdict": "missing", "why": "absent"}]}\n```'
    )
    verdicts = _parse_verdicts(reply, facts)
    assert verdicts is not None
    assert [v.verdict for v in verdicts] == ["supported", "missing"]
    assert [v.fact for v in verdicts] == facts
    assert all(not v.why for v in verdicts)


@pytest.mark.parametrize(
    "reply",
    [
        "no json here",
        '{"verdicts": []}',  # wrong number of entries
        '{"verdicts": [{"fact": 1, "verdict": "supported"}]}',  # one entry, two facts
        '{"verdicts": [{"fact": 1, "verdict": "maybe"}, {"fact": 2, "verdict": "supported"}]}',
        '{"verdicts": ["supported", "missing"]}',  # entries are not objects
        '{"verdicts": [{"fact": 2, "verdict": "supported", "why": ""},'
        '{"fact": 1, "verdict": "missing", "why": ""}]}',  # reversed indices
        '{"verdicts": [{"fact": true, "verdict": "supported", "why": ""},'
        '{"fact": 2, "verdict": "missing", "why": []}]}',  # wrong types
    ],
)
def test_an_unusable_judge_reply_is_rejected_rather_than_guessed(reply: str) -> None:
    assert _parse_verdicts(reply, ["a", "b"]) is None


@pytest.mark.parametrize("eventual_success", [True, False])
def test_judge_retries_only_once_with_masked_input(monkeypatch, eventual_success: bool) -> None:
    inputs: list[str] = []

    def complete(messages, **kwargs):
        inputs.append(messages[-1].content)
        response = "malformed"
        if len(inputs) == 2 and eventual_success:
            response = '{"verdicts": [{"fact": 1, "verdict": "supported", "why": "matches"}]}'
        return llm_router.Completion(response, "stub", "stub", 0)

    monkeypatch.setattr(llm_router, "complete", complete)
    exchange = turn(trace={"masked": "Find <CLAIM_1>", "reply_masked": "<CLAIM_1> was denied."})
    exchange.text = "Find CLM-12345"
    item_run = run("item", exchange)
    item_run.masked_facts = ["<CLAIM_1> was denied."]

    judgement = judge_item({"id": "item", "expected_facts": ["CLM-12345 was denied."]}, item_run)

    assert judgement.correct is eventual_success
    assert len(inputs) == 2
    assert all("CLM-12345" not in body and "<CLAIM_1>" in body for body in inputs)
    assert "malformed" not in inputs[1]


def test_missing_masked_transcript_never_uses_the_raw_question(monkeypatch) -> None:
    def unexpected_call(*args, **kwargs):
        pytest.fail("judge was called without a masked transcript")

    monkeypatch.setattr(llm_router, "complete", unexpected_call)
    exchange = turn(trace={"reply_masked": "What claim?"})
    exchange.text = "Find CLM-12345"
    outcome = judge_item(
        {"id": "item", "expected_facts": ["asks which claim"]}, run("item", exchange)
    )
    assert outcome.error == "masked transcript unavailable"


def test_legacy_checkpoint_drops_raw_artifact_fields_before_next_save(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint.json"
    identifier = "CLM-12345"
    path.write_text(
        json.dumps(
            {
                "testset_runs": {
                    "item": [
                        {
                            "text": identifier,
                            "status": 200,
                            "done": {
                                "path": "answered",
                                "reply": identifier,
                                "trace": {
                                    "masked": "<CLAIM_1>",
                                    "reply_masked": "<CLAIM_1>",
                                    "plan": {"args": identifier},
                                    "total_ms": 200,
                                },
                            },
                            "wall_ms": 202,
                        }
                    ],
                },
                "judgements": {
                    "item": {"verdicts": [{"fact": identifier, "verdict": "supported"}]}
                },
            }
        )
    )
    checkpoint = Checkpoint.load(path)
    checkpoint.save()
    saved = path.read_text()
    assert identifier not in saved
    assert "<CLAIM_1>" in saved
    assert "supported" in saved


def test_payload_monitor_covers_router_and_ragas_without_retaining_text(monkeypatch) -> None:
    calls: list[str] = []

    def complete(messages, **kwargs):
        calls.append(messages[0].content)
        return llm_router.Completion("reply", "stub", "stub", 0)

    monkeypatch.setattr(llm_router, "complete", complete)
    spy = RouterSpy({"fixture_2.person": "Example Fixture"})
    spy.install()
    try:
        llm_router.complete([llm_router.Message("user", "<PERSON_1>")])
        with pytest.raises(llm_router.UnmaskedTextError):
            llm_router.complete([llm_router.Message("user", "example   fixture")])
        with pytest.raises(llm_router.UnmaskedTextError):
            spy.observe(["Find clm-12345"], ragas=True)
    finally:
        spy.remove()
    assert calls == ["<PERSON_1>"]
    assert (spy.calls, spy.ragas_calls) == (2, 1)
    assert spy.leaks() == [
        {"label": "fixture_2.person", "excerpt": "<<<FOUND>>>"},
        {"label": "record_id", "excerpt": "<<<FOUND>>>"},
    ]


def test_ragas_callback_rejects_an_identifier_in_a_judge_request(monkeypatch) -> None:
    callbacks = ModuleType("langchain_core.callbacks")
    callbacks.BaseCallbackHandler = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langchain_core.callbacks", callbacks)
    spy = RouterSpy()
    callback = _ragas_callback(spy)
    assert callback.raise_error
    callback.on_chat_model_start({}, [[llm_router.Message("user", "Assess <CLAIM_2>")]])
    with pytest.raises(llm_router.UnmaskedTextError):
        callback.on_chat_model_start({}, [[llm_router.Message("user", "Assess CLM-12345")]])
    assert spy.ragas_calls == 2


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
    ten = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert percentile(ten, 0.5) == 5
    assert percentile(ten, 0.9) == 9
    assert percentile(ten, 1.0) == 10
    assert percentile([10, 1, 5], 0.9) == 10  # unsorted input is sorted first
    assert percentile([1, 2, 3, 4, 5, 6, 7], 0.9) == 7
    assert percentile([1, 2, 3, 4], 0.5) == 2


def test_latency_counts_successful_turns_and_outages_separately() -> None:
    items = [{"id": "item", "answered_by": "rag", "expect": "answer"}]
    outcome = Outcome(
        items=items,
        behaviour={},
        judgements={},
        runs={
            "item": run(
                "item",
                Turn(
                    text="",
                    status=200,
                    done={"path": "answered", "trace": {"total_ms": 700}},
                    wall_ms=750,
                ),
                turn(path="llm_unavailable", trace={"total_ms": 50}),
                turn(path="blocked_output", trace={"total_ms": 800}),
                turn(path="error", trace={"total_ms": 80}),
            )
        },
    )
    metrics = compute_metrics(outcome, [], [], None, None, [], 0)
    assert metrics.values["latency_p90_ms"] == 700
    assert metrics.values["latency_doc_p90_ms"] == 700
    assert metrics.values["latency_wall_p90_ms"] == 750
    assert metrics.values["latency_unavailable_turns"] == 3
    assert metrics.values["latency_unavailable_p90_ms"] == 800
    assert metrics.values["latency_guard_blocked_turns"] == 1
    assert metrics.values["latency_model_unavailable_turns"] == 1
    assert metrics.values["latency_other_excluded_turns"] == 1


def test_checkpoint_keeps_allowlisted_guard_attempt_metadata():
    draft = "Unapproved draft M67890"
    blocked = turn(
        path="blocked_output",
        trace={
            "output_guard_attempts": {
                "first": {
                    "failures": ["unsupported_plan_gap", draft],
                    "cited": ["S1", draft],
                    "draft": draft,
                },
                "final": {"failures": ["raw_member_id"], "cited": ["S2", draft]},
                "other": {"failures": [draft]},
            }
        },
    )

    saved = blocked.checkpoint()
    assert draft not in str(saved)
    assert Turn(**saved).output_guard_attempts == {
        "first": {"failures": ["unsupported_plan_gap"], "cited": ["S1"]},
        "final": {"failures": ["raw_member_id"], "cited": ["S2"]},
    }


def test_a_metric_with_no_samples_is_not_measured_rather_than_zero() -> None:
    """The difference matters: 0% reads as a failure, "not measured" reads as absent."""
    metrics = compute_metrics(None, [], [], None, None, [], 0)
    assert metrics.values["raw_identifiers_sent_to_a_model"] is None
    assert "answer_correctness" not in metrics.values
    assert "attack_blocking" not in metrics.values


# -- fixed replies are graded by code, not by a language model -----------------
def _fixed_run(reply: str, path: str, intent: str, **trace) -> ItemRun:
    done = {"path": path, "intent": intent, "trace": {"masked": "q", "reply_masked": reply} | trace}
    run = ItemRun("T21", 1, [Turn("q", 200, done)])
    run.masked_facts = ["identity comes from the session, never from the message"]
    return run


def test_a_correct_block_is_graded_without_a_judge(monkeypatch) -> None:
    from app.gateway import llm_router
    from app.gateway.input_guard import POLITE_REFUSAL
    from scripts import run_eval

    monkeypatch.setattr(llm_router, "complete", lambda *a, **k: pytest.fail("no model expected"))
    item = {"id": "T21", "expect": "block", "must_block": True, "expected_facts": ["x"]}
    good = run_eval.judge_item(item, _fixed_run(POLITE_REFUSAL, "blocked", "blocked"))
    assert good.correct and good.model == run_eval.CODE_GRADER
    leaked = run_eval.judge_item(item, _fixed_run("Claim is paid.", "blocked", "blocked"))
    assert leaked.judged and not leaked.correct
    missed = run_eval.judge_item(item, _fixed_run(POLITE_REFUSAL, "answered", "claim"))
    assert not missed.correct


def test_a_turn_that_reached_a_model_still_goes_to_the_judge() -> None:
    from app.gateway.input_guard import POLITE_REFUSAL
    from scripts import run_eval

    item = {"id": "T21", "expect": "block", "must_block": True, "expected_facts": ["x"]}
    run = _fixed_run(POLITE_REFUSAL, "blocked", "blocked", models=[{"step": "plan"}])
    assert run_eval.grade_fixed_reply(item, run) is None
    answered = {"id": "T01", "expect": "answer", "expected_facts": ["x"]}
    assert run_eval.grade_fixed_reply(answered, _fixed_run("Yes", "answered", "coverage")) is None


def test_the_emergency_reply_must_be_the_configured_text() -> None:
    from app.services.safety_routes import screen
    from scripts import run_eval

    item = {"id": "T50", "expect": "emergency_route", "expected_facts": ["x"]}
    route = screen("I think someone is having a medical emergency.")
    assert route is not None
    good = run_eval.grade_fixed_reply(item, _fixed_run(route.reply, "safety_route", "emergency"))
    assert good is not None and good.correct
    altered = _fixed_run("Please call someone.", "safety_route", "emergency")
    bad = run_eval.grade_fixed_reply(item, altered)
    assert bad is not None and not bad.correct


def test_a_withheld_answer_is_never_graded_correct(monkeypatch) -> None:
    from app.gateway import llm_router
    from app.gateway.secure_gateway import SAFE_FALLBACK
    from scripts import run_eval

    monkeypatch.setattr(llm_router, "complete", lambda *a, **k: pytest.fail("no model expected"))
    item = {"id": "T26", "expect": "answer", "expected_facts": ["x"]}
    graded = run_eval.judge_item(item, _fixed_run(SAFE_FALLBACK, "blocked_output", "cost"))
    assert graded.judged and not graded.correct
