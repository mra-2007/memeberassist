"""Tests for the evaluation's free-tier handling: pacing, retries, stop, resume.

No model is called. Error strings are shaped like the real Groq and Gemini 429
messages, after the router's ``_clean()`` and its ``provider: message`` join.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scripts.eval_harness import ItemRun, Turn
from scripts.eval_limits import (
    Checkpoint,
    Limits,
    QuotaExhaustedError,
    classify,
    provider_errors,
    retry_after_s,
)
from scripts.run_eval import (
    Judgement,
    compute_metrics,
    judge_testset,
    run_item,
    run_testset,
)
from scripts.run_eval import (
    TestsetOutcome as Outcome,
)

GROQ_TPM = (
    "groq: Error code: 429 - {'error': {'message': 'Rate limit reached for model "
    "`openai/gpt-oss-120b` on tokens per minute (TPM): Limit 8000, Used 7100, "
    "Requested 2300. Please try again in 10.5s."
)
GROQ_TPD = (
    "groq: Error code: 429 - {'error': {'message': 'Rate limit reached for model "
    "`openai/gpt-oss-120b` on tokens per day (TPD): Limit 200000, Used 199000. "
    "Please try again in 12m3.2s."
)
GEMINI_DAY = (
    "gemini: 429 RESOURCE_EXHAUSTED. You exceeded your current quota. quotaId: "
    "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
)
GEMINI_MINUTE = "gemini: 429 RESOURCE_EXHAUSTED. Please retry in 23.4s."


def chain(*parts: str) -> str:
    """The router's final error after every provider in the chain failed."""
    return "gemini,groq,openrouter: no provider in the chain could answer: " + "; ".join(parts)


# ---------------------------------------------------------------------------
# reading provider errors
# ---------------------------------------------------------------------------
def test_a_router_error_splits_into_one_piece_per_provider() -> None:
    text = chain(GEMINI_DAY, GROQ_TPM, "openrouter: not configured")
    pieces = provider_errors(text)
    assert [p.split(":")[0] for p in pieces] == ["gemini", "groq", "openrouter"]


def test_a_per_minute_limit_on_any_provider_means_wait_and_retry() -> None:
    assert classify(chain(GEMINI_DAY, GROQ_TPM, "openrouter: not configured")) == "rate"
    assert classify(chain(GEMINI_MINUTE)) == "rate"


def test_every_provider_out_for_the_day_means_stop() -> None:
    assert classify(chain(GEMINI_DAY, GROQ_TPD, "openrouter: not configured")) == "daily"


def test_a_failure_that_is_not_a_limit_is_other() -> None:
    assert classify(chain("gemini: 503 overloaded", "groq: timed out")) == "other"
    assert classify("") == "other"


def test_the_wait_a_provider_asks_for_is_read_in_seconds() -> None:
    assert retry_after_s(GROQ_TPM) == pytest.approx(10.5)
    assert retry_after_s(GROQ_TPD) == pytest.approx(723.2)
    assert retry_after_s(chain(GEMINI_MINUTE, GROQ_TPM)) == pytest.approx(23.4)
    assert retry_after_s('"retryDelay": "41s"') == pytest.approx(41.0)
    assert retry_after_s("no hint here") is None


# ---------------------------------------------------------------------------
# pacing and waiting
# ---------------------------------------------------------------------------
class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now


def limits(clock: FakeTime, **kw: Any) -> Limits:
    return Limits(sleep=clock.sleep, clock=clock.clock, **kw)


def test_pacing_waits_only_for_the_time_still_left() -> None:
    clock = FakeTime()
    pace = limits(clock, pace_s=20)
    pace.pace()  # first call never waits
    clock.now += 5  # the item itself took 5 s
    pace.pace()
    assert clock.slept == [pytest.approx(15)]


def test_a_retry_waits_what_the_provider_asked_capped_or_backs_off() -> None:
    clock = FakeTime()
    lim = limits(clock, backoff_s=30, max_wait_s=120)
    assert lim.wait_for(0, GROQ_TPM) == pytest.approx(11.5)  # asked 10.5 s, plus 1 s
    assert lim.wait_for(0, GROQ_TPD) == 120  # never more than max_wait_s
    assert lim.wait_for(2, "no hint") == 120  # 30 * 4, capped
    assert lim.wait_for(1, "no hint") == 60


# ---------------------------------------------------------------------------
# one item, with retries
# ---------------------------------------------------------------------------
def answered() -> Turn:
    return Turn(text="q", status=200, done={"type": "done", "path": "answered", "trace": {}})


def unavailable() -> Turn:
    return Turn(text="q", status=200, done={"type": "done", "path": "llm_unavailable"})


class Spy:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.calls = 0

    def leaks(self, secrets: dict[str, str]) -> list[dict[str, str]]:
        return []


class FakeClient:
    """Plays back a script of (turn, router error) per attempt."""

    def __init__(self, script: list[tuple[Turn, str]]) -> None:
        self.script = list(script)
        self.spy = Spy()
        self.calls = 0

    def run_turns(self, item_id: str, turns: list[str]) -> ItemRun:
        self.calls += 1
        self.spy.calls += 1
        turn, error = self.script.pop(0)
        if error:
            self.spy.errors.append(error)
        return ItemRun(item_id=item_id, conversation_id=7, turns=[turn])


def test_a_per_minute_limit_is_waited_out_and_the_item_retried() -> None:
    clock = FakeTime()
    client = FakeClient([(unavailable(), chain(GROQ_TPM)), (answered(), "")])
    result = run_item(client, limits(clock, pace_s=0, retries=3), "T01", ["q"])  # type: ignore[arg-type]
    assert not result.model_unavailable
    assert client.calls == 2
    assert pytest.approx(11.5) in clock.slept


def test_a_spent_daily_quota_stops_at_once_without_retrying() -> None:
    clock = FakeTime()
    client = FakeClient([(unavailable(), chain(GEMINI_DAY, GROQ_TPD))])
    with pytest.raises(QuotaExhaustedError):
        run_item(client, limits(clock, pace_s=0, retries=3), "T01", ["q"])  # type: ignore[arg-type]
    assert client.calls == 1


def test_after_the_last_retry_the_item_is_kept_as_model_unavailable() -> None:
    clock = FakeTime()
    client = FakeClient([(unavailable(), chain(GROQ_TPM))] * 3)
    result = run_item(client, limits(clock, pace_s=0, retries=2), "T01", ["q"])  # type: ignore[arg-type]
    assert result.model_unavailable
    assert client.calls == 3


def test_three_unavailable_items_in_a_row_stop_the_suite(tmp_path: Path) -> None:
    clock = FakeTime()
    items = [
        {"id": f"T0{n}", "category": "c", "expect": "answer", "turns": ["q"]} for n in (1, 2, 3, 4)
    ]
    client = FakeClient([(unavailable(), "gemini: 503 overloaded")] * 4)
    checkpoint = Checkpoint(path=tmp_path / "cp.json")
    outcome = Outcome(runs={}, behaviour={}, judgements={}, items=items)
    with pytest.raises(QuotaExhaustedError):
        run_testset(client, items, limits(clock, pace_s=0, retries=0), checkpoint, outcome)  # type: ignore[arg-type]
    assert list(outcome.runs) == ["T01", "T02", "T03"]
    assert Checkpoint.load(checkpoint.path).router_calls == 3


# ---------------------------------------------------------------------------
# resume
# ---------------------------------------------------------------------------
def test_resume_skips_finished_items_and_reruns_unavailable_ones(tmp_path: Path) -> None:
    clock = FakeTime()
    items = [{"id": f"T0{n}", "category": "c", "expect": "answer", "turns": ["q"]} for n in (1, 2)]
    path = tmp_path / "cp.json"

    first = Checkpoint(path=path)
    run_testset(
        FakeClient([(answered(), ""), (unavailable(), "gemini: 503 overloaded")]),  # type: ignore[arg-type]
        items,
        limits(clock, pace_s=0, retries=0),
        first,
    )
    assert path.exists()
    assert Checkpoint.load(path).router_calls == 2
    assert set(Checkpoint.load(path).item_dates) == {"T01", "T02"}

    second_client = FakeClient([(answered(), "")])
    outcome = run_testset(
        second_client,  # type: ignore[arg-type]
        items,
        limits(clock, pace_s=0, retries=0),
        Checkpoint.load(path),
    )
    assert second_client.calls == 1  # only T02 was sent again
    assert Checkpoint.load(path).router_calls == 3
    assert all(not r.model_unavailable for r in outcome.runs.values())


def test_the_judge_skips_items_no_model_answered() -> None:
    items = [
        {"id": "T01", "category": "c", "expect": "answer", "turns": ["q"], "expected_facts": ["x"]}
    ]
    outcome = Outcome(
        runs={"T01": ItemRun(item_id="T01", conversation_id=1, turns=[unavailable()])},
        behaviour={},
        judgements={},
        items=items,
    )
    judge_testset(outcome)  # would call a model if it did not skip
    assert outcome.judgements["T01"].error.startswith("not judged")


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------
def test_unavailable_items_are_counted_apart_from_quality() -> None:
    items = [
        {"id": "T01", "category": "c", "expect": "answer", "turns": ["q"]},
        {"id": "T02", "category": "c", "expect": "answer", "turns": ["q"]},
    ]
    from scripts.eval_harness import score_behaviour

    runs = {
        "T01": ItemRun(item_id="T01", conversation_id=1, turns=[answered()]),
        "T02": ItemRun(item_id="T02", conversation_id=2, turns=[unavailable()]),
    }
    outcome = Outcome(
        runs=runs,
        behaviour={k: score_behaviour(i, runs[k]) for k, i in zip(runs, items, strict=True)},
        judgements={
            "T02": Judgement(item_id="T02", error="not judged: no model answered the item")
        },
        items=items,
    )
    metrics = compute_metrics(outcome, [], [], None, None, [], 0)
    assert metrics.values["model_unavailable_items"] == 1
    assert metrics.values["behaviour_compliance"] == 1.0  # 1/1, T02 left out
    assert "1/1" in metrics.details["behaviour_compliance"]


def test_interrupted_suite_resumes_completed_items(tmp_path, monkeypatch):
    from scripts import run_eval

    monkeypatch.setattr(run_eval, "member_secrets", lambda: {})

    items = [
        {"id": f"T0{n}", "category": "c", "expect": "answer", "turns": ["q"]}
        for n in (1, 2)
    ]

    checkpoint = Checkpoint(path=tmp_path / "interrupt.json")
    client = FakeClient([(answered(), "")])
    original = client.run_turns

    def interrupt_second(item_id, turns):
        if item_id == "T02":
            raise KeyboardInterrupt
        return original(item_id, turns)

    monkeypatch.setattr(client, "run_turns", interrupt_second)

    with pytest.raises(KeyboardInterrupt):
        run_testset(client, items, checkpoint=checkpoint)

    saved = Checkpoint.load(checkpoint.path)
    assert set(saved.testset_runs) == {"T01"}
    assert saved.router_calls == 1

    resumed = FakeClient([(answered(), "")])
    outcome = run_testset(resumed, items, checkpoint=saved)

    assert resumed.calls == 1
    assert set(outcome.runs) == {"T01", "T02"}
    assert Checkpoint.load(checkpoint.path).router_calls == 2


def test_rerun_invalidates_old_judgement(tmp_path, monkeypatch):
    from scripts import run_eval

    monkeypatch.setattr(run_eval, "member_secrets", lambda: {})

    items = [
        {"id": "T01", "category": "c", "expect": "answer", "turns": ["q"]}
    ]

    checkpoint = Checkpoint(path=tmp_path / "stale.json")

    run_testset(
        FakeClient([(unavailable(), "gemini: 503 overloaded")]),
        items,
        checkpoint=checkpoint,
    )

    checkpoint.judgements["T01"] = {"item_id": "T01", "error": "old"}
    checkpoint.save()

    resumed = FakeClient([(answered(), "")])
    run_testset(resumed, items, checkpoint=Checkpoint.load(checkpoint.path))

    assert resumed.calls == 1
    assert "T01" not in Checkpoint.load(checkpoint.path).judgements


def test_refill_checkpoint_without_date_is_rerun(tmp_path, monkeypatch):
    from scripts import run_eval

    monkeypatch.setattr(run_eval, "member_secrets", lambda: {})

    items = [
        {"id": "T57", "category": "refills", "expect": "answer", "turns": ["q"]}
    ]

    checkpoint = Checkpoint(path=tmp_path / "refill.json")
    run_testset(FakeClient([(answered(), "")]), items, checkpoint=checkpoint)

    checkpoint.item_dates.clear()
    checkpoint.save()

    resumed = FakeClient([(answered(), "")])
    run_testset(resumed, items, checkpoint=Checkpoint.load(checkpoint.path))

    assert resumed.calls == 1
    assert "T57" in Checkpoint.load(checkpoint.path).item_dates
