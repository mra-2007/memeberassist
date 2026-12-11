"""Claim-statement upload (explain-my-claim, Phase 9).

The member uploads a PDF or photo of a claim statement or Explanation of
Benefits. It is read on this server, filtered, masked into the chat's vault and
only the masked text is stored; the file itself is never written to disk by us
and never sent to a language model. The member then asks about it in chat,
where the ``explain_statement`` tool hands the masked text to the gateway.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.config import get_settings
from app.db.models import Conversation, User
from app.db.session import get_db
from app.gateway import audit
from app.gateway.rate_limit import limiter
from app.gateway.secure_gateway import build_deny_list
from app.gateway.vault import vault_store
from app.services import statements

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

UPLOADS_PER_MINUTE = 5


@router.post("/statement")
def upload_statement(
    file: UploadFile = File(...),
    conversation_id: int | None = Form(default=None),
    user: User = Depends(require_role("member")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read, mask and store a claim statement; return what was found (no document text)."""
    allowed, retry_after = limiter.allow(f"upload:{user.id}", UPLOADS_PER_MINUTE)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Please wait {retry_after} seconds before uploading again.",
            headers={"Retry-After": str(retry_after)},
        )
    member = user.member
    if member is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed for this account.")

    limit = get_settings().max_upload_bytes
    try:
        data = file.file.read(limit + 1)
    finally:
        file.file.close()  # the spooled temporary copy, if any, is deleted here
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"Files are limited to {limit // (1024 * 1024)} MB.",
        )

    conversation = None
    if conversation_id is not None:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None or conversation.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    if conversation is None:
        conversation = Conversation(user_id=user.id)
        db.add(conversation)
        db.commit()

    try:
        processed = statements.process_upload(
            db,
            user=user,
            conversation=conversation,
            data=data,
            vault=vault_store.get(conversation.id),
            deny_list=build_deny_list(user, member),
        )
    except statements.StatementError as error:
        audit.append_event(db, event="upload_rejected", user_id=user.id,
                           conversation_id=conversation.id, details={"reason": str(error)[:120]})  # fmt: skip
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    finally:
        del data

    details = processed.upload.details
    audit.append_event(
        db, event="statement_upload", user_id=user.id, conversation_id=conversation.id,
        details={
            "upload_id": processed.upload.id, "format": details["format"],
            "method": details["method"], "pages": details["pages"],
            "removed_instruction_lines": details["removed_instruction_lines"],
        },
    )  # fmt: skip
    return processed.summary
