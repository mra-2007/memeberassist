"""Start-up prepares the LLM clients so the first chat message is not slower."""

from __future__ import annotations

import pytest

from app.config import get_settings


def test_clients_are_prepared_without_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start-up builds the configured clients; nothing is sent (no network here)."""
    pytest.importorskip("google.genai")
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
