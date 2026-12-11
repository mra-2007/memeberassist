"""Local OCR for uploaded claim images: RapidOCR (ONNX), AI stack #14.

The image is read on this server and never sent anywhere. RapidOCR finds text
boxes and recognises each one; this module puts the boxes back into reading
order (top to bottom, then left to right on the same line) so a statement's
"label: value" lines come out whole.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

MODEL_NAME = "RapidOCR (PP-OCR ONNX models)"


@dataclass
class OcrLine:
    """One recognised line of text."""

    text: str
    confidence: float


class _Engine:
    """The RapidOCR engine, loaded once on first use."""

    def __init__(self) -> None:
        self._engine: Any = None
        self._lock = threading.Lock()
        self.state = "not_loaded"
        self.detail = ""
        self.load_ms: int | None = None
        self.last_ms: int | None = None

    def get(self) -> Any:
        with self._lock:
            if self._engine is None:
                started = time.perf_counter()
                try:
                    from rapidocr_onnxruntime import RapidOCR

                    self._engine = RapidOCR()
                except Exception as error:  # the ocr extra is not installed
                    self.state = "failed"
                    self.detail = (
                        f"{type(error).__name__}: {str(error)[:160]} (uv sync --extra ocr)"
                    )
                    raise OcrUnavailableError(self.detail) from error
                self.state = "ready"
                self.detail = ""
                self.load_ms = int((time.perf_counter() - started) * 1000)
            return self._engine


class OcrUnavailableError(RuntimeError):
    """RapidOCR is not installed or failed to load."""


_engine = _Engine()


def _reading_order(boxes: list[tuple[float, float, float, str, float]]) -> list[OcrLine]:
    """Group boxes whose vertical centres are close into lines, left to right."""
    lines: list[list[tuple[float, float, float, str, float]]] = []
    for box in sorted(boxes, key=lambda b: (b[1], b[0])):
        _, centre, height, _, _ = box
        if lines:
            last = lines[-1]
            last_centre = sum(b[1] for b in last) / len(last)
            if abs(centre - last_centre) <= max(height, last[0][2]) * 0.5:
                last.append(box)
                continue
        lines.append([box])
    result = []
    for line in lines:
        ordered = sorted(line, key=lambda b: b[0])
        text = " ".join(b[3] for b in ordered).strip()
        if text:
            result.append(OcrLine(text, min(b[4] for b in ordered)))
    return result


def read_image(image: Any) -> list[OcrLine]:
    """Recognise the text in an image (a numpy RGB/BGR array or encoded bytes).

    Raises:
        OcrUnavailableError: RapidOCR is not installed.
    """
    engine = _engine.get()
    started = time.perf_counter()
    raw, _ = engine(image)
    _engine.last_ms = int((time.perf_counter() - started) * 1000)
    boxes = []
    for points, text, score in raw or []:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        boxes.append((min(xs), (min(ys) + max(ys)) / 2, max(ys) - min(ys), str(text), float(score)))
    return _reading_order(boxes)


def status() -> dict[str, Any]:
    """Load state for the AI-stack status page."""
    return {
        "name": MODEL_NAME,
        "job": "Reads text from uploaded claim images, on this server",
        "runs": "local",
        "state": _engine.state,
        "detail": _engine.detail,
        "load_ms": _engine.load_ms,
        "last_ms": _engine.last_ms,
    }
