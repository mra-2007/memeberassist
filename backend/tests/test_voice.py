"""Phase 14: voice input.

Done-when (specification 3.3 #6): 5 spoken test questions transcribed and
answered. That is checked end to end, with the real Whisper model and the real
language model, by ``manage.py voice-check``; the slow test at the bottom runs
the transcription half when the clips exist.

The fast tests stand in for the Whisper model only to test plumbing (rule
2.1.7): limits, error handling, access control, audit content, and that a
transcript gets no special path into the chat — it is sent through
``/api/chat`` like typed text and meets the same guards.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import func, select

from app.ai import stt
from app.config import get_settings
from app.db.models import AuditLog, Member
from app.db.session import session_scope
from scripts.voice_check import AUDIO_DIR, VOICE_DIR, word_error_rate


# ---------------------------------------------------------------------------
# a stand-in for the Whisper model (plumbing only)
# ---------------------------------------------------------------------------
@dataclass
class _Segment:
    text: str


@dataclass
class _Info:
    duration: float


class FakeWhisper:
    """Returns a fixed transcript; records that segments were consumed lazily."""

    def __init__(self, text: str = " Is an MRI covered", duration: float = 3.0) -> None:
        self.text = text
        self.duration = duration
        self.fail_decode = False
        self.consumed = False

    def transcribe(self, audio: Any, **options: Any) -> tuple[Iterator[_Segment], _Info]:
        if self.fail_decode:
            raise ValueError("Invalid data found when processing input")
        assert options["language"] == "en" and options["vad_filter"] is True
        assert audio.read(4) == b"RIFF"

        def segments() -> Iterator[_Segment]:
            self.consumed = True
            for part in self.text.split("|"):
                yield _Segment(part)

        return segments(), _Info(self.duration)


@pytest.fixture
def whisper(monkeypatch: pytest.MonkeyPatch) -> FakeWhisper:
    fake = FakeWhisper()
    monkeypatch.setattr(stt._engine, "_model", fake)
    return fake


AUDIO = b"RIFF" + b"\x00" * 2000


def test_transcribe_joins_segments_and_reports_timing(whisper: FakeWhisper) -> None:
    whisper.text = " Is an MRI| covered under my plan? "
    result = stt.transcribe(AUDIO)
    assert result.text == "Is an MRI covered under my plan?"
    assert result.duration_seconds == 3.0 and result.transcribe_ms >= 0


def test_long_recordings_are_refused_before_decoding(whisper: FakeWhisper) -> None:
    whisper.duration = get_settings().voice_max_seconds + 1
    with pytest.raises(stt.AudioError, match="limited"):
        stt.transcribe(AUDIO)
    assert whisper.consumed is False


def test_silence_and_unreadable_audio_are_audio_errors(whisper: FakeWhisper) -> None:
    whisper.text = "   "
    with pytest.raises(stt.AudioError, match="No speech"):
        stt.transcribe(AUDIO)
    whisper.fail_decode = True
    with pytest.raises(stt.AudioError, match="could not be read"):
        stt.transcribe(AUDIO)


def test_transcript_is_capped_at_the_chat_message_limit(whisper: FakeWhisper) -> None:
    whisper.text = "word " * 1000
    assert len(stt.transcribe(AUDIO).text) == get_settings().max_message_chars


def test_word_error_rate() -> None:
    assert (
        word_error_rate("What is my remaining deductible?", "what is my remaining deductible") == 0
    )
    assert word_error_rate("a b c d", "a x c") == 0.5


def test_the_test_set_has_five_questions() -> None:
    questions = yaml.safe_load((VOICE_DIR / "questions.yaml").read_text(encoding="utf-8"))
    assert len(questions) == 5 and len({q["id"] for q in questions}) == 5


async def test_transcribe_requires_sign_in(client: AsyncClient) -> None:
    r = await client.post("/api/voice/transcribe", files={"file": ("q.webm", AUDIO)})
    assert r.status_code == 401


def test_the_voice_module_never_imports_an_llm_sdk() -> None:
    for module in ("app/ai/stt.py", "app/api/voice.py"):
        source = (Path(__file__).resolve().parents[1] / module).read_text(encoding="utf-8")
        assert "llm_router" not in source and "genai" not in source and "openai" not in source


# ---------------------------------------------------------------------------
# with the seeded database
# ---------------------------------------------------------------------------
def _seeded() -> bool:
    try:
        with session_scope() as db:
            return bool(db.scalar(select(func.count()).select_from(Member)))
    except Exception:
        return False


seeded = pytest.mark.skipif(not _seeded(), reason="database not seeded")


def _login(username: str) -> Any:
    from fastapi.testclient import TestClient

    from app.gateway.rate_limit import limiter
    from app.main import create_app

    password = get_settings().demo_password
    if not password:
        pytest.skip("DEMO_PASSWORD not set")
    limiter.reset()
    client = TestClient(create_app())
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return client


def _post(client: Any, data: bytes = AUDIO) -> Any:
    return client.post(
        "/api/voice/transcribe",
        files={"file": ("question.webm", data, "audio/webm")},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )


@pytest.fixture
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "local_guard_models", False)
    monkeypatch.setattr(settings, "warm_models", False)


@seeded
def test_member_gets_transcript_and_audit_holds_no_words(whisper: FakeWhisper, quiet: None) -> None:
    whisper.text = " What is my remaining deductible?"
    client = _login("M10234")
    r = _post(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transcript"] == "What is my remaining deductible?"
    assert "deleted" in body["note"]
    with session_scope() as db:
        row = db.scalars(
            select(AuditLog)
            .where(AuditLog.event == "voice_transcribed")
            .order_by(AuditLog.id.desc())
        ).first()
        assert row is not None
        assert "deductible" not in json.dumps(row.details_masked)
        assert set(row.details_masked) == {"seconds", "ms", "chars"}


@seeded
def test_csrf_size_and_role_limits(whisper: FakeWhisper, quiet: None) -> None:
    member = _login("M10234")
    no_csrf = member.post("/api/voice/transcribe", files={"file": ("q.webm", AUDIO)})
    assert no_csrf.status_code == 403
    too_big = _post(member, b"RIFF" + b"\x00" * get_settings().voice_max_bytes)
    assert too_big.status_code == 413
    assert _post(member, b"").status_code == 422
    assert _post(_login("provider")).status_code == 200
    assert _post(_login("agent")).status_code == 403


@seeded
def test_unavailable_model_is_a_clear_503(monkeypatch: pytest.MonkeyPatch, quiet: None) -> None:
    def missing(_: bytes) -> stt.Transcript:
        raise stt.SttUnavailableError("faster-whisper not installed")

    monkeypatch.setattr(stt, "transcribe", missing)
    r = _post(_login("M10234"))
    assert r.status_code == 503 and "type your question" in r.json()["detail"]


@seeded
def test_a_spoken_emergency_meets_the_same_safety_route(whisper: FakeWhisper, quiet: None) -> None:
    """Voice has no side door: the confirmed transcript goes through /api/chat."""
    whisper.text = " I have chest pain and can't breathe"
    client = _login("M10234")
    transcript = _post(client).json()["transcript"]
    chat = client.post(
        "/api/chat",
        json={"message": transcript},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    assert chat.status_code == 200
    blocks = [json.loads(b.split("data: ", 1)[1]) for b in chat.text.split("\n\n") if "data: " in b]
    assert blocks[-1]["path"] == "safety_route"


# ---------------------------------------------------------------------------
# the real Whisper model on the 5 spoken questions (manage.py voice-check)
# ---------------------------------------------------------------------------
@pytest.mark.slow
def test_real_whisper_transcribes_the_five_questions() -> None:
    pytest.importorskip("faster_whisper")
    questions = yaml.safe_load((VOICE_DIR / "questions.yaml").read_text(encoding="utf-8"))
    clips = [(q, AUDIO_DIR / f"{q['id']}.wav") for q in questions]
    if not all(path.exists() for _, path in clips):
        pytest.skip("run `manage.py voice-check --make-audio` first")
    for q, path in clips:
        heard = stt.transcribe(path.read_bytes()).text
        assert word_error_rate(q["text"], heard) <= 0.2, (q["text"], heard)
