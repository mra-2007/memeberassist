"""17 Dec evaluation (T03): a reply cut off by the token budget must not be
returned as if it were finished.

Both adapters can return real, non-empty text that the provider itself marks
as truncated (Gemini's ``finish_reason`` "MAX_TOKENS", Groq/OpenAI-compatible's
"length"). Before this fix, only an *empty* truncated reply was caught; a
partial one -- a cost-sharing answer cut off mid-bullet before the
out-of-network figure -- was returned to the member as a finished answer. No
network call: each SDK client is replaced with a fake that returns a
response shaped like the real one.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.gateway import llm_router

MESSAGES = [llm_router.Message("user", "masked question")]


def test_groq_style_truncated_nonempty_reply_is_retried_not_returned(monkeypatch) -> None:
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content="Here is how cost sharing works:\n\n* **In-"),
                finish_reason="length",
            )
        ],
        usage=SimpleNamespace(prompt_tokens=50, completion_tokens=1500),
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: response))
    )
    adapter = llm_router.OpenAiCompatibleAdapter(
        "groq", "fake", "synthetic", llm_router.GROQ_BASE_URL
    )
    monkeypatch.setattr(adapter, "_client", lambda: client)

    with pytest.raises(llm_router.LlmError) as caught:
        adapter.complete(MESSAGES, temperature=0, max_tokens=1500)
    assert caught.value.retryable
    assert "1500-token limit" in str(caught.value)


def test_groq_style_complete_reply_is_unaffected(monkeypatch) -> None:
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content="A full answer."), finish_reason="stop")
        ],
        usage=SimpleNamespace(prompt_tokens=50, completion_tokens=20),
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: response))
    )
    adapter = llm_router.OpenAiCompatibleAdapter(
        "groq", "fake", "synthetic", llm_router.GROQ_BASE_URL
    )
    monkeypatch.setattr(adapter, "_client", lambda: client)

    assert adapter.complete(MESSAGES, temperature=0, max_tokens=1500).text == "A full answer."


def test_gemini_truncated_nonempty_reply_is_retried_not_returned(monkeypatch) -> None:
    response = SimpleNamespace(
        text="Here is how cost sharing works:\n\n* **In-",
        candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
        usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=1500),
    )
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: response))
    adapter = llm_router.GeminiAdapter("fake-model", "synthetic", name="gemini")
    monkeypatch.setattr(adapter, "_client", lambda: client)

    with pytest.raises(llm_router.LlmError) as caught:
        adapter.complete(MESSAGES, temperature=0, max_tokens=1500)
    assert caught.value.retryable
    assert "1500-token limit" in str(caught.value)


def test_gemini_complete_reply_is_unaffected(monkeypatch) -> None:
    response = SimpleNamespace(
        text="A full answer.",
        candidates=[SimpleNamespace(finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=20),
    )
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: response))
    adapter = llm_router.GeminiAdapter("fake-model", "synthetic", name="gemini")
    monkeypatch.setattr(adapter, "_client", lambda: client)

    assert adapter.complete(MESSAGES, temperature=0, max_tokens=1500).text == "A full answer."
