"""Appeal-letter downloads: the only place real personal details enter a letter.

The stored draft is masked. On download the server rebuilds the letter's
placeholder map from the database and fills it in, so the real name, member id,
address and claim id never pass through a language model.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.db.models import AppealLetter, User
from app.db.session import get_db
from app.gateway import audit
from app.services import appeals

router = APIRouter(prefix="/api/appeals", tags=["appeals"])

_FORMATS = {
    "pdf": ("application/pdf", appeals.render_pdf),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        appeals.render_docx,
    ),
    "txt": ("text/plain; charset=utf-8", lambda letter: appeals.render_text(letter).encode()),
}


@router.get("/{letter_id}/{fmt}")
def download_letter(
    letter_id: int, fmt: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> Response:
    """Download one of the signed-in member's appeal letters as PDF or DOCX."""
    if fmt not in _FORMATS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown format.")
    letter = db.get(AppealLetter, letter_id)
    if letter is None or letter.user_id != user.id:
        # Same answer for "not yours" and "does not exist".
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Letter not found.")
    try:
        filled = appeals.fill(db, letter)
    except appeals.AppealError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error

    media_type, render = _FORMATS[fmt]
    audit.append_event(
        db, event="appeal_download", user_id=user.id, conversation_id=letter.conversation_id,
        details={"letter_id": letter.id, "format": fmt},
    )  # fmt: skip
    return Response(
        content=render(filled),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="appeal-letter-{letter.id}.{fmt}"',
            "Cache-Control": "no-store",
        },
    )
