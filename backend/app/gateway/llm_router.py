"""The only module in MemberAssist that may talk to a language model.

Security invariant 2.2.1: no other module imports an LLM SDK or names an LLM
endpoint, and `tests/test_architecture.py` enforces it. Everything — tools, RAG,
the API routes, the scripts — comes through here, so masking, the tool
allowlist, the output guard and the audit log cannot be bypassed by accident.

**This module does not mask anything.** It is the transport, not the gateway.
Masking happens in the pipeline *before* a call reaches `complete()`, which is
why the gateway is the caller and never the other way round. The one thing this
module does enforce is a refusal to send text that still looks like raw identity
data, as a backstop against a future caller forgetting — see `_assert_masked`.

**Fallback order comes from configuration**, not from code: `MAIN_LLM_ORDER` and
`AUX_LLM_ORDER` in `.env`. A provider that fails with a retryable error is
dropped for that call and the next one is tried; a provider that fails because it
is misconfigured raises, because silently degrading to a weaker model is the kind
of thing that should be noticed.

Privacy mode (`PRIVACY_MODE=true`) pins every call to the local Ollama provider
and never falls back to a cloud provider, because the point of privacy mode is
that nothing leaves the machine.
"""

from __future__ import annotations

import contextvars
import logging
import queue
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Literal, NotRequired, Protocol, TypedDict

from app.config import get_settings

logger = logging.getLogger(__name__)

Role = Literal["system", "user", "assistant"]
ProviderName = Literal["gemini", "gemini_lite", "groq", "groq_fast", "openrouter", "ollama"]

#: Provider base URLs. Only this module may name them.
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

#: Patterns that must never reach a provider. This is a backstop, not the
#: masker: if one of these matches, a caller skipped the masking layer and that
#: is a bug worth failing loudly for rather than a payload worth sending.
_RAW_IDENTITY_PATTERNS = (
    ("member id", re.compile(r"\bM1[0-9]{4}\b")),
    ("ssn", re.compile(r"\b[0-9]{3}-[0-9]{2}-[0-9]{4}\b")),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]{2,}\b")),
    ("us phone", re.compile(r"\b\(?[0-9]{3}\)?[ .-][0-9]{3}[ .-][0-9]{4}\b")),
)


#: Outcome of the most recent call to each provider, for the AI-stack status
#: page. Holds timings and scrubbed error text only -- never a key or a prompt.
LAST_CALLS: dict[str, dict[str, object]] = {}


class LlmError(RuntimeError):
    """A language-model call failed."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        retryable: bool,
        status: int | None = None,
        quota: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable
        self.status = status
        self.quota = quota or {}


class UnmaskedTextError(RuntimeError):
    """Text reaching the router still contains raw identity data."""


class TurnTimeoutError(LlmError):
    """The remaining turn budget cannot accommodate another model request."""

    def __init__(self) -> None:
        super().__init__("gateway", "Chat turn deadline exceeded", retryable=False)


class AttemptTiming(TypedDict):
    provider: str
    ms: int
    outcome: str
    quota_wait_ms: NotRequired[int]


_deadline: ContextVar[float | None] = ContextVar("chat_deadline", default=None)
_timings: ContextVar[list[AttemptTiming] | None] = ContextVar(
    "provider_attempt_timings", default=None
)


def remaining_time(deadline: float | None) -> float | None:
    """Return time left, or stop the stage once the chat deadline has elapsed."""
    if deadline is None:
        return None
    remaining = deadline - time.perf_counter()
    if remaining <= 0:
        raise TurnTimeoutError()
    return remaining


@contextmanager
def turn_scope(deadline: float | None, attempts: list[AttemptTiming]) -> Iterator[None]:
    """Share the deadline with router calls inside one synchronous gateway stage."""
    deadline_token = _deadline.set(deadline)
    timing_token = _timings.set(attempts)
    try:
        yield
    finally:
        _timings.reset(timing_token)
        _deadline.reset(deadline_token)


@dataclass(frozen=True)
class Message:
    """One turn of a conversation, already masked.

    Attributes:
        role: Who produced it.
        content: The masked text.
    """

    role: Role
    content: str


@dataclass(frozen=True)
class Completion:
    """What a provider returned, plus what it cost to get it.

    Attributes:
        text: The model's reply.
        provider: Which provider answered.
        model: The exact model id used.
        latency_ms: Wall-clock milliseconds for the call that succeeded.
        attempts: Providers tried, in order, including the one that worked.
        prompt_tokens: Reported prompt tokens, when the provider reports them.
        completion_tokens: Reported completion tokens, when reported.
    """

    text: str
    provider: str
    model: str
    latency_ms: int
    attempts: tuple[str, ...] = ()
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    quota: Mapping[str, str] = field(default_factory=dict)


AttemptResult = Callable[[Completion | None, LlmError | None], None]
AttemptGate = Callable[
    [str, str, list[Message], int, float | None], tuple[int, AttemptResult | None]
]
_attempt_gate: ContextVar[AttemptGate | None] = ContextVar("evaluation_attempt_gate", default=None)


@contextmanager
def evaluation_attempt_scope(gate: AttemptGate | None) -> Iterator[None]:
    """Install pacing for a single evaluation router invocation."""
    token = _attempt_gate.set(gate)
    try:
        yield
    finally:
        _attempt_gate.reset(token)


def _quota_headers(headers: Mapping[str, str]) -> dict[str, str]:
    names = (
        "retry-after",
        "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-tokens",
    )
    return {
        name: value
        for name in names
        if (value := headers.get(name)) is not None
        and re.fullmatch(r"[\d.msh]+", value)
        and len(value) <= 30
    }


@dataclass(frozen=True)
class ProviderStatus:
    """Whether one provider is usable, and which model it would use.

    Attributes:
        name: Provider name as used in the fallback order.
        configured: True when a key (or local model name) is present.
        model: The model id in configuration, if any.
        reachable: True when a real call succeeded; None when not attempted.
        detail: One line about what happened. Never contains a key.
        models_available: Model ids the provider reports, when it can list them.
    """

    name: str
    configured: bool
    model: str
    reachable: bool | None = None
    detail: str = ""
    models_available: tuple[str, ...] = field(default_factory=tuple)


class _Adapter(Protocol):
    """What every provider adapter must offer."""

    name: str
    model: str

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        timeout_seconds: float | None = None,
    ) -> Completion:
        """Send a masked conversation and return the reply."""
        ...

    def list_models(self) -> tuple[str, ...]:
        """Model ids the provider reports as available."""
        ...


# ---------------------------------------------------------------------------
# outgoing-text observer (privacy receipt)
# ---------------------------------------------------------------------------
#: Called with every conversation that passed the masking backstop, just before
#: it is sent. The gateway sets it for one message so it can check, after the
#: fact, that no value from the member's record left in any AI request.
_observer: contextvars.ContextVar[Callable[[list[Message]], None] | None] = contextvars.ContextVar(
    "llm_observer", default=None
)


def observe(callback: Callable[[list[Message]], None] | None) -> contextvars.Token:  # type: ignore[type-arg]
    """Register ``callback`` for calls made in the current context.

    Returns:
        A token for :func:`stop_observing`.
    """
    return _observer.set(callback)


def stop_observing(token: contextvars.Token) -> None:  # type: ignore[type-arg]
    """Undo :func:`observe`."""
    _observer.reset(token)


# ---------------------------------------------------------------------------
# masking backstop
# ---------------------------------------------------------------------------
def _assert_masked(messages: list[Message]) -> None:
    """Refuse to send text that still looks like raw identity data.

    Raises:
        UnmaskedTextError: when a pattern matches. The message names the kind of
            identifier found and never includes the matched text itself, because
            an exception travels into logs.
    """
    for message in messages:
        for label, pattern in _RAW_IDENTITY_PATTERNS:
            if pattern.search(message.content):
                raise UnmaskedTextError(
                    f"A {label} reached the LLM router unmasked in a {message.role} message. "
                    "The masking layer must run before any provider call; refusing to send."
                )


# ---------------------------------------------------------------------------
# adapters
# ---------------------------------------------------------------------------
def _split_system(messages: list[Message]) -> tuple[str | None, list[Message]]:
    """Separate a leading system instruction from the conversation."""
    if messages and messages[0].role == "system":
        return messages[0].content, messages[1:]
    return None, messages


class GeminiAdapter:
    """Google Gemini, via the google-genai SDK."""

    def __init__(self, model: str, api_key: str, *, name: str = "gemini") -> None:
        self.name = name
        self.model = model
        self._api_key = api_key

    def _client(self):  # type: ignore[no-untyped-def]
        # One client per provider object: reusing it keeps the HTTPS connection
        # open instead of paying a new TLS handshake on every call.
        if getattr(self, "_cached_client", None) is None:
            from google import genai
            from google.genai import types

            timeout_ms = int(get_settings().llm_timeout_seconds * 1000)
            self._cached_client = genai.Client(
                api_key=self._api_key, http_options=types.HttpOptions(timeout=timeout_ms)
            )
        return self._cached_client

    def list_models(self) -> tuple[str, ...]:
        """Model ids this key can use that can generate content.

        The client is held in a local for the whole loop on purpose:
        ``models.list()`` returns a pager that fetches on iteration, so letting
        the client fall out of scope closes it mid-listing.
        """
        try:
            client = self._client()
            names: list[str] = []
            for model in client.models.list():
                actions = getattr(model, "supported_actions", None) or []
                if actions and "generateContent" not in actions:
                    continue
                raw = getattr(model, "name", "") or ""
                if raw:
                    names.append(raw.removeprefix("models/"))
            return tuple(names)
        except Exception as error:
            raise LlmError(self.name, _clean(error), retryable=False) from error

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        timeout_seconds: float | None = None,
    ) -> Completion:
        from google.genai import types

        system, turns = _split_system(messages)
        contents = [
            types.Content(
                role="model" if message.role == "assistant" else "user",
                parts=[types.Part(text=message.content)],
            )
            for message in turns
        ]
        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=max_tokens,
            system_instruction=system,
            http_options=(
                types.HttpOptions(
                    timeout=max(1, int(timeout_seconds * 1000)),
                    retry_options=types.HttpRetryOptions(attempts=1),
                )
                if timeout_seconds is not None
                else None
            ),
        )
        started = time.perf_counter()
        try:
            client = self._client()
            response = client.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except Exception as error:
            raise LlmError(self.name, _clean(error), retryable=_is_retryable(error)) from error
        elapsed = int((time.perf_counter() - started) * 1000)

        usage = getattr(response, "usage_metadata", None)
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise LlmError(
                self.name,
                f"{self.model} returned an empty reply; "
                "the token budget may be too small for a thinking model",
                retryable=True,
            )
        candidates = getattr(response, "candidates", None) or []
        finish_reason = getattr(candidates[0], "finish_reason", None) if candidates else None
        if str(finish_reason) == "MAX_TOKENS":
            # The model was still writing when the token budget ran out: `text`
            # is real but cut off mid-sentence (for example mid-bullet-point on
            # a cost-sharing answer), and returning it as a finished reply would
            # silently drop the facts that were about to follow.
            raise LlmError(
                self.name,
                f"{self.model} hit the {max_tokens}-token limit before finishing its reply; "
                "raise max_tokens",
                retryable=True,
            )
        return Completion(
            text=text,
            provider=self.name,
            model=self.model,
            latency_ms=elapsed,
            prompt_tokens=getattr(usage, "prompt_token_count", None),
            completion_tokens=getattr(usage, "candidates_token_count", None),
        )


class OpenAiCompatibleAdapter:
    """Any provider speaking the OpenAI chat API: Groq, OpenRouter, Ollama."""

    def __init__(self, name: str, model: str, api_key: str, base_url: str) -> None:
        self.name = name
        self.model = model
        self._api_key = api_key
        self._base_url = base_url

    def _client(self):  # type: ignore[no-untyped-def]
        if getattr(self, "_cached_client", None) is None:
            from openai import OpenAI

            # max_retries=0: the SDK would otherwise sleep and retry on a 429,
            # which on Groq's free tier stalled the planner for 8-10 s. Failing
            # fast lets the router try the next provider at once. A local model
            # on CPU is slow by nature, so Ollama gets a longer timeout.
            timeout = get_settings().llm_timeout_seconds * (4 if self.name == "ollama" else 1)
            self._cached_client = OpenAI(
                api_key=self._api_key or "not-needed",  # Ollama needs no key
                base_url=self._base_url,
                max_retries=0,
                timeout=timeout,
            )
        return self._cached_client

    def list_models(self) -> tuple[str, ...]:
        """Model ids the provider reports as available."""
        try:
            return tuple(model.id for model in self._client().models.list().data)
        except Exception as error:
            raise LlmError(self.name, _clean(error), retryable=False) from error

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float,
        max_tokens: int,
        timeout_seconds: float | None = None,
    ) -> Completion:
        started = time.perf_counter()
        quota: dict[str, str] = {}
        measure_quota = self.name in {"groq", "groq_fast"} and _attempt_gate.get() is not None
        try:
            client = self._client()
            if timeout_seconds is not None:
                client = client.with_options(timeout=timeout_seconds)
            endpoint = client.chat.completions
            if measure_quota:
                endpoint = endpoint.with_raw_response
            response = endpoint.create(
                model=self.model,
                messages=[{"role": m.role, "content": m.content} for m in messages],  # type: ignore[misc]
                temperature=temperature,
                max_tokens=max_tokens,
            )
            if measure_quota:
                quota = _quota_headers(response.headers)
                response = response.parse()
        except Exception as error:
            failed_response = getattr(error, "response", None)
            raise LlmError(
                self.name,
                _clean(error),
                retryable=_is_retryable(error),
                status=getattr(error, "status_code", None) if measure_quota else None,
                quota=_quota_headers(failed_response.headers)
                if measure_quota and failed_response is not None
                else None,
            ) from error
        elapsed = int((time.perf_counter() - started) * 1000)

        choice = response.choices[0] if response.choices else None
        usage = response.usage
        text = ((choice.message.content if choice else None) or "").strip()

        # A reasoning model spends tokens thinking before it writes anything, and
        # those tokens count against max_tokens. Too small a budget therefore
        # returns finish_reason "length" with *empty* content -- a reply that
        # looks successful and says nothing. Groq's gpt-oss models do exactly
        # this: at max_tokens=16 the content is empty and all 16 tokens went to
        # reasoning. Returning that to a member would be a bug, so it is raised
        # as retryable: the next provider may well answer.
        if not text and choice is not None and getattr(choice, "finish_reason", "") == "length":
            raise LlmError(
                self.name,
                f"{self.model} hit the {max_tokens}-token limit before writing any reply "
                "(a reasoning model spends tokens thinking first); raise max_tokens",
                retryable=True,
                quota=quota,
            )
        if not text:
            raise LlmError(
                self.name,
                f"{self.model} returned an empty reply "
                f"(finish_reason={getattr(choice, 'finish_reason', 'unknown')!r})",
                retryable=True,
                quota=quota,
            )
        if choice is not None and getattr(choice, "finish_reason", "") == "length":
            # Non-empty this time, but still cut off mid-sentence by the token
            # budget -- the facts that would have followed (an out-of-network
            # figure, a second service, a PA reference) never got written.
            # Returning that as a finished reply would silently drop them.
            raise LlmError(
                self.name,
                f"{self.model} hit the {max_tokens}-token limit before finishing its reply; "
                "raise max_tokens",
                retryable=True,
                quota=quota,
            )

        return Completion(
            text=text,
            provider=self.name,
            model=self.model,
            latency_ms=elapsed,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            quota=quota,
        )


def _clean(error: Exception) -> str:
    """An error message with anything key-shaped removed.

    Provider SDKs sometimes echo the request, including the key, into the
    exception string. A key must never reach a log.
    """
    text = str(error)
    text = re.sub(r"(AIza|gsk_|sk-or-v?1?-|sk-)[A-Za-z0-9_\-]{8,}", "<redacted-key>", text)
    text = re.sub(r"(?i)(api[-_]?key\"?\s*[:=]\s*\"?)[^\s\"&,}]+", r"\1<redacted>", text)
    return text[:300]


def _is_retryable(error: Exception) -> bool:
    """True for a transient failure worth trying the next provider for.

    An authentication or bad-request failure is not retryable: another provider
    would not fix a missing key or a malformed prompt, and falling through would
    hide the real cause.
    """
    text = str(error).lower()
    if any(
        word in text
        for word in ("unauthor", "forbidden", "api key", "invalid_api_key", "401", "403")
    ):
        return False
    # Groq's gpt-oss models sometimes try to call a tool on their own even
    # though no tools are offered; Groq rejects that reply with a 400. The
    # prompt is fine and another provider (or model) answers it normally.
    if "model called a tool" in text or "tool_use_failed" in text:
        return True
    if any(word in text for word in ("invalid", "bad request", "400", "not found", "404")):
        return False
    return any(
        word in text
        for word in (
            "timeout",
            "timed out",
            "unavailable",
            "overloaded",
            "rate limit",
            "429",
            "500",
            "502",
            "503",
            "504",
            "connection",
            "temporar",
        )
    )


# ---------------------------------------------------------------------------
# the router
# ---------------------------------------------------------------------------
@lru_cache(maxsize=16)
def _gemini_adapter(model: str, api_key: str, name: str) -> GeminiAdapter:
    return GeminiAdapter(model, api_key, name=name)


@lru_cache(maxsize=16)
def _openai_adapter(name: str, model: str, api_key: str, base_url: str) -> OpenAiCompatibleAdapter:
    return OpenAiCompatibleAdapter(name, model, api_key, base_url)


def _adapter_for(name: str) -> _Adapter | None:
    """The adapter for a provider name, or None when unconfigured.

    Adapters are cached by their exact configuration so each keeps one open
    HTTPS client; a changed key or model gets a new adapter.
    """
    settings = get_settings()
    if name == "gemini" and settings.gemini_api_key and settings.gemini_main_model:
        return _gemini_adapter(settings.gemini_main_model, settings.gemini_api_key, "gemini")
    if name == "gemini_lite" and settings.gemini_api_key and settings.gemini_lite_model:
        return _gemini_adapter(settings.gemini_lite_model, settings.gemini_api_key, "gemini_lite")
    if name == "groq" and settings.groq_api_key and settings.groq_main_model:
        return _openai_adapter(
            "groq", settings.groq_main_model, settings.groq_api_key, GROQ_BASE_URL
        )
    if name == "groq_fast" and settings.groq_api_key and settings.groq_fast_model:
        return _openai_adapter(
            "groq_fast", settings.groq_fast_model, settings.groq_api_key, GROQ_BASE_URL
        )
    if name == "openrouter" and settings.openrouter_api_key and settings.openrouter_model:
        return _openai_adapter(
            "openrouter",
            settings.openrouter_model,
            settings.openrouter_api_key,
            OPENROUTER_BASE_URL,
        )
    if name == "ollama" and settings.ollama_model:
        return _openai_adapter("ollama", settings.ollama_model, "", settings.ollama_base_url)
    return None


def provider_chain(kind: Literal["main", "aux"] = "main") -> list[str]:
    """The provider names to try, in order, for this kind of call."""
    settings = get_settings()
    if settings.privacy_mode:
        # Privacy mode means nothing leaves the machine, so there is no fallback.
        return ["ollama"]
    return settings.main_chain if kind == "main" else settings.aux_chain


def warm_clients() -> list[str]:
    """Import each configured provider's SDK and build its client, without calling it.

    The first chat message otherwise pays for importing the SDK and building
    the client: 2.6-5 s extra on the first Groq call on the Windows laptop. No
    request is sent, so this costs no quota and sends no text anywhere.

    Returns:
        The providers whose clients are ready.
    """
    ready: list[str] = []
    for name in dict.fromkeys([*provider_chain("main"), *provider_chain("aux")]):
        adapter = _adapter_for(name)
        if adapter is None:
            continue
        try:
            getattr(adapter, "_client")()  # noqa: B009 -- private on purpose; same module
        except Exception as error:  # a missing SDK shows up on the first real call too
            logger.warning("could not prepare %s: %s", name, error)
            continue
        ready.append(name)
    return ready


def complete(
    messages: list[Message],
    *,
    kind: Literal["main", "aux"] = "main",
    temperature: float | None = None,
    max_tokens: int = 800,
) -> Completion:
    """Send a masked conversation to the first provider that answers.

    Args:
        messages: The conversation, already masked by the gateway.
        kind: ``main`` for reasoning, ``aux`` for cheap auxiliary tasks.
        temperature: Overrides ``LLM_TEMPERATURE``.
        max_tokens: Cap on the reply length.

    Returns:
        The completion, naming the provider and model that answered and every
        provider tried along the way.

    Raises:
        UnmaskedTextError: when raw identity data reached the router.
        LlmError: when no provider in the chain could answer.
    """
    _assert_masked(messages)
    observer = _observer.get()
    if observer is not None:
        observer(messages)
    settings = get_settings()
    chain = provider_chain(kind)
    deadline = _deadline.get()
    timings = _timings.get()
    attempts: list[str] = []
    failures: list[str] = []
    usable: list[tuple[str, _Adapter]] = []
    for name in chain:
        adapter = _adapter_for(name)
        if adapter is None:
            failures.append(f"{name}: not configured")
        else:
            usable.append((name, adapter))
    # A provider that just failed is tried last, not first: otherwise every message
    # of an outage waits out the same timeout before reaching the backup.
    usable.sort(key=lambda entry: _is_cooling(entry[0]))
    call = _Call(
        messages,
        settings.llm_temperature if temperature is None else temperature,
        max_tokens,
        deadline,
        settings.llm_timeout_seconds,
    )

    def finish(name: str, result: Completion) -> Completion:
        logger.info("%s answered in %d ms using %s", name, result.latency_ms, result.model)
        LAST_CALLS[name] = {"ok": True, "ms": result.latency_ms, "at": time.time(), "detail": ""}
        return replace(result, attempts=tuple(attempts))

    # An evaluation that meters its quota runs one call at a time, so it never hedges.
    hedge = settings.llm_hedge_seconds if _attempt_gate.get() is None else 0
    if hedge > 0 and len(usable) > 1:
        winner = _race(usable, call, hedge, attempts, failures, timings)
        if winner is not None:
            return finish(*winner)
    else:
        for name, adapter in usable:
            remaining_time(deadline)
            attempts.append(name)
            started = time.perf_counter()
            outcome = "error"
            waited: list[int] = []
            try:
                result = _attempt(name, adapter, call, waited)
                remaining_time(deadline)
                outcome = "answered"
            except TurnTimeoutError:
                outcome = "deadline"
                raise
            except LlmError as error:
                outcome = "retryable_error" if error.retryable else "error"
                _note_failure(name, error, failures)
                if not error.retryable:
                    raise
                continue
            finally:
                _record(timings, name, started, outcome, waited)
            return finish(name, result)

    remaining_time(deadline)
    raise LlmError(
        ",".join(chain) or "none",
        "no provider in the chain could answer: " + "; ".join(failures),
        retryable=False,
    )


@dataclass(frozen=True)
class _Call:
    """One request, identical for every provider it is sent to."""

    messages: list[Message]
    temperature: float
    max_tokens: int
    deadline: float | None
    timeout_seconds: float


#: Until when (``perf_counter`` clock) a provider that failed is tried last.
_cooling_until: dict[str, float] = {}


def _is_cooling(name: str) -> bool:
    return _cooling_until.get(name, 0.0) > time.perf_counter()


def _attempt(name: str, adapter: _Adapter, call: _Call, waited: list[int]) -> Completion:
    """Send the request to one provider; ``waited`` receives any quota wait in ms."""
    remaining = remaining_time(call.deadline)
    observed: AttemptResult | None = None
    gate = _attempt_gate.get()
    if gate is not None:
        wait_ms, observed = gate(name, adapter.model, call.messages, call.max_tokens, remaining)
        waited.append(wait_ms)
        remaining = remaining_time(call.deadline)
    nominal = call.timeout_seconds * (4 if name == "ollama" else 1)
    try:
        result = adapter.complete(
            call.messages,
            temperature=call.temperature,
            max_tokens=call.max_tokens,
            timeout_seconds=min(nominal, remaining) if remaining is not None else None,
        )
    except LlmError as error:
        if observed is not None:
            observed(None, error)
        raise
    if observed is not None:
        observed(result, None)
    _cooling_until.pop(name, None)
    return result


def _note_failure(name: str, error: LlmError, failures: list[str]) -> None:
    failures.append(str(error))
    LAST_CALLS[name] = {"ok": False, "ms": None, "at": time.time(), "detail": str(error)[:200]}
    if not error.retryable:
        logger.error("%s failed and is not retryable: %s", name, error)
        return
    logger.warning("%s failed, trying the next provider: %s", name, error)
    # Only a failed request counts as an outage. A reply that came back empty or
    # cut off has no underlying exception and says nothing about the next call.
    if error.__cause__ is not None:
        _cooling_until[name] = time.perf_counter() + get_settings().llm_cooldown_seconds


def _record(
    timings: list[AttemptTiming] | None,
    name: str,
    started: float,
    outcome: str,
    waited: list[int],
) -> None:
    if timings is None:
        return
    timing: AttemptTiming = {
        "provider": name,
        "ms": int((time.perf_counter() - started) * 1000),
        "outcome": outcome,
    }
    if any(waited):
        timing["quota_wait_ms"] = sum(waited)
    timings.append(timing)


def _race(
    usable: list[tuple[str, _Adapter]],
    call: _Call,
    hedge_seconds: float,
    attempts: list[str],
    failures: list[str],
    timings: list[AttemptTiming] | None,
) -> tuple[str, Completion] | None:
    """Ask the first provider and, when it is slow, the next one too; first answer wins.

    At most two requests run at once. A provider that fails hands over at once.
    The slower request is left to finish in its own thread and its reply is
    dropped, so nothing is shown twice.
    """
    done: queue.SimpleQueue[tuple[str, Completion | Exception]] = queue.SimpleQueue()
    waiting = list(usable)
    running: dict[str, float] = {}

    def work(name: str, adapter: _Adapter) -> None:
        try:
            done.put((name, _attempt(name, adapter, call, [])))
        except Exception as error:  # handed to the caller's thread
            done.put((name, error))

    def start_next() -> None:
        name, adapter = waiting.pop(0)
        attempts.append(name)
        running[name] = time.perf_counter()
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(work, name, adapter), daemon=True).start()

    try:
        start_next()
        while running:
            may_hedge = bool(waiting) and len(running) == 1
            remaining = remaining_time(call.deadline)
            limits = [t for t in (hedge_seconds if may_hedge else None, remaining) if t is not None]
            try:
                name, outcome = done.get(timeout=min(limits) if limits else None)
            except queue.Empty:
                remaining_time(call.deadline)
                if may_hedge:
                    start_next()
                continue
            started = running.pop(name)
            if isinstance(outcome, Completion):
                try:
                    remaining_time(call.deadline)
                except TurnTimeoutError:
                    running[name] = started
                    raise
                _record(timings, name, started, "answered", [])
                return name, outcome
            if not isinstance(outcome, LlmError) or isinstance(outcome, TurnTimeoutError):
                _record(timings, name, started, "error", [])
                raise outcome
            label = "retryable_error" if outcome.retryable else "error"
            _record(timings, name, started, label, [])
            _note_failure(name, outcome, failures)
            if not outcome.retryable and not running:
                raise outcome
            if waiting and not running:
                start_next()
        return None
    finally:
        late = call.deadline is not None and time.perf_counter() >= call.deadline
        for name, started in running.items():
            _record(timings, name, started, "deadline" if late else "superseded", [])


def check_provider(name: str, *, call: bool = True) -> ProviderStatus:
    """Report whether one provider is configured and whether it actually answers.

    Args:
        name: Provider name.
        call: Make a real one-token call. When False, only configuration is read.

    Returns:
        Its status. Never contains an API key, including in ``detail``.
    """
    settings = get_settings()
    adapter = _adapter_for(name)
    model = {
        "gemini": settings.gemini_main_model,
        "gemini_lite": settings.gemini_lite_model,
        "groq": settings.groq_main_model,
        "groq_fast": settings.groq_fast_model,
        "openrouter": settings.openrouter_model,
        "ollama": settings.ollama_model,
    }.get(name, "")

    if adapter is None:
        has_key = {
            "gemini": bool(settings.gemini_api_key),
            "gemini_lite": bool(settings.gemini_api_key),
            "groq": bool(settings.groq_api_key),
            "groq_fast": bool(settings.groq_api_key),
            "openrouter": bool(settings.openrouter_api_key),
            "ollama": bool(settings.ollama_model),
        }.get(name, False)
        detail = "no model id configured" if has_key else "no API key configured"
        return ProviderStatus(name=name, configured=False, model=model, detail=detail)

    if not call:
        return ProviderStatus(name=name, configured=True, model=model, detail="not called")

    try:
        result = adapter.complete(
            [Message(role="user", content="Reply with the single word: ready")],
            temperature=0.0,
            max_tokens=PROBE_MAX_TOKENS,
        )
    except LlmError as error:
        return ProviderStatus(
            name=name, configured=True, model=model, reachable=False, detail=str(error)
        )
    return ProviderStatus(
        name=name,
        configured=True,
        model=model,
        reachable=True,
        detail=f"replied {result.text[:40]!r} in {result.latency_ms} ms",
    )


def _listing_adapter_for(name: str) -> _Adapter | None:
    """An adapter built for listing only, which needs a key but not a model id.

    ``check-models`` exists to discover model ids, so it cannot require one to
    already be configured. Listing needs only the credential.
    """
    settings = get_settings()
    if name in ("gemini", "gemini_lite") and settings.gemini_api_key:
        return GeminiAdapter("", settings.gemini_api_key, name=name)
    if name in ("groq", "groq_fast") and settings.groq_api_key:
        return OpenAiCompatibleAdapter(name, "", settings.groq_api_key, GROQ_BASE_URL)
    if name == "openrouter" and settings.openrouter_api_key:
        return OpenAiCompatibleAdapter(name, "", settings.openrouter_api_key, OPENROUTER_BASE_URL)
    if name == "ollama":
        return OpenAiCompatibleAdapter(name, "", "", settings.ollama_base_url)
    return None


#: Token budget for a liveness probe. Generous on purpose: a reasoning model
#: spends tokens thinking before it writes, so a small budget produces an empty
#: reply that looks like a failure of the key rather than of the budget.
PROBE_MAX_TOKENS = 256


def probe_model(provider: str, model: str, *, max_tokens: int = PROBE_MAX_TOKENS) -> Completion:
    """Make one real call to a named model, whatever is configured in .env.

    ``check-models`` needs this because a provider's model listing is not a
    promise: Gemini lists models that answer a call with
    "no longer available to new users". Only a real call settles it.

    Raises:
        LlmError: when the provider has no credential, or the call fails.
    """
    settings = get_settings()
    adapter: _Adapter | None = None
    if provider.startswith("gemini") and settings.gemini_api_key:
        adapter = GeminiAdapter(model, settings.gemini_api_key, name=provider)
    elif provider.startswith("groq") and settings.groq_api_key:
        adapter = OpenAiCompatibleAdapter(provider, model, settings.groq_api_key, GROQ_BASE_URL)
    elif provider == "openrouter" and settings.openrouter_api_key:
        adapter = OpenAiCompatibleAdapter(
            provider, model, settings.openrouter_api_key, OPENROUTER_BASE_URL
        )
    elif provider == "ollama":
        adapter = OpenAiCompatibleAdapter(provider, model, "", settings.ollama_base_url)
    if adapter is None:
        raise LlmError(provider, "no API key configured", retryable=False)

    return adapter.complete(
        [Message(role="user", content="Reply with the single word: ready")],
        temperature=0.0,
        max_tokens=max_tokens,
    )


def available_models(name: str) -> tuple[str, ...]:
    """Model ids a provider reports.

    Raises:
        LlmError: when the provider has no credential, or the listing fails.
    """
    adapter = _adapter_for(name) or _listing_adapter_for(name)
    if adapter is None:
        raise LlmError(name, "no API key configured", retryable=False)
    return adapter.list_models()
