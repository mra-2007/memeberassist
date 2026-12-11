"""Sentiment tracking (Phase 16): a rolling frustration score per conversation.

The emotion model (``j-hartmann/emotion-english-distilroberta-base``) scores
every member message; anger + disgust is that message's frustration, 0 to 1.
This module turns the list of scores into three things the rest of the app
uses:

* a **rolling score**: an exponentially weighted average, so recent messages
  count most but one calm message does not wipe out a tense conversation;
* a **mood** (``calm`` / ``tense`` / ``frustrated``) that softens the tone of
  the next answer;
* an **escalation decision**. The core rule (Phase 5) hands off when the mean
  of the last two messages reaches ``frustration_threshold``. When the
  conversation was already tense *before* the latest message, the bar drops
  by ``frustration_early_margin``, so a member who keeps getting more annoyed
  reaches a person sooner. A single outburst in a calm conversation does not
  escalate on its own.

Everything here is pure arithmetic on floats, with no model or database, so it
is fast and fully unit-tested.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.config import get_settings

#: Weight of the newest message in the rolling score.
ALPHA = 0.5

CALM, TENSE, FRUSTRATED = "calm", "tense", "frustrated"

_TONE = {
    TENSE: (
        "Tone: the member sounds a little frustrated. Open with one short, plain sentence "
        "that acknowledges this, then answer directly. Keep it brief and calm, with no "
        "exclamation marks or cheerful filler."
    ),
    FRUSTRATED: (
        "Tone: the member is frustrated. Open with a brief, sincere apology for the trouble, "
        "give the answer as directly and briefly as you can, avoid cheerful filler, and end "
        "by offering to connect them with a person."
    ),
}


def rolling_score(scores: Sequence[float], alpha: float = ALPHA) -> float:
    """Exponentially weighted average of the scores, oldest first (0 when empty)."""
    value: float | None = None
    for score in scores:
        value = score if value is None else alpha * score + (1 - alpha) * value
    return round(value or 0.0, 3)


def mood(score: float) -> str:
    """The mood label for a rolling score."""
    settings = get_settings()
    if score >= settings.frustration_threshold:
        return FRUSTRATED
    if score >= settings.frustration_tense_threshold:
        return TENSE
    return CALM


def tone_instruction(level: str) -> str | None:
    """Extra system text for the answering model, or None when the member is calm."""
    return _TONE.get(level)


def escalation_threshold(scores: Sequence[float]) -> float:
    """The last-two-messages bar that applies now (lower once already tense)."""
    settings = get_settings()
    before = rolling_score(scores[:-1])
    if len(scores) >= 3 and before >= settings.frustration_tense_threshold:
        return settings.frustration_threshold - settings.frustration_early_margin
    return settings.frustration_threshold


def should_escalate(scores: Sequence[float]) -> bool:
    """True when the frustration trigger should hand the conversation to a person."""
    if len(scores) < 2:
        return False
    recent = scores[-2:]
    return sum(recent) / 2 >= escalation_threshold(scores)


@dataclass(frozen=True)
class Snapshot:
    """The sentiment of a conversation at one moment, for traces and the console."""

    rolling: float
    mood: str
    threshold: float

    def as_dict(self) -> dict[str, float | str]:
        return {"rolling_frustration": self.rolling, "mood": self.mood,
                "escalation_threshold": round(self.threshold, 3)}  # fmt: skip


def snapshot(scores: Sequence[float]) -> Snapshot:
    """Rolling score, mood and current escalation bar for a list of scores."""
    rolling = rolling_score(scores)
    return Snapshot(rolling, mood(rolling), escalation_threshold(scores))
