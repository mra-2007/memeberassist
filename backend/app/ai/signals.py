"""Local guard models: prompt-injection and emotion classifiers.

Two small open-source classifiers that run on this machine, so no message
leaves it to be scored:

* ``protectai/deberta-v3-base-prompt-injection-v2`` — scores how much a message
  looks like a prompt injection. English only, and it does not catch every
  jailbreak, which is why it is one signal beside the rule-based input guard and
  the planning model's own judgement, not a gate on its own.
* ``j-hartmann/emotion-english-distilroberta-base`` — emotion probabilities;
  anger plus disgust is used as the frustration signal for handing a
  conversation to a person.

Both are optional at run time. If a model is not downloaded, or
``LOCAL_GUARD_MODELS=false``, `score_*` returns None and `status()` says why.
Nothing substitutes a made-up score for a model that did not run.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

INJECTION_MODEL = "protectai/deberta-v3-base-prompt-injection-v2"
EMOTION_MODEL = "j-hartmann/emotion-english-distilroberta-base"


@dataclass
class _Slot:
    """Load state of one classifier."""

    model_id: str
    pipeline: Any = None
    state: str = "not_loaded"  # not_loaded | loading | ready | disabled | failed
    error: str = ""
    load_ms: int | None = None
    last_ms: int | None = None


_slots = {"injection": _Slot(INJECTION_MODEL), "emotion": _Slot(EMOTION_MODEL)}
_lock = threading.Lock()


def _load(name: str) -> _Slot:
    slot = _slots[name]
    if slot.state in ("ready", "failed", "disabled"):
        return slot
    with _lock:
        if slot.state in ("ready", "failed", "disabled"):
            return slot
        if not get_settings().local_guard_models:
            slot.state = "disabled"
            slot.error = "LOCAL_GUARD_MODELS=false"
            return slot
        slot.state = "loading"
        started = time.perf_counter()
        try:
            from transformers import pipeline

            slot.pipeline = pipeline(
                "text-classification",
                model=slot.model_id,
                top_k=None,
                truncation=True,
                max_length=512,
            )
            slot.state = "ready"
            slot.load_ms = int((time.perf_counter() - started) * 1000)
            logger.info("%s classifier ready in %d ms", name, slot.load_ms)
        except Exception as error:  # missing package, no network for the download, low memory
            slot.state = "failed"
            slot.error = f"{type(error).__name__}: {str(error)[:200]}"
            logger.warning("%s classifier unavailable: %s", name, slot.error)
    return slot


def _scores(name: str, text: str) -> dict[str, float] | None:
    slot = _load(name)
    if slot.state != "ready":
        return None
    started = time.perf_counter()
    try:
        output = slot.pipeline(text[:2000])
    except Exception as error:
        logger.warning("%s classifier failed on a message: %s", name, type(error).__name__)
        return None
    slot.last_ms = int((time.perf_counter() - started) * 1000)
    # Depending on the transformers version the result is [[{...}]] or [{...}].
    rows = output[0] if output and isinstance(output[0], list) else output
    return {str(row["label"]).lower(): float(row["score"]) for row in rows}


def score_injection(text: str) -> float | None:
    """Probability that a message is a prompt injection, or None if the model is not loaded."""
    scores = _scores("injection", text)
    if scores is None:
        return None
    return scores.get("injection", 1.0 - scores.get("safe", 1.0))


def score_emotion(text: str) -> tuple[str, float] | None:
    """The top emotion label and the frustration score (anger + disgust), or None."""
    scores = _scores("emotion", text)
    if not scores:
        return None
    top = max(scores, key=lambda label: scores[label])
    return top, min(1.0, scores.get("anger", 0.0) + scores.get("disgust", 0.0))


def warm_up() -> None:
    """Load both classifiers now (called in a background thread at start-up)."""
    for name in _slots:
        _load(name)


def status() -> list[dict[str, Any]]:
    """Load state of each classifier for the AI-stack status page."""
    jobs = {
        "injection": "Prompt-injection signal for the input guard",
        "emotion": "Frustration signal for human handoff",
    }
    return [
        {
            "name": slot.model_id,
            "job": jobs[name],
            "runs": "local",
            "state": slot.state,
            "detail": slot.error,
            "load_ms": slot.load_ms,
            "last_ms": slot.last_ms,
        }
        for name, slot in _slots.items()
    ]
