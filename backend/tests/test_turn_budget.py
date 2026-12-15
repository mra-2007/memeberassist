"""Verify deadline and fallback plumbing without sending model requests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.gateway import llm_router


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    fake = SimpleNamespace(now=100.0)
    monkeypatch.setattr(
        llm_router, "time", SimpleNamespace(perf_counter=lambda: fake.now, time=lambda: fake.now)
    )
    return fake


def test_fallback_uses_only_remaining_time_and_records_failed_attempt(
    monkeypatch: pytest.MonkeyPatch, clock: SimpleNamespace
) -> None:
    calls: list[tuple[str, float]] = []

    def adapter(name: str) -> SimpleNamespace:
        def complete(messages, *, temperature, max_tokens, timeout_seconds):
            calls.append((name, timeout_seconds))
            clock.now += 2
            if name == "gemini":
                raise llm_router.LlmError(name, "temporarily unavailable", retryable=True)
            return llm_router.Completion("masked reply", name, "stub", 2000)

        return SimpleNamespace(complete=complete)

    monkeypatch.setattr(get_settings(), "main_llm_order", "gemini,groq")
    monkeypatch.setattr(llm_router, "_adapter_for", adapter)
    attempts: list[llm_router.AttemptTiming] = []
    with llm_router.turn_scope(105, attempts):
        completion = llm_router.complete([llm_router.Message("user", "plan coverage")])

    assert completion.provider == "groq"
    assert calls == [("gemini", 5), ("groq", 3)]
    assert attempts == [
        {"provider": "gemini", "ms": 2000, "outcome": "retryable_error"},
        {"provider": "groq", "ms": 2000, "outcome": "answered"},
    ]


def test_late_provider_result_is_withheld_and_fallback_does_not_start(
    monkeypatch: pytest.MonkeyPatch, clock: SimpleNamespace
) -> None:
    calls: list[str] = []

    def adapter(name: str) -> SimpleNamespace:
        def complete(messages, **kwargs):
            calls.append(name)
            clock.now += 2
            return llm_router.Completion("late reply", name, "stub", 2000)

        return SimpleNamespace(complete=complete)

    monkeypatch.setattr(get_settings(), "main_llm_order", "gemini,groq")
    monkeypatch.setattr(llm_router, "_adapter_for", adapter)
    attempts: list[llm_router.AttemptTiming] = []
    with llm_router.turn_scope(101, attempts), pytest.raises(llm_router.TurnTimeoutError):
        llm_router.complete([llm_router.Message("user", "plan coverage")])

    assert calls == ["gemini"]
    assert attempts == [{"provider": "gemini", "ms": 2000, "outcome": "deadline"}]
    # A later standalone request has a separate lifetime.
    assert llm_router.complete([llm_router.Message("user", "another request")]).provider == "gemini"


def test_privacy_mode_keeps_the_deadline_local(
    monkeypatch: pytest.MonkeyPatch, clock: SimpleNamespace
) -> None:
    calls: list[str] = []

    def adapter(name: str) -> SimpleNamespace:
        calls.append(name)
        return SimpleNamespace(
            complete=lambda messages, **kwargs: llm_router.Completion("reply", name, "stub", 0)
        )

    monkeypatch.setattr(get_settings(), "privacy_mode", True)
    monkeypatch.setattr(llm_router, "_adapter_for", adapter)
    with llm_router.turn_scope(105, []):
        llm_router.complete([llm_router.Message("user", "plan coverage")])
    assert calls == ["ollama"]
