"""Admin views: AI-stack status, the audit log and live usage figures."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import registry
from app.auth.deps import require_role
from app.db.models import AuditLog, Claim, Conversation, Feedback, Handoff, Message, User
from app.db.session import get_db
from app.gateway import audit

router = APIRouter(prefix="/api/admin", tags=["admin"])
_admin = require_role("admin")


@router.get("/models")
def models(probe: bool = Query(False), _: User = Depends(_admin)) -> dict[str, Any]:
    """Live AI-stack status. ``probe=true`` makes one real call per provider."""
    return registry.status(probe=probe)


@router.get("/audit")
def audit_log(
    limit: int = Query(50, ge=1, le=200), _: User = Depends(_admin), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Recent audit events and whether the hash chain is intact."""
    report = audit.verify_chain(db)
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return {
        "chain": {
            "ok": report.ok,
            "rows": report.rows,
            "first_bad_id": report.first_bad_id,
            "reason": report.reason,
        },
        "events": [
            {
                "id": r.id,
                "ts": r.ts,
                "user_id": r.user_id,
                "conversation_id": r.conversation_id,
                "event": r.event,
                "details": r.details_masked,
                "hash": r.hash[:12],
            }
            for r in rows
        ],
    }


def _counts(db: Session, column: Any, *where: Any) -> dict[str, int]:
    query = select(column, func.count()).group_by(column)
    for clause in where:
        query = query.where(clause)
    return {str(key): count for key, count in db.execute(query).all() if key is not None}


@router.get("/insights")
def insights(_: User = Depends(_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Usage and claims figures, computed from the live tables on each call."""
    conversations = db.scalar(select(func.count()).select_from(Conversation)) or 0
    handed_off = (
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.handoff_id.is_not(None))
        )
        or 0
    )
    answers = Message.role == "assistant"
    latency = db.scalar(
        select(func.avg(Message.latency_ms)).where(answers, Message.path == "answered")
    )
    denied = db.scalar(select(func.count()).select_from(Claim).where(Claim.status == "DENIED")) or 0
    claims = db.scalar(select(func.count()).select_from(Claim)) or 0
    return {
        "chat": {
            "conversations": conversations,
            "handed_off": handed_off,
            "containment_rate": (
                round(1 - handed_off / conversations, 3) if conversations else None
            ),
            "answers_by_path": _counts(db, Message.path, answers),
            "questions_by_intent": _counts(db, Message.intent, Message.role == "user"),
            "handoffs_by_trigger": _counts(db, Handoff.trigger),
            "blocked_attempts": db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.event == "input_blocked")
            )
            or 0,
            "feedback": {
                "up": db.scalar(
                    select(func.count()).select_from(Feedback).where(Feedback.rating > 0)
                )
                or 0,
                "down": db.scalar(
                    select(func.count()).select_from(Feedback).where(Feedback.rating < 0)
                )
                or 0,
            },
            "avg_answer_ms": int(latency) if latency is not None else None,
            "models_used": _counts(db, Message.model_used, answers),
        },
        "claims": {
            "total": claims,
            "denied": denied,
            "denial_rate": round(denied / claims, 3) if claims else None,
            "by_status": _counts(db, Claim.status),
            "denials_by_reason": _counts(db, Claim.denial_code, Claim.status == "DENIED"),
        },
        "synthetic_data": True,
    }
