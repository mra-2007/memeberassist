"""Thumbs up / thumbs down on an answer."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.db.models import Conversation, Feedback, Message, User
from app.db.session import get_db
from app.gateway import audit
from app.gateway.masking import mask_text
from app.gateway.secure_gateway import build_deny_list, conversation_state
from app.gateway.vault import vault_store
from app.services import handoffs

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    """A rating for one assistant message."""

    message_id: int
    rating: Literal[1, -1]
    comment: str | None = Field(default=None, max_length=500)


@router.post("")
def give_feedback(
    body: FeedbackRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Store a rating. Two thumbs-down in a row hands the chat to a person."""
    message = db.get(Message, body.message_id)
    conversation = db.get(Conversation, message.conversation_id) if message else None
    if message is None or conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found.")
    if message.role != "assistant":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only answers can be rated.")

    comment = None
    if body.comment:
        vault = vault_store.get(conversation.id)
        comment = mask_text(body.comment, vault, deny_list=build_deny_list(user, user.member)).text

    row = db.scalar(select(Feedback).where(Feedback.message_id == message.id))
    if row is None:
        row = Feedback(message_id=message.id, rating=body.rating, comment_masked=comment)
        db.add(row)
    else:
        row.rating = body.rating
        row.comment_masked = comment
    db.commit()
    audit.append_event(
        db, event="feedback", user_id=user.id, conversation_id=conversation.id,
        details={"message_id": message.id, "rating": body.rating},
    )  # fmt: skip

    handoff_id = None
    if (
        body.rating < 0
        and handoffs.recent_thumbs_down(db, conversation.id) >= handoffs.THUMBS_DOWN_LIMIT
        and handoffs.open_handoff(db, conversation.id) is None
    ):
        handoff = handoffs.create_handoff(
            db, conversation=conversation, trigger="thumbs_down_twice",
            turns=conversation_state(conversation.id).history,
        )  # fmt: skip
        audit.append_event(
            db, event="handoff", user_id=user.id, conversation_id=conversation.id,
            details={"trigger": "thumbs_down_twice", "handoff_id": handoff.id},
        )  # fmt: skip
        handoff_id = handoff.id
    return {"ok": True, "handoff_id": handoff_id}
