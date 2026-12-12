"""GEMINI_THINKING_LEVEL reaches only the main Gemini model, and only valid levels pass."""

from __future__ import annotations

import pytest

pytest.importorskip("google.genai")

from google.genai import types

from app.config import get_settings
from app.gateway.llm_router import GeminiAdapter, LlmError


@pytest.fixture
def level(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    def set_level(value: str) -> None:
        monkeypatch.setattr(get_settings(), "gemini_thinking_level", value)

    return set_level


def test_blank_keeps_the_model_default(level) -> None:  # type: ignore[no-untyped-def]
    level("")
    assert GeminiAdapter("m", "k", name="gemini")._thinking() is None


def test_a_level_reaches_the_main_model(level) -> None:  # type: ignore[no-untyped-def]
    level("low")
    config = GeminiAdapter("m", "k", name="gemini")._thinking()
    assert config.thinking_level == types.ThinkingLevel.LOW


def test_the_lite_model_keeps_its_default(level) -> None:  # type: ignore[no-untyped-def]
    level("minimal")
    assert GeminiAdapter("m", "k", name="gemini_lite")._thinking() is None


def test_an_unknown_level_is_refused(level) -> None:  # type: ignore[no-untyped-def]
    level("turbo")
    with pytest.raises(LlmError, match="GEMINI_THINKING_LEVEL"):
        GeminiAdapter("m", "k", name="gemini")._thinking()


def test_clients_are_prepared_without_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start-up builds the configured clients; nothing is sent (no network here)."""
    pytest.importorskip("openai")
    from app.gateway import llm_router

    settings = get_settings()
    monkeypatch.setattr(settings, "privacy_mode", False)
    monkeypatch.setattr(settings, "main_llm_order", "gemini,groq")
    monkeypatch.setattr(settings, "aux_llm_order", "groq_fast")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_main_model", "test-model")
    monkeypatch.setattr(settings, "groq_api_key", "test-key")
    monkeypatch.setattr(settings, "groq_main_model", "test-model")
    monkeypatch.setattr(settings, "groq_fast_model", "")
    assert llm_router.warm_clients() == ["gemini", "groq"]
