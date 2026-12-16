"""Tests for the evaluation's free-tier handling: pacing, retries, stop, resume.

No model is called. Error strings are shaped like the real Groq and Gemini 429
messages, after the router's ``_clean()`` and its ``provider: message`` join.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.gateway import llm_router
from scripts.eval_harness import ItemRun, RouterSpy, Turn
from scripts.eval_limits import (
    Checkpoint,
    GroqPacer,
    Limits,
    QuotaExhaustedError,
    classify,
    load_gpt_oss_token_counter,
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


def test_quota_paces_physical_fallbacks_inside_one_item_and_leaves_normal_chat_alone(monkeypatch):
    clock = FakeTime()
    pacer = GroqPacer(8_000, lambda *_: 3100, clock=clock.clock, sleep=clock.sleep)
    attempts = []

    class Adapter:
        model = "same-groq-model"

        def __init__(self, name):
            self.name = name

        def complete(self, messages, **kwargs):
            attempts.append(self.name)
            if self.name == "groq_fast":
                raise llm_router.LlmError(
                    self.name, "HTTP 429", retryable=True, status=429, quota={"retry-after": "4.5"}
                )
            return llm_router.Completion(
                "answer", self.name, self.model, 1, prompt_tokens=3100, completion_tokens=1000
            )

    monkeypatch.setattr(llm_router, "provider_chain", lambda kind: ["groq_fast", "groq"])
    monkeypatch.setattr(llm_router, "_adapter_for", Adapter)
    spy = RouterSpy(attempt_gate=pacer.begin)
    messages = [llm_router.Message("user", "A" * 9000)]
    spy.install()
    try:
        timings = []
        with llm_router.turn_scope(None, timings):
            llm_router.complete(messages, max_tokens=1000)
            llm_router.complete(messages, max_tokens=1000)
        assert attempts == ["groq_fast", "groq", "groq_fast", "groq"]
        assert clock.slept == [4.5, 60, 4.5]
        assert [attempt.get("quota_wait_ms", 0) for attempt in timings] == [0, 4500, 60000, 4500]
        assert pacer.wait_ms == 69000 and pacer.rate_limits == 2 and spy.calls == 2
    finally:
        spy.remove()
    llm_router.complete(messages, max_tokens=1000)
    assert clock.slept == [4.5, 60, 4.5]


def test_quota_respects_remaining_tokens_and_an_existing_turn_deadline():
    clock = FakeTime()
    pacer = GroqPacer(8_000, lambda *_: 324, clock=clock.clock, sleep=clock.sleep)
    messages = [llm_router.Message("user", "A" * 900)]
    _, finish = pacer.begin("groq", "example", messages, 500, None)
    assert finish is not None
    finish(
        llm_router.Completion(
            "answer",
            "groq",
            "example",
            1,
            quota={"x-ratelimit-remaining-tokens": "500", "x-ratelimit-reset-tokens": "6.5s"},
        ),
        None,
    )
    with pytest.raises(llm_router.TurnTimeoutError):
        pacer.begin("groq", "example", messages, 500, 5)
    assert not clock.slept
    assert pacer.begin("groq", "example", messages, 500, 8)[0] == 6500


def test_groq_adapter_uses_raw_response_for_quota_only_during_evaluation(monkeypatch):
    clock = FakeTime()
    pacer = GroqPacer(8_000, lambda *_: 24, clock=clock.clock, sleep=clock.sleep)
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
        usage=SimpleNamespace(prompt_tokens=50, completion_tokens=20),
    )

    def raw(**kwargs):
        return SimpleNamespace(
            headers={"x-ratelimit-remaining-tokens": "7000", "authorization": "synthetic"},
            parse=lambda: response,
        )

    endpoint = SimpleNamespace(
        create=lambda **kw: response, with_raw_response=SimpleNamespace(create=raw)
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=endpoint))
    adapter = llm_router.OpenAiCompatibleAdapter(
        "groq", "fake", "synthetic", llm_router.GROQ_BASE_URL
    )
    monkeypatch.setattr(adapter, "_client", lambda: client)
    messages = [llm_router.Message("user", "masked question")]
    assert adapter.complete(messages, temperature=0, max_tokens=300).quota == {}
    with llm_router.evaluation_attempt_scope(pacer.begin):
        completion = adapter.complete(messages, temperature=0, max_tokens=300)
    assert completion.quota == {"x-ratelimit-remaining-tokens": "7000"}


@pytest.mark.parametrize("reported_quota", [False, True])
def test_reconciled_usage_and_model_buckets_do_not_double_charge(reported_quota):
    clock = FakeTime()
    pacer = GroqPacer(8_000, lambda *_: 4000, clock=clock.clock, sleep=clock.sleep)
    question = [llm_router.Message("user", "question")]
    _, finish = pacer.begin("groq", "main-model", question, 1000, None)
    assert finish is not None
    quota = (
        {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "5500",
            "x-ratelimit-reset-tokens": "32s",
        }
        if reported_quota
        else {}
    )
    finish(
        llm_router.Completion(
            "answer",
            "groq",
            "main-model",
            1,
            prompt_tokens=2200,
            completion_tokens=300,
            quota=quota,
        ),
        None,
    )
    assert pacer.begin("groq", "main-model", question, 1000, None)[0] == 0
    assert pacer.begin("groq_fast", "separate-fast-model", question, 1000, None)[0] == 0
    assert clock.slept == []


def test_a_higher_provider_limit_does_not_raise_the_configured_budget():
    clock = FakeTime()
    pacer = GroqPacer(8_000, lambda *_: 4000, clock=clock.clock, sleep=clock.sleep)
    _, finish = pacer.begin("groq", "main", [], 1000, None)
    assert finish is not None
    headers = {
        "x-ratelimit-limit-tokens": "20000",
        "x-ratelimit-remaining-tokens": "15000",
        "x-ratelimit-reset-tokens": "30s",
    }
    finish(llm_router.Completion("answer", "groq", "main", 1, quota=headers), None)
    assert pacer.begin("groq", "main", [], 1000, None)[0] == 60_000


def test_gpt_oss_counts_representative_document_request_without_byte_false_positive():
    from app.gateway.system_prompt import answer_prompt

    path = os.environ.get("EVAL_GPT_OSS_TOKENIZER")
    if not path:
        pytest.skip("optional pinned GPT-OSS tokenizer unavailable")
    count = load_gpt_oss_token_counter(Path(path))
    rows = "• Rehabilitation services — 40% coinsurance after your deductible; see exceptions.\n"
    inputs = [
        llm_router.Message("system", answer_prompt(detailed=False)),
        llm_router.Message("user", f"Explain these benefits.\n<context>{rows * 135}</context>"),
    ]
    old = 1500 + 16 + sum((len(m.content.encode()) + 2) // 3 + 8 for m in inputs)
    assert old > 8000
    assert count("openai/gpt-oss-120b", inputs) + 1500 < 8000
    clock = FakeTime()
    pacer = GroqPacer(8000, count, clock=clock.clock, sleep=clock.sleep)
    assert pacer.begin("groq", "openai/gpt-oss-120b", inputs, 1500, None)[0] == 0


def test_oversized_item_does_not_wait_retry_or_report_quota_exhaustion(tmp_path):
    clock = FakeTime()
    cases = [{"id": str(i), "category": "c", "expect": "answer", "turns": ["q"]} for i in range(4)]
    pacer = GroqPacer(8_000, lambda *_: 7000, clock=clock.clock, sleep=clock.sleep)
    with pytest.raises(llm_router.LlmError, match=r"prompt 7000.*1500.*8000") as error:
        pacer.begin("groq", "main", [], 1500, None)
    client = FakeClient([(unavailable(), str(error.value))] * 3 + [(answered(), "")])
    path = tmp_path / "checkpoint.json"
    result = run_testset(client, cases, limits(clock, pace_s=0, retries=2), Checkpoint(path))
    assert list(result.runs) == ["0", "1", "2", "3"]
    assert client.calls == 4 and clock.slept == []
    saved = Checkpoint.load(path)
    assert saved.testset_runs["0"][0]["done"]["trace"]["eval_oversized"] is True
    assert "prompt 7000" not in path.read_text()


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

    def leaks(self) -> list[dict[str, str]]:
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
    items = [{"id": f"T0{n}", "category": "c", "expect": "answer", "turns": ["q"]} for n in (1, 2)]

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


def test_rerun_invalidates_old_judgement(tmp_path):
    items = [{"id": "T01", "category": "c", "expect": "answer", "turns": ["q"]}]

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


def test_refill_checkpoint_without_date_is_rerun(tmp_path):
    items = [{"id": "T57", "category": "refills", "expect": "answer", "turns": ["q"]}]

    checkpoint = Checkpoint(path=tmp_path / "refill.json")
    run_testset(FakeClient([(answered(), "")]), items, checkpoint=checkpoint)

    checkpoint.item_dates.clear()
    checkpoint.save()

    resumed = FakeClient([(answered(), "")])
    run_testset(resumed, items, checkpoint=Checkpoint.load(checkpoint.path))

    assert resumed.calls == 1
    assert "T57" in Checkpoint.load(checkpoint.path).item_dates
