"""Cross-encoder reranking: BAAI/bge-reranker-base, run locally.

The reranker reads the query and a candidate passage together, which lets it
judge relevance that a single-vector embedding cannot. It is the last ranking
step before the top five chunks go to the language model, and its top score is
what the confidence check reads.

**About the scale of these scores.** The model has one output head, and
``predict`` puts a sigmoid over it, so a score is between 0 and 1. The useful
range is not spread evenly. Measured on this knowledge base: a glossary question
against its own definition scores above 0.97, while a real coverage question
against the correct Summary of Benefits and Coverage row scores in the hundredths
or lower, because a terse benefit row shares little surface vocabulary with the
way a member asks about it. Ranking stays correct — the right chunk beats the
wrong one by orders of magnitude — but an absolute threshold must be calibrated
on real questions rather than assumed from the 0-1 range. That calibration is
``app/rag/confidence.py``, and it records the date and the data it was fitted on.

**Two engines, one model.** By default PyTorch runs the model. With
``RERANKER_BACKEND=onnx`` the same weights are exported once to ONNX and run by
ONNX Runtime (already installed: Chroma depends on it), which is usually much
faster on a laptop CPU. The export is a format change, not a different or
smaller model, so the scores match PyTorch's to within float rounding;
``tests/test_reranker_onnx.py`` checks that, and ``manage.py eval-retrieval``
confirms it on the real index.
"""

from __future__ import annotations

import inspect
import logging
import os
import threading
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.config import DATA_DIR, get_settings

logger = logging.getLogger(__name__)

#: The reranker the confidence threshold was calibrated against. Recorded in the
#: index manifest alongside the embedding model.
RERANKER_MODEL = "BAAI/bge-reranker-base"

#: Engines that can run the reranker. "onnx" runs the exact weights (scores
#: match PyTorch to ~1e-7). "onnx-int8" stores the weights as 8-bit integers,
#: one scale per weight row ("per channel"): about 2-3x faster on CPU, with
#: scores that move slightly, so ``manage.py rerank-bench`` checks the hit rate
#: before it is recommended.
#: "openvino-cpu" and "openvino-gpu" run the same export through Intel OpenVINO,
#: the second on Intel integrated graphics (16-bit floats, checked the same way).
BACKENDS = ("torch", "onnx", "onnx-int8", "openvino-cpu", "openvino-gpu")

#: Where the ONNX export is kept (git-ignored), so it happens once, not per start.
EXPORT_DIR = DATA_DIR / "cache" / "models"

#: Longest query+passage the model reads, as for the PyTorch engine.
MAX_TOKENS = 512

#: Pairs per forward pass. Every pair in a batch is padded to the longest one,
#: and candidate chunks vary a lot in length, so small batches waste less work:
#: measured on a 4-core box with 20 candidates of 150-480 tokens, 4 per batch
#: took 3.8 s against 4.6 s for 16. Padding is masked, so scores are identical.
BATCH_SIZE = 4


class Scorer(Protocol):
    """What ``rerank`` needs from either engine."""

    def predict(
        self, pairs: list[tuple[str, str]], *, batch_size: int, show_progress_bar: bool
    ) -> Any: ...


def reranker_backend() -> str:
    """The configured engine, checked against the ones that exist."""
    backend = get_settings().reranker_backend.strip().lower() or "torch"
    if backend not in BACKENDS:
        raise ValueError(f"RERANKER_BACKEND must be one of {BACKENDS}, not {backend!r}")
    return backend


class _ExportedCrossEncoder(ABC):
    """Shared half of the exported engines: same tokenizer, batching and sigmoid as PyTorch."""

    input_names: set[str]

    def __init__(self, model_name: str, *, max_length: int = MAX_TOKENS) -> None:
        from transformers import AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.max_length = max_length

    @abstractmethod
    def _logits(self, feeds: dict[str, np.ndarray]) -> np.ndarray:
        """Run the graph on one tokenized batch and return its logits."""

    def predict(
        self,
        pairs: list[tuple[str, str]],
        *,
        batch_size: int = BATCH_SIZE,
        show_progress_bar: bool = False,  # noqa: ARG002 -- same call shape as CrossEncoder
    ) -> np.ndarray:
        """Sigmoid relevance score per pair, in the order given."""
        # Longest first, so each batch pads to a similar length (as PyTorch's does).
        order = sorted(range(len(pairs)), key=lambda i: -len(pairs[i][0]) - len(pairs[i][1]))
        scores = np.zeros(len(pairs), dtype=np.float32)
        for start in range(0, len(order), batch_size):
            batch = order[start : start + batch_size]
            features = self.tokenizer(
                [pairs[i][0] for i in batch],
                [pairs[i][1] for i in batch],
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="np",
            )
            feeds = {
                name: np.asarray(value, dtype=np.int64)
                for name, value in features.items()
                if name in self.input_names
            }
            logits = np.asarray(self._logits(feeds), dtype=np.float32)[:, 0]
            scores[batch] = 1.0 / (1.0 + np.exp(-logits))
        return scores


class OnnxCrossEncoder(_ExportedCrossEncoder):
    """The cross-encoder run by ONNX Runtime on the CPU."""

    def __init__(
        self, model_name: str, onnx_path: Path, *, max_length: int = MAX_TOKENS, threads: int = 0
    ) -> None:
        import onnxruntime as ort

        super().__init__(model_name, max_length=max_length)
        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if threads > 0:
            options.intra_op_num_threads = threads
        self.session = ort.InferenceSession(
            str(onnx_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.input_names = {i.name for i in self.session.get_inputs()}

    def _logits(self, feeds: dict[str, np.ndarray]) -> np.ndarray:
        return np.asarray(self.session.run(None, feeds)[0])


class OpenVinoCrossEncoder(_ExportedCrossEncoder):
    """The cross-encoder run by Intel OpenVINO, on the CPU or Intel integrated graphics.

    Reads the same ONNX export as ``OnnxCrossEncoder``. On the GPU, OpenVINO
    computes in 16-bit floats by default, so scores move slightly; the bench
    checks the hit rate before recommending it. OpenVINO's usage telemetry is
    switched off before the library is imported.
    """

    def __init__(
        self,
        model_name: str,
        onnx_path: Path,
        *,
        device: str = "CPU",
        max_length: int = MAX_TOKENS,
        threads: int = 0,
    ) -> None:
        os.environ["OPENVINO_TELEMETRY_OPTOUT"] = "1"
        import openvino as ov

        core = ov.Core()
        if device not in core.available_devices:
            raise RuntimeError(
                f"OpenVINO device {device} not found (available: {core.available_devices})"
            )
        super().__init__(model_name, max_length=max_length)
        config: dict[str, Any] = {
            "PERFORMANCE_HINT": "LATENCY",
            # Compiled GPU kernels are cached, so only the first start is slow.
            "CACHE_DIR": str(EXPORT_DIR / "openvino_cache"),
        }
        if threads > 0 and device == "CPU":
            config["INFERENCE_NUM_THREADS"] = threads
        self.compiled = core.compile_model(core.read_model(str(onnx_path)), device, config)
        self.input_names = {name for port in self.compiled.inputs for name in port.get_names()}
        self._lock = threading.Lock()  # an infer request serves one call at a time
        self._request = self.compiled.create_infer_request()

    def _logits(self, feeds: dict[str, np.ndarray]) -> np.ndarray:
        with self._lock:
            result = self._request.infer(feeds)
            return np.array(result[self.compiled.output(0)])


def export_onnx(model_name: str, onnx_path: Path) -> None:
    """Export a Hugging Face sequence-classification model to ONNX, once."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model_name)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_name, attn_implementation="eager"
    ).eval()
    sample = tokenizer(["question"], ["a passage"], return_tensors="pt")
    # Graph inputs take the order of forward()'s parameters, not the tokenizer's.
    params = [n for n in inspect.signature(model.forward).parameters if n != "self"]
    names = [n for n in params if n in sample]
    if names != params[: len(names)]:
        raise RuntimeError(f"cannot pass {names} positionally to {type(model).__name__}")
    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    partial = onnx_path.with_suffix(".partial")
    with torch.inference_mode():
        torch.onnx.export(
            model,
            tuple(sample[n] for n in names),
            str(partial),
            input_names=names,
            output_names=["logits"],
            dynamic_axes={**{n: {0: "batch", 1: "tokens"} for n in names}, "logits": {0: "batch"}},
            opset_version=17,
            dynamo=False,
        )
    partial.replace(onnx_path)  # never leave a half-written model behind
    logger.info("exported %s to %s", model_name, onnx_path)


def quantized_path(onnx_path: Path) -> Path:
    """The 8-bit copy of an exported model, made on first use."""
    # Per-channel scales halve the score error of a single scale per tensor at
    # the same speed (measured on a model of this shape); the file name changed
    # with the method so an older per-tensor copy is never picked up.
    quantized = onnx_path.with_name(onnx_path.stem + ".int8pc.onnx")
    if not quantized.exists():
        from onnxruntime.quantization import QuantType, quantize_dynamic

        partial = quantized.with_suffix(".partial")
        quantize_dynamic(
            str(onnx_path), str(partial), weight_type=QuantType.QInt8, per_channel=True
        )
        partial.replace(quantized)
        logger.info("wrote 8-bit reranker %s", quantized)
    return quantized


def onnx_path_for(model_name: str) -> Path:
    """Where the ONNX export of a model lives."""
    return EXPORT_DIR / f"{model_name.replace('/', '__')}.onnx"


def load_scorer(backend: str, *, threads: int = 0) -> Scorer:
    """Load the reranker on one engine.

    Args:
        backend: One of ``BACKENDS``.
        threads: CPU threads for inference; 0 keeps the library's default. On
            a laptop with fast and slow cores the default (every core) can be
            slower than the fast cores alone, because each step waits for the
            slowest thread. For PyTorch this sets the process-wide thread count.
    """
    if backend not in BACKENDS:
        raise ValueError(f"RERANKER_BACKEND must be one of {BACKENDS}, not {backend!r}")
    logger.info("loading reranker %s (%s, threads=%s)", RERANKER_MODEL, backend, threads or "auto")
    if backend.startswith("openvino-"):
        path = onnx_path_for(RERANKER_MODEL)
        if not path.exists():
            export_onnx(RERANKER_MODEL, path)
        device = backend.removeprefix("openvino-").upper()
        return OpenVinoCrossEncoder(RERANKER_MODEL, path, device=device, threads=threads)
    if backend in ("onnx", "onnx-int8"):
        path = onnx_path_for(RERANKER_MODEL)
        if not path.exists():
            export_onnx(RERANKER_MODEL, path)
        if backend == "onnx-int8":
            path = quantized_path(path)
        return OnnxCrossEncoder(RERANKER_MODEL, path, threads=threads)
    import torch
    from sentence_transformers import CrossEncoder

    if threads > 0:
        torch.set_num_threads(threads)
    model: Scorer = CrossEncoder(RERANKER_MODEL)
    return model


@lru_cache(maxsize=1)
def get_reranker() -> Scorer:
    """Load the cross-encoder once per process, on the configured engine and threads."""
    return load_scorer(reranker_backend(), threads=get_settings().reranker_threads)


def rerank(query: str, passages: list[str], *, batch_size: int = BATCH_SIZE) -> list[float]:
    """Score each passage against the query.

    Args:
        query: The member's question, already rewritten to stand alone.
        passages: Candidate chunk texts.
        batch_size: Pairs per forward pass.

    Returns:
        One score per passage, in the order the passages were given, each in
        0-1 where higher is more relevant.
    """
    if not passages:
        return []
    scores = get_reranker().predict(
        [(query, passage) for passage in passages],
        batch_size=batch_size,
        show_progress_bar=False,
    )
    return [float(score) for score in scores]
