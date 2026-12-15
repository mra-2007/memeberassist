"""Local natural-language-inference (NLI) model for proof mode.

An NLI cross-encoder reads two texts, a *premise* (a passage from a plan
document) and a *hypothesis* (one sentence of the assistant's answer), and gives
three probabilities: the premise **entails** the sentence, **contradicts** it,
or is **neutral** (says nothing either way). Proof mode marks a sentence as
verified only when the passage it cites entails it.

The model runs on this machine, so no answer or passage leaves it to be checked
and no API quota is spent. Which model is set by ``PROOF_MODEL``; the default
was chosen with ``manage.py proof-bench`` (see ``docs/ai_stack.md``).

Like the guard classifiers in ``signals.py`` this is optional at run time: if
the model cannot load (no ``rag`` extra, no network for the first download,
``PROOF_MODE=false``) ``score_pairs`` returns None and the chat shows no proof
marks. Nothing substitutes a made-up verdict for a model that did not run.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

#: Pairs per forward pass; pairs are short (a sentence and a few passage
#: sentences), so a larger batch than the reranker's is efficient.
BATCH_SIZE = 16

#: Longest premise + hypothesis the model reads, in tokens.
MAX_TOKENS = 512


@dataclass
class NliScore:
    """Probabilities for one (premise, hypothesis) pair; they sum to 1."""

    entailment: float
    contradiction: float
    neutral: float


@dataclass
class _Slot:
    model_id: str = ""
    model: Any = None
    labels: dict[str, int] = field(default_factory=dict)
    state: str = "not_loaded"  # not_loaded | loading | ready | disabled | failed
    error: str = ""
    load_ms: int | None = None
    last_ms: int | None = None


_slot = _Slot()
_lock = threading.Lock()


def label_indexes(id2label: dict[Any, str]) -> dict[str, int]:
    """Map entailment/contradiction/neutral to the model's output positions.

    Different NLI checkpoints order their three outputs differently, so the
    order is read from the model's own config instead of being assumed.

    Raises:
        ValueError: when the config does not name all three labels.
    """
    found: dict[str, int] = {}
    for index, name in id2label.items():
        lowered = str(name).lower()
        for wanted in ("entailment", "contradiction", "neutral"):
            if lowered.startswith(wanted[:6]):
                found[wanted] = int(index)
    if set(found) != {"entailment", "contradiction", "neutral"}:
        raise ValueError(f"not a three-way NLI model: labels {id2label}")
    return found


def load_model(model_id: str) -> tuple[Any, dict[str, int]]:
    """Load an NLI cross-encoder and its label order (used by the bench script too)."""
    from sentence_transformers import CrossEncoder

    model = CrossEncoder(model_id, max_length=MAX_TOKENS)
    config = getattr(model, "config", None) or model.model.config
    return model, label_indexes(dict(config.id2label))


def _load() -> _Slot:
    if _slot.state in ("ready", "failed", "disabled"):
        return _slot
    with _lock:
        if _slot.state in ("ready", "failed", "disabled"):
            return _slot
        settings = get_settings()
        _slot.model_id = settings.proof_model
        if not settings.proof_mode:
            _slot.state = "disabled"
            _slot.error = "PROOF_MODE=false"
            return _slot
        _slot.state = "loading"
        started = time.perf_counter()
        try:
            _slot.model, _slot.labels = load_model(_slot.model_id)
            _slot.state = "ready"
            _slot.load_ms = int((time.perf_counter() - started) * 1000)
            logger.info("proof-mode NLI model ready in %d ms", _slot.load_ms)
        except Exception as error:  # missing extra, no network for the download, low memory
            _slot.state = "failed"
            _slot.error = f"{type(error).__name__}: {str(error)[:200]}"
            logger.warning("proof-mode NLI model unavailable: %s", _slot.error)
    return _slot


def predict(model: Any, labels: dict[str, int], pairs: list[tuple[str, str]]) -> list[NliScore]:
    """Score pairs with an already-loaded model."""
    import numpy as np

    raw = model.predict(pairs, batch_size=BATCH_SIZE, apply_softmax=True, show_progress_bar=False)
    probs = np.asarray(raw, dtype=float).reshape(len(pairs), -1)
    return [
        NliScore(
            entailment=float(row[labels["entailment"]]),
            contradiction=float(row[labels["contradiction"]]),
            neutral=float(row[labels["neutral"]]),
        )
        for row in probs
    ]


def score_pairs(pairs: list[tuple[str, str]]) -> list[NliScore] | None:
    """NLI probabilities for each (premise, hypothesis) pair, or None if the model is not loaded."""
    slot = _load()
    if slot.state != "ready":
        return None
    if not pairs:
        return []
    started = time.perf_counter()
    try:
        scores = predict(slot.model, slot.labels, pairs)
    except Exception as error:
        logger.warning("proof-mode NLI model failed: %s", type(error).__name__)
        return None
    slot.last_ms = int((time.perf_counter() - started) * 1000)
    return scores


def model_name() -> str:
    """The configured NLI model id."""
    return _slot.model_id or get_settings().proof_model


def warm_up() -> None:
    """Load the model now (called in a background thread at start-up)."""
    _load()


def status() -> dict[str, Any]:
    """Load state for the AI-stack status page."""
    return {
        "name": model_name(),
        "job": "Proof mode: checks each answer sentence against its cited passage",
        "runs": "local",
        "state": _slot.state,
        "detail": _slot.error,
        "load_ms": _slot.load_ms,
        "last_ms": _slot.last_ms,
    }
