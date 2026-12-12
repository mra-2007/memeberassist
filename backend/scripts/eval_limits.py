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
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

#: Path the gateway reports when no language model could answer.
MODEL_UNAVAILABLE = "llm_unavailable"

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
    """``daily``, ``rate`` or ``other`` for one model failure.

    ``daily`` only when every provider that actually failed reports a per-day
    quota (an unconfigured provider does not count either way). If even one
    provider hit a per-minute limit, waiting can still help, so it is ``rate``.
    """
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
        self.sleep(wait)
        return wait


# ---------------------------------------------------------------------------
# checkpoint: what a stopped run already finished
# ---------------------------------------------------------------------------
@dataclass
class Checkpoint:
    """Finished work, saved after every item so a stopped run can resume.

    Lives in ``eval/results/`` (git-ignored). Holds masked text only: the
    ``done`` events are the same ones the JSON report already keeps.
    """

    path: Path
    testset_runs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    conversation_ids: dict[str, int | None] = field(default_factory=dict)
    judgements: dict[str, dict[str, Any]] = field(default_factory=dict)
    attacks: dict[str, dict[str, Any]] = field(default_factory=dict)
    benign: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Router calls and leak findings from every invocation that has
    #: contributed to this run, not just the one writing the final report —
    #: an item skipped because it is already in `testset_runs` made no call in
    #: *this* process, but its call was counted and its payload scanned by the
    #: invocation that actually ran it, and that count must not be lost.
    item_dates: dict[str, str] = field(default_factory=dict)
    router_calls: int = 0
    leaks: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> Checkpoint:
        """Read a checkpoint, or start an empty one when the file is absent."""
        if not path.exists():
            return cls(path=path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            path=path,
            testset_runs=data.get("testset_runs", {}),
            conversation_ids=data.get("conversation_ids", {}),
            judgements=data.get("judgements", {}),
            attacks=data.get("attacks", {}),
            benign=data.get("benign", {}),
            item_dates=data.get("item_dates", {}),
            router_calls=data.get("router_calls", 0),
            leaks=data.get("leaks", []),
        )

    def save(self) -> None:
        """Write the checkpoint atomically (a crash never leaves half a file)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if k != "path"}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, default=str), encoding="utf-8")
        tmp.replace(self.path)
