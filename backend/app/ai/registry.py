"""AI-stack registry: what is loaded, where it runs, and how it last behaved.

Feeds ``/api/health/models`` and the admin status page. Every entry is read
from the live process: a model shows as ready only if it is actually loaded, a
provider shows as reachable only if a real call to it succeeded. Nothing here
is a static claim.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.ai import nli, signals
from app.config import get_settings
from app.gateway import llm_router
from app.gateway.masking import ner_backend

logger = logging.getLogger(__name__)

_retrieval: dict[str, dict[str, Any]] = {
    "BAAI/bge-small-en-v1.5": {"job": "Embeddings for plan-document search", "state": "not_loaded"},
    "BAAI/bge-reranker-base": {"job": "Reranking retrieved passages", "state": "not_loaded"},
}

#: Set once the start-up warm search has finished (or been skipped), so the
#: latency script measures a warm server rather than the first, cold search.
search_warm = threading.Event()


def _load_retrieval_models() -> None:
    """Load the embedding and reranking models, recording how long each took."""
    loaders = {}
    try:
        from app.ai.embeddings import get_embedder
        from app.ai.reranker import get_reranker

        loaders = {"BAAI/bge-small-en-v1.5": get_embedder, "BAAI/bge-reranker-base": get_reranker}
    except Exception as error:  # the rag extra is not installed
        for entry in _retrieval.values():
            entry.update(state="failed", detail=f"{type(error).__name__}: {str(error)[:160]}")
        return
    for name, loader in loaders.items():
        started = time.perf_counter()
        _retrieval[name]["state"] = "loading"
        try:
            loader()
            _retrieval[name].update(
                state="ready", load_ms=int((time.perf_counter() - started) * 1000), detail=""
            )
        except Exception as error:
            _retrieval[name].update(
                state="failed", detail=f"{type(error).__name__}: {str(error)[:160]}"
            )
            logger.warning("%s failed to load: %s", name, error)


def _warm_search_path() -> None:
    """Run one throw-away search so the first member's question is not the slow one.

    Loading the weights is only part of the cost: the vector store opens its
    collection and both models run their first inference lazily, which made the
    first real question take about a minute on a 2-core machine.
    """
    try:
        from app.rag.retrieve import retrieve

        started = time.perf_counter()
        retrieve("Is an MRI covered?", plan_id=None)
        logger.info("search path warm in %d ms", int((time.perf_counter() - started) * 1000))
    except Exception as error:  # index not built yet, or the rag extra missing
        logger.warning("search warm-up skipped: %s", error)
    finally:
        search_warm.set()


def warm_up_in_background() -> None:
    """Start loading every local model without delaying server start-up."""
    settings = get_settings()

    def work() -> None:
        llm_router.warm_clients()
        if settings.warm_models:
            _load_retrieval_models()
            _warm_search_path()
        else:
            search_warm.set()
        ner_backend()
        signals.warm_up()
        nli.warm_up()

    threading.Thread(target=work, name="model-warm-up", daemon=True).start()


def status(*, probe: bool = False) -> dict[str, Any]:
    """Live status of every model and provider.

    Args:
        probe: Make one real call to each configured LLM provider. Costs a
            request per provider, so it is off unless an admin asks.
    """
    settings = get_settings()
    providers = []
    for name in dict.fromkeys([*settings.main_chain, *settings.aux_chain, "ollama"]):
        state = llm_router.check_provider(name, call=probe)
        last = llm_router.LAST_CALLS.get(name, {})
        providers.append(
            {
                "name": name,
                "model": state.model,
                "configured": state.configured,
                "reachable": state.reachable if probe else last.get("ok"),
                "detail": state.detail if probe else (last.get("detail") or state.detail),
                "last_ms": last.get("ms"),
                "runs": "local" if name == "ollama" else "cloud",
            }
        )
    local = [
        {"name": name, "runs": "local", **entry} for name, entry in _retrieval.items()
    ] + signals.status()
    from app.ai import ocr, stt

    local.append(ocr.status())
    local.append(stt.status())
    local.append(nli.status())
    local.append(
        {
            "name": "Name recognition for masking",
            "job": "Finds person names to mask",
            "runs": "local",
            "state": "ready",
            "detail": (
                "Presidio + spaCy"
                if ner_backend() == "presidio+spacy"
                else "Deny-list and intro rule (Presidio not installed: uv sync --extra security)"
            ),
        }
    )
    return {
        "privacy_mode": settings.privacy_mode,
        "main_order": settings.main_chain,
        "aux_order": settings.aux_chain,
        "providers": providers,
        "local_models": local,
    }
