"""Free-tier rate limits for ``manage.py eval``: pacing, retries, stop and resume.

The evaluation sends a few hundred model calls. On free tiers that runs into two
different limits, which need two different answers:

* **Per-minute limits** (Groq's 8,000 tokens per minute, Gemini's requests per
  minute). Waiting fixes these, so the runner paces items and, on a 429, waits
  for the time the provider asks for (or backs off) and tries the item again.
* **Per-day quotas** (Gemini's requests per day, Groq's tokens per day). Waiting
  a minute cannot fix these, so the runner stops, saves a checkpoint and tells
  the person to resume later. ``--resume`` skips everything already finished.

This module only classifies error text and keeps time. It never calls a model.
"""

from __future__ import annotations

import json
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from app.gateway.llm_router import AttemptResult, Completion, LlmError, Message, TurnTimeoutError

#: Path the gateway reports when no language model could answer.
MODEL_UNAVAILABLE = "llm_unavailable"
OVERSIZED_REQUEST = "Request exceeds the evaluation token window"
GPT_OSS_TOKENIZER_SHA256 = "0614fe83cadab421296e664e1f48f4261fa8fef6e03e63bb75c20f38e37d07d3"


def load_gpt_oss_token_counter(path: Path) -> Callable[[str, list[Message]], int]:
    """Use the official local GPT-OSS vocabulary. Never download in an eval."""
    from tokenizers import Tokenizer

    blob = path.read_bytes()
    if sha256(blob).hexdigest() != GPT_OSS_TOKENIZER_SHA256:
        raise ValueError("The GPT-OSS tokenizer does not match the pinned public vocabulary.")
    tokenizer = Tokenizer.from_buffer(blob)

    def count(model: str, messages: list[Message]) -> int:
        if model not in {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}:
            raise ValueError("Groq token pacing requires a supported GPT-OSS model.")
        # Count actual content and allow for Harmony framing and provider prefix.
        return 128 + sum(
            len(tokenizer.encode(m.content, add_special_tokens=False).ids) + 12 for m in messages
        )

    return count


#: Words in a provider error that mean a quota for the whole day is spent.
_DAILY = re.compile(
    r"per[\s_-]?day|perday|daily|\bRPD\b|\bTPD\b|tokens per day|requests per day",
    re.IGNORECASE,
)
#: Words that mean a rate limit was hit (per minute, or unspecified).
_RATE = re.compile(
    r"\b429\b|rate[\s_-]?limit|resource[\s_]?exhausted|too many requests|quota",
    re.IGNORECASE,
)
#: "retry in 23.4s", "try again in 7.5s", "try again in 1m2.5s", "retryDelay": "23s".
_RETRY_IN = re.compile(
    r"(?:retry|try again)\s+(?:in|after)\s+(?:(\d+)\s*m(?:in)?\s*)?(\d+(?:\.\d+)?)\s*s",
    re.IGNORECASE,
)
_RETRY_DELAY = re.compile(r"retryDelay\W+(\d+(?:\.\d+)?)s", re.IGNORECASE)
#: How a router failure lists each provider's error: "groq: ...; openrouter: ...".
_SEGMENT = re.compile(r"(?:^|;\s*|:\s*)(gemini_lite|gemini|groq_fast|groq|openrouter|ollama):\s")


class QuotaExhaustedError(RuntimeError):
    """Every provider that was tried has spent its quota for the day."""


def _duration(value: str) -> float:
    if value.replace(".", "", 1).isdigit():
        return float(value)
    parts = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", value)
    if not parts:
        return 0.0
    hours, minutes, seconds = parts.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)


@dataclass
class _Reservation:
    at: float
    tokens: int


@dataclass
class _GroqBudget:
    limit: int
    provider_limit: int | None = None
    reservations: deque[_Reservation] = field(default_factory=deque)
    remaining: int | None = None
    reset_at: float = 0.0
    retry_at: float = 0.0


@dataclass
class GroqPacer:
    """Reserve tokens around actual Groq attempts in a serial evaluation."""

    tpm: int
    count_prompt: Callable[[str, list[Message]], int]
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    wait_ms: int = 0
    rate_limits: int = 0
    _budgets: dict[str, _GroqBudget] = field(default_factory=dict)

    def begin(
        self,
        provider: str,
        model: str,
        messages: list[Message],
        max_tokens: int,
        remaining: float | None,
    ) -> tuple[int, AttemptResult | None]:
        if provider not in {"groq", "groq_fast"}:
            return 0, None
        prompt = self.count_prompt(model, messages)
        estimated = prompt + max_tokens
        budget = self._budgets.setdefault(model, _GroqBudget(self.tpm))
        started = self.clock()
        waited_ms = 0
        while True:
            now = self.clock()
            if estimated > budget.limit:
                raise LlmError(
                    provider,
                    f"{OVERSIZED_REQUEST} (prompt {prompt} + output reservation {max_tokens} "
                    f"> {budget.limit})",
                    retryable=False,
                )
            while budget.reservations and budget.reservations[0].at <= now - 60:
                budget.reservations.popleft()
            if budget.reset_at <= now:
                budget.remaining = None
            sleep_until = max(now, budget.retry_at)
            if budget.remaining is not None and budget.remaining < estimated:
                sleep_until = max(sleep_until, budget.reset_at)
            provider_budget_active = (
                budget.remaining is not None
                and budget.provider_limit is not None
                and budget.provider_limit <= self.tpm
            )
            if not provider_budget_active:
                tokens = sum(entry.tokens for entry in budget.reservations) + estimated
                for entry in budget.reservations:
                    if tokens <= budget.limit:
                        break
                    tokens -= entry.tokens
                    sleep_until = max(sleep_until, entry.at + 60)
            if sleep_until <= now:
                break
            if remaining is not None and sleep_until - started >= remaining:
                raise TurnTimeoutError()
            try:
                self.sleep(sleep_until - now)
            finally:
                slept = round((self.clock() - now) * 1000)
                waited_ms += slept
                self.wait_ms += slept

        reservation = _Reservation(now, estimated)
        budget.reservations.append(reservation)
        if budget.remaining is not None:
            budget.remaining = max(0, budget.remaining - estimated)

        def observe(result: Completion | None, error: LlmError | None) -> None:
            headers = result.quota if result else error.quota if error else {}
            observed_at = self.clock()
            limit = headers.get("x-ratelimit-limit-tokens", "")
            available = headers.get("x-ratelimit-remaining-tokens", "")
            reset = _duration(headers.get("x-ratelimit-reset-tokens", ""))
            if limit.isdigit() and int(limit) > 0:
                budget.provider_limit = int(limit)
                budget.limit = min(self.tpm, budget.provider_limit)
            new_remaining = available.isdigit() and reset > 0
            if new_remaining:
                budget.remaining = int(available)
                budget.reset_at = observed_at + reset
                # Remaining tokens already reflect the earlier attempts.
                if budget.provider_limit is not None and budget.provider_limit <= self.tpm:
                    budget.reservations.clear()
            if result and result.prompt_tokens is not None and result.completion_tokens is not None:
                reservation.tokens = result.prompt_tokens + result.completion_tokens
            if error and error.status == 429:
                self.rate_limits += 1
                reservation.tokens = 0
                retry = _duration(headers.get("retry-after", "")) or retry_after_s(str(error))
                budget.retry_at = observed_at + (retry if retry and retry > 0 else reset or 60)
            if not new_remaining and budget.remaining is not None:
                budget.remaining = max(0, budget.remaining + estimated - reservation.tokens)

        return waited_ms, observe


def provider_errors(text: str) -> list[str]:
    """Split a router error into one piece per provider.

    ``no provider in the chain could answer: gemini: 429 ...; groq: 429 ...``
    becomes ``["gemini: 429 ...", "groq: 429 ..."]``. Text without that shape is
    returned whole.
    """
    starts = [m.start(1) for m in _SEGMENT.finditer(text)]
    if not starts:
        return [text] if text.strip() else []
    pieces = [text[a:b] for a, b in zip(starts, [*starts[1:], len(text)], strict=True)]
    return [piece.strip(" ;") for piece in pieces]


def classify(text: str) -> str:
    """Classify a terminal quota rejection or a provider failure.

    ``daily`` only when every provider that actually failed reports a per-day
    quota (an unconfigured provider does not count either way). If even one
    provider hit a per-minute limit, waiting can still help, so it is ``rate``.
    """
    if OVERSIZED_REQUEST in text or "Estimated request exceeds the evaluation token window" in text:
        return "oversized"
    pieces = [p for p in provider_errors(text) if "not configured" not in p]
    if not pieces:
        return "other"
    kinds = []
    for piece in pieces:
        if _RATE.search(piece) and _DAILY.search(piece):
            kinds.append("daily")
        elif _RATE.search(piece):
            kinds.append("rate")
        else:
            kinds.append("other")
    if all(kind == "daily" for kind in kinds):
        return "daily"
    if "rate" in kinds:
        return "rate"
    return "other"


def retry_after_s(text: str) -> float | None:
    """The longest wait any provider in ``text`` asked for, in seconds."""
    waits: list[float] = []
    for minutes, seconds in _RETRY_IN.findall(text):
        waits.append(int(minutes or 0) * 60 + float(seconds))
    waits.extend(float(s) for s in _RETRY_DELAY.findall(text))
    return max(waits) if waits else None


@dataclass
class Limits:
    """How hard the runner is allowed to push the providers.

    Attributes:
        pace_s: Minimum seconds between two items (and between two judge calls).
            The default suits Groq's free 8,000 tokens per minute: one item is
            about two model calls of 1,500-2,500 tokens each.
        retries: Extra attempts for an item that hit a per-minute limit.
        backoff_s: First wait when the provider names none; doubles each retry.
        max_wait_s: Never wait longer than this in one go.
    """

    pace_s: float = 20.0
    retries: int = 3
    backoff_s: float = 30.0
    max_wait_s: float = 120.0
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False)
    clock: Callable[[], float] = field(default=time.monotonic, repr=False)
    _last: float | None = field(default=None, repr=False)
    rate_backoff_ms: int = 0

    def pace(self) -> None:
        """Wait until ``pace_s`` has passed since the previous paced call."""
        now = self.clock()
        if self._last is not None:
            remaining = self.pace_s - (now - self._last)
            if remaining > 0:
                self.sleep(remaining)
        self._last = self.clock()

    def wait_for(self, attempt: int, error_text: str) -> float:
        """Sleep before retry number ``attempt`` (0-based) and return the wait."""
        asked = retry_after_s(error_text)
        wait = asked + 1.0 if asked is not None else self.backoff_s * (2**attempt)
        wait = min(wait, self.max_wait_s)
        started = self.clock()
        try:
            self.sleep(wait)
        finally:
            if classify(error_text) == "rate":
                self.rate_backoff_ms += round((self.clock() - started) * 1000)
        return wait


# ---------------------------------------------------------------------------
# checkpoint: what a stopped run already finished
# ---------------------------------------------------------------------------
@dataclass
class Checkpoint:
    """Finished work, saved after every item so a stopped run can resume.

    Lives in ``eval/results/`` (git-ignored). Stores only the masked transcript
    and scoring metadata. Legacy checkpoints are projected onto that format
    before they are written again.
    """

    path: Path
    testset_runs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    conversation_ids: dict[str, int | None] = field(default_factory=dict)
    judgements: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Router calls and leak findings from every invocation that has
    #: contributed to this run, not just the one writing the final report —
    #: an item skipped because it is already in `testset_runs` made no call in
    #: *this* process, but its call was counted and its payload scanned by the
    #: invocation that actually ran it, and that count must not be lost.
    item_dates: dict[str, str] = field(default_factory=dict)
    router_calls: int = 0
    leaks: list[dict[str, str]] = field(default_factory=list)
    masked_facts: dict[str, list[str]] = field(default_factory=dict)
    ragas_calls: int = 0
    quota_wait_ms: int = 0
    rate_backoff_ms: int = 0
    provider_429s: int = 0
    selected_ids: list[str] = field(default_factory=list)
    holdout_digest: str = ""
    faithfulness: dict[str, float] = field(default_factory=dict)
    faithfulness_judge: str = ""

    @classmethod
    def load(cls, path: Path) -> Checkpoint:
        """Read a checkpoint, or start an empty one when the file is absent."""
        if not path.exists():
            return cls(path=path)
        data = json.loads(path.read_text(encoding="utf-8"))
        from scripts.eval_harness import Turn

        masked_facts = data.get("masked_facts", {})
        judgements = {}
        for item_id, judgement in data.get("judgements", {}).items():
            verdicts = judgement.get("verdicts", [])
            facts = masked_facts.get(item_id, [])
            judgements[item_id] = {
                "item_id": item_id,
                "verdicts": [
                    {
                        "fact": facts[index] if index < len(facts) else f"Fact {index + 1}",
                        "verdict": verdict["verdict"],
                    }
                    for index, verdict in enumerate(verdicts)
                ],
                "error": "previous judge error" if judgement.get("error") else "",
                "model": judgement.get("model", ""),
            }
        return cls(
            path=path,
            testset_runs={
                item_id: [Turn(**turn).checkpoint() for turn in turns]
                for item_id, turns in data.get("testset_runs", {}).items()
            },
            conversation_ids=data.get("conversation_ids", {}),
            judgements=judgements,
            item_dates=data.get("item_dates", {}),
            router_calls=data.get("router_calls", 0),
            leaks=[
                {"label": leak["label"], "excerpt": "<<<FOUND>>>"} for leak in data.get("leaks", [])
            ],
            masked_facts=masked_facts,
            ragas_calls=data.get("ragas_calls", 0),
            quota_wait_ms=data.get("quota_wait_ms", 0),
            rate_backoff_ms=data.get("rate_backoff_ms", 0),
            provider_429s=data.get("provider_429s", 0),
            selected_ids=data.get("selected_ids", []),
            holdout_digest=data.get("holdout_digest", ""),
            faithfulness=data.get("faithfulness", {}),
            faithfulness_judge=data.get("faithfulness_judge", ""),
        )

    def save(self) -> None:
        """Write the checkpoint atomically (a crash never leaves half a file)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if k != "path"}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, default=str), encoding="utf-8")
        tmp.replace(self.path)
