"""Voice input (Phase 14): turn a spoken question into text, on this server.

The browser records the question and posts it here. faster-whisper transcribes
it in memory and the audio is dropped as soon as the request ends; it is never
stored or sent to a language model. The transcript goes back to the member to
read and edit. Nothing is answered here: the member sends the confirmed text
through ``/api/chat``, so voice questions pass exactly the same SecureGateway
layers (input guard, masking, safety routes, output guard) as typed ones.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.ai import stt
from app.auth.deps import require_role
from app.config import get_settings
from app.db.models import User
from app.db.session import get_db
from app.gateway import audit
from app.gateway.rate_limit import limiter

router = APIRouter(prefix="/api/voice", tags=["voice"])

TRANSCRIPTIONS_PER_MINUTE = 10


@router.post("/transcribe")
def transcribe(
    file: UploadFile = File(...),
    user: User = Depends(require_role("member", "provider")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transcribe a short recording and return the text for the user to confirm."""
    allowed, retry_after = limiter.allow(f"voice:{user.id}", TRANSCRIPTIONS_PER_MINUTE)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Please wait {retry_after} seconds before recording again.",
            headers={"Retry-After": str(retry_after)},
        )

    limit = get_settings().voice_max_bytes
    try:
        audio = file.file.read(limit + 1)
    finally:
        file.file.close()  # the spooled temporary copy, if any, is deleted here
    if len(audio) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The recording is too large.")
    if not audio:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The recording was empty.")

    try:
        result = stt.transcribe(audio)
    except stt.SttUnavailableError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Voice input is not available right now. Please type your question.",
        ) from error
    except stt.AudioError as error:
        audit.append_event(db, event="voice_rejected", user_id=user.id,
                           details={"reason": str(error)[:120]})  # fmt: skip
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    finally:
        del audio

    # Only sizes and timings are logged: the transcript is unmasked user text,
    # and is audited (masked) when the user actually sends it through chat.
    audit.append_event(
        db, event="voice_transcribed", user_id=user.id,
        details={"seconds": result.duration_seconds, "ms": result.transcribe_ms,
                 "chars": len(result.text)},
    )  # fmt: skip
    return {
        "transcript": result.text,
        "duration_seconds": result.duration_seconds,
        "transcribe_ms": result.transcribe_ms,
        "note": "Transcribed on our server; the recording was deleted.",
    }
