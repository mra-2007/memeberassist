"""Human handoff: the member's "Talk to a person" button and the agent console."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user, require_role
from app.db.models import Conversation, Handoff, Message, User
from app.db.session import get_db
from app.gateway import audit
from app.gateway.secure_gateway import conversation_state
from app.gateway.vault import vault_store
from app.services import copilot, handoffs, sentiment

router = APIRouter(prefix="/api", tags=["handoff"])


class HandoffRequest(BaseModel):
    """Ask for a person on an existing conversation."""

    conversation_id: int


@router.post("/handoff")
def request_handoff(
    body: HandoffRequest, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The always-visible "Talk to a person" button."""
    conversation = db.get(Conversation, body.conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    handoff = handoffs.create_handoff(
        db, conversation=conversation, trigger="member_button",
        turns=conversation_state(conversation.id).history,
    )  # fmt: skip
    audit.append_event(
        db, event="handoff", user_id=user.id, conversation_id=conversation.id,
        details={"trigger": "member_button", "handoff_id": handoff.id},
    )  # fmt: skip
    return {"handoff_id": handoff.id, "message": handoffs.HANDOFF_NOTICE}


def _view(db: Session, handoff: Handoff) -> dict[str, Any]:
    """A handoff as the agent console shows it.

    Agents are authorised staff, so placeholders are turned back into real
    values while the conversation's vault is still in memory. After a restart
    the vault is gone and the masked text is shown as stored.
    """
    conversation = db.get(Conversation, handoff.conversation_id)
    owner = db.get(User, conversation.user_id) if conversation else None
    vault = vault_store.peek(handoff.conversation_id)
    show = vault.unmask if vault is not None else (lambda text: text)
    messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == handoff.conversation_id)
        .order_by(Message.id)
    ).all()
    scores = [
        float(m.frustration) for m in messages if m.role == "user" and m.frustration is not None
    ]
    return {
        "id": handoff.id,
        "status": handoff.status,
        "trigger": handoff.trigger,
        "created_at": handoff.created_at,
        "resolved_at": handoff.resolved_at,
        "summary": show(handoff.summary_masked),
        "unmasked": vault is not None,
        "member": {
            "display_name": owner.display_name if owner else "Unknown",
            "member_id": owner.member_id if owner else None,
        },
        "max_frustration": float(conversation.max_frustration or 0) if conversation else 0.0,
        "sentiment": {**sentiment.snapshot(scores).as_dict(), "trend": scores},
        "transcript": [
            {
                "role": "agent" if m.role == "system" and m.path == "handoff" else m.role,
                "text": show(m.text_masked),
                "path": m.path,
                "at": m.created_at,
                "frustration": float(m.frustration) if m.frustration is not None else None,
            }
            for m in messages
        ],
    }


@router.get("/agent/handoffs")
def list_handoffs(
    _: User = Depends(require_role("agent", "admin")), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The agent's queue, newest first."""
    rows = db.scalars(select(Handoff).order_by(Handoff.id.desc()).limit(50)).all()
    return {"handoffs": [_view(db, row) for row in rows]}


@router.post("/agent/handoffs/{handoff_id}/resolve")
def resolve(
    handoff_id: int,
    agent: User = Depends(require_role("agent", "admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark a handoff resolved."""
    handoff = db.get(Handoff, handoff_id)
    if handoff is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Handoff not found.")
    handoffs.resolve_handoff(db, handoff, agent.id)
    audit.append_event(
        db, event="handoff_resolved", user_id=agent.id, conversation_id=handoff.conversation_id,
        details={"handoff_id": handoff.id},
    )  # fmt: skip
    return {"handoff": _view(db, handoff)}


# ---------------------------------------------------------------------------
# agent copilot: case brief, draft reply, sending the reply
# ---------------------------------------------------------------------------
class AgentReply(BaseModel):
    """The reply an agent sends to the member."""

    text: str = Field(min_length=1, max_length=copilot.MAX_REPLY_CHARS)


def _handoff_or_404(db: Session, handoff_id: int) -> Handoff:
    handoff = db.get(Handoff, handoff_id)
    if handoff is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Handoff not found.")
    return handoff


@router.get("/agent/handoffs/{handoff_id}/copilot")
def copilot_view(
    handoff_id: int,
    _: User = Depends(require_role("agent", "admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The case brief (no language model) and the draft, if one was written already."""
    handoff = _handoff_or_404(db, handoff_id)
    draft = copilot.cached_draft(handoff.id)
    vault = vault_store.peek(handoff.conversation_id)
    return {
        "brief": copilot.build_brief(db, handoff).as_dict(),
        "draft": copilot.draft_view(draft, vault) if draft else None,
    }


@router.post("/agent/handoffs/{handoff_id}/copilot/draft")
def copilot_draft(
    handoff_id: int,
    agent: User = Depends(require_role("agent", "admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Write the draft reply: one language-model call per handoff, then cached."""
    from app.rag.answer import search

    handoff = _handoff_or_404(db, handoff_id)
    fresh = copilot.cached_draft(handoff.id) is None
    draft = copilot.write_draft(db, handoff, search=search)
    if fresh:
        audit.append_event(
            db, event="copilot_draft", user_id=agent.id, conversation_id=handoff.conversation_id,
            details={"handoff_id": handoff.id, "source": draft.source, "model": draft.model,
                     "cited": list(draft.cited)},
        )  # fmt: skip
    return {"draft": copilot.draft_view(draft, vault_store.peek(handoff.conversation_id))}


@router.post("/agent/handoffs/{handoff_id}/reply")
def send_agent_reply(
    handoff_id: int,
    body: AgentReply,
    agent: User = Depends(require_role("agent", "admin")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Send the agent's (edited) reply to the member's chat. Stored masked."""
    handoff = _handoff_or_404(db, handoff_id)
    try:
        row = copilot.send_reply(db, handoff, body.text)
    except copilot.CopilotError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    draft = copilot.cached_draft(handoff.id)
    audit.append_event(
        db, event="agent_reply", user_id=agent.id, conversation_id=handoff.conversation_id,
        details={"handoff_id": handoff.id, "message_id": row.id,
                 "edited": draft is None or body.text.strip() != copilot.draft_view(
                     draft, vault_store.peek(handoff.conversation_id))["text"].strip()},
    )  # fmt: skip
    return {"handoff": _view(db, handoff)}


@router.get("/handoff/{conversation_id}/replies")
def member_replies(
    conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Replies a care-team agent sent on the member's own conversation."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    return {"replies": copilot.agent_replies(db, conversation_id)}
