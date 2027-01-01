"""The router's early backup and cooldown. Stub providers: plumbing only."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.config import get_settings
from app.gateway import llm_router
from app.gateway.llm_router import Completion, LlmError, Message

ASK = [Message("user", "Is imaging covered?")]


class Stub:
    model = "stub"

    def __init__(self, name: str, *, delay: float = 0.0, error: LlmError | None = None) -> None:
        self.name, self.delay, self.error, self.calls = name, delay, error, 0

    def complete(self, messages: list[Message], **_: Any) -> Completion:
        self.calls += 1
        time.sleep(self.delay)
        if self.error is not None:
            raise self.error from TimeoutError()
        return Completion(f"from {self.name}", self.name, "stub", 1)


@pytest.fixture
def use(monkeypatch: pytest.MonkeyPatch):
    def install(*stubs: Stub, hedge: float = 0.05) -> None:
        settings = get_settings()
        by_name = {s.name: s for s in stubs}
        monkeypatch.setattr(settings, "privacy_mode", False)
        monkeypatch.setattr(settings, "main_llm_order", ",".join(by_name))
        monkeypatch.setattr(settings, "llm_hedge_seconds", hedge)
        monkeypatch.setattr(llm_router, "_adapter_for", by_name.get)

    return install


def _timed_out(name: str) -> LlmError:
    return LlmError(name, "504 deadline", retryable=True)


def test_a_fast_first_provider_is_the_only_one_asked(use) -> None:
    first, backup = Stub("gemini"), Stub("groq")
    use(first, backup, hedge=1.0)
    assert llm_router.complete(ASK).provider == "gemini"
    assert backup.calls == 0


def test_a_slow_first_provider_does_not_hold_up_the_member(use) -> None:
    use(Stub("gemini", delay=1.0), Stub("groq"))
    timings: list[Any] = []
    started = time.perf_counter()
    with llm_router.turn_scope(None, timings):
        done = llm_router.complete(ASK)
    assert time.perf_counter() - started < 0.7
    assert done.provider == "groq" and done.attempts == ("gemini", "groq")
    assert {t["provider"]: t["outcome"] for t in timings} == {
        "groq": "answered",
        "gemini": "superseded",
    }


def test_a_slow_first_provider_still_answers_when_the_backup_fails(use) -> None:
    use(Stub("gemini", delay=0.3), Stub("groq", error=_timed_out("groq")))
    assert llm_router.complete(ASK).provider == "gemini"


@pytest.mark.parametrize("hedge", [0.0, 5.0])
def test_a_failed_provider_is_tried_last_until_it_has_rested(use, monkeypatch, hedge) -> None:
    first, backup = Stub("gemini", error=_timed_out("gemini")), Stub("groq")
    use(first, backup, hedge=hedge)
    assert [llm_router.complete(ASK).provider for _ in range(3)] == ["groq"] * 3
    assert first.calls == 1
    llm_router._cooling_until["gemini"] = 0.0
    first.error = None
    assert llm_router.complete(ASK).provider == "gemini"


def test_a_resting_provider_is_still_used_when_it_is_the_only_one(use) -> None:
    only = Stub("gemini", error=_timed_out("gemini"))
    use(only)
    for _ in range(2):
        with pytest.raises(LlmError):
            llm_router.complete(ASK)
    assert only.calls == 2


def test_a_cut_off_reply_is_not_treated_as_an_outage(use) -> None:
    class CutOff(Stub):
        def complete(self, messages: list[Message], **_: Any) -> Completion:
            raise LlmError(self.name, "hit the token limit", retryable=True)

    use(CutOff("gemini"), Stub("groq"), hedge=0.0)
    assert llm_router.complete(ASK).provider == "groq"
    assert not llm_router._is_cooling("gemini")


def test_identical_searches_at_the_same_time_run_once(monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from app.rag import retrieve

    runs: list[str] = []

    def slow(query: str, **_: Any) -> list[Any]:
        runs.append(query)
        time.sleep(0.1)
        return []

    retrieve.clear_result_cache()
    monkeypatch.setattr(retrieve, "_retrieve_uncached", slow)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: retrieve.retrieve("same", plan_id="P1"), range(4)))
    retrieve.clear_result_cache()
    assert runs == ["same"]


def test_the_backup_joins_after_one_second_by_default() -> None:
    from app.config import Settings

    assert Settings.model_fields["llm_hedge_seconds"].default == 1.0
