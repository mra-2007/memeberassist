"""The chat endpoint: one message in, a stream of events out.

The response is a server-sent event stream read with ``fetch``. Events:

* ``stage`` — what the assistant is doing ("Checking your plan documents…");
* ``delta`` — a piece of the reply. The whole reply has already passed the
  output guard before the first piece is sent, so nothing unvalidated is ever
  streamed;
* ``done`` — the full reply, its cited sources and the pipeline trace for the
  Security view.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth.deps import require_role
from app.config import get_settings
from app.db.models import Conversation, User
from app.db.session import get_session_factory
from app.gateway.rate_limit import limiter
from app.gateway.secure_gateway import handle_message

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    """One chat message."""

    # The gateway enforces the real length limit and replies politely; this cap
    # only stops absurd payloads before they are parsed further.
    message: str = Field(max_length=8000)
    conversation_id: int | None = None
    detailed: bool = Field(default=False, description='"Tell me more" on the previous answer')


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"


@router.post("")
def chat(
    body: ChatRequest, user: User = Depends(require_role("member", "provider"))
) -> StreamingResponse:
    """Send a message through the SecureGateway and stream the reply."""
    settings = get_settings()
    allowed, retry_after = limiter.allow(f"chat:{user.id}", settings.rate_limit_per_minute)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"You're sending messages quickly. Please wait {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
    user_id = user.id

    def stream() -> Iterator[str]:
        # The request-scoped session is closed once this function returns the
        # response object, so the stream opens its own for as long as it runs.
        db = get_session_factory()()
        try:
            owner = db.get(User, user_id)
            if owner is None:
                return
            conversation = None
            if body.conversation_id is not None:
                conversation = db.get(Conversation, body.conversation_id)
                if conversation is None or conversation.user_id != owner.id:
                    yield _sse({"type": "error", "detail": "Conversation not found."})
                    return
            if conversation is None:
                conversation = Conversation(user_id=owner.id)
                db.add(conversation)
                db.commit()
            for event in handle_message(
                db, user=owner, conversation=conversation, text=body.message, detailed=body.detailed
            ):
                yield _sse(event)
        finally:
            db.close()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
