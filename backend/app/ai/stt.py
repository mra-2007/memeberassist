"""Local speech-to-text for voice input: faster-whisper, AI stack #13.

The recording is decoded and transcribed in memory on this server and never
sent anywhere, to a language model or otherwise. The transcript goes back to
the member, who reads and edits it before sending; only then does it enter the
normal chat path, where the SecureGateway guards and masks it like typed text.
"""

from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


class SttUnavailableError(RuntimeError):
    """faster-whisper is not installed or its model failed to load."""


class AudioError(ValueError):
    """The recording cannot be used: unreadable, too long or silent."""


@dataclass
class Transcript:
    """What was heard, and how long it took."""

    text: str
    duration_seconds: float
    transcribe_ms: int


class _Engine:
    """The Whisper model, loaded once on first use."""

    def __init__(self) -> None:
        self._model: Any = None
        self._load_lock = threading.Lock()
        # One transcription at a time keeps memory flat on a small machine.
        self.run_lock = threading.Lock()
        self.state = "not_loaded"
        self.detail = ""
        self.load_ms: int | None = None
        self.last_ms: int | None = None

    @property
    def name(self) -> str:
        settings = get_settings()
        return f"faster-whisper {settings.whisper_model} ({settings.whisper_compute_type})"

    def get(self) -> Any:
        with self._load_lock:
            if self._model is None:
                settings = get_settings()
                started = time.perf_counter()
                self.state = "loading"
                try:
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(
                        settings.whisper_model,
                        device="cpu",
                        compute_type=settings.whisper_compute_type,
                    )
                except Exception as error:  # the voice extra is missing, or no weights
                    self.state = "failed"
                    self.detail = (
                        f"{type(error).__name__}: {str(error)[:160]} (uv sync --extra voice)"
                    )
                    raise SttUnavailableError(self.detail) from error
                self.state = "ready"
                self.detail = ""
                self.load_ms = int((time.perf_counter() - started) * 1000)
                logger.info("%s loaded in %d ms", self.name, self.load_ms)
            return self._model


_engine = _Engine()


def load() -> None:
    """Load the model now (used by ``download-models``).

    Raises:
        SttUnavailableError: faster-whisper is not installed or failed to load.
    """
    _engine.get()


def transcribe(audio: bytes) -> Transcript:
    """Transcribe an English recording (WebM/Opus, OGG, WAV, MP3 or M4A).

    The bytes stay in memory; nothing is written to disk.

    Raises:
        SttUnavailableError: faster-whisper is not installed or failed to load.
        AudioError: the audio cannot be decoded, is too long, or has no speech.
    """
    settings = get_settings()
    model = _engine.get()
    started = time.perf_counter()
    with _engine.run_lock:
        try:
            segments, info = model.transcribe(
                io.BytesIO(audio),
                language="en",
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
            )
        except Exception as error:  # PyAV could not decode the container
            raise AudioError("The recording could not be read. Please try again.") from error
        if info.duration > settings.voice_max_seconds:
            raise AudioError(f"Recordings are limited to {settings.voice_max_seconds} seconds.")
        # Segments are produced lazily; the real decoding work happens here.
        text = " ".join(segment.text.strip() for segment in segments).strip()
    elapsed = int((time.perf_counter() - started) * 1000)
    _engine.last_ms = elapsed
    if not text:
        raise AudioError("No speech was detected. Please try again.")
    return Transcript(
        text=text[: settings.max_message_chars],
        duration_seconds=round(float(info.duration), 1),
        transcribe_ms=elapsed,
    )


def status() -> dict[str, Any]:
    """Load state for the AI-stack status page."""
    return {
        "name": _engine.name,
        "job": "Turns voice questions into text, on this server",
        "runs": "local",
        "state": _engine.state,
        "detail": _engine.detail,
        "load_ms": _engine.load_ms,
        "last_ms": _engine.last_ms,
    }
