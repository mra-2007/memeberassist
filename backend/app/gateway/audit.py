"""Hash-chained audit log — security layer 8.

Every security-relevant event is appended as one row whose hash covers its own
content and the previous row's hash. Changing or deleting any earlier row breaks
every hash after it, which `verify_chain` (and `manage.py verify-audit`) detects.

Only masked details are ever stored: counts, rule names, tool names, model
names and timings — never message text with real identifiers.

What a hash chain does and does not give: it makes tampering *detectable*, not
impossible. Someone with database access could rewrite the whole chain; closing
that needs the head hash stored somewhere they cannot reach, which is noted as
future work in docs/security.md.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog

GENESIS_HASH = "0" * 64

# One writer at a time per process, so two requests cannot both chain onto the
# same previous row. (A multi-process deployment would use a database lock.)
_write_lock = threading.Lock()


def _canonical(
    ts: dt.datetime, user_id: int | None, conversation_id: int | None, event: str, details: dict
) -> str:
    return json.dumps(
        {
            "ts": ts.astimezone(dt.UTC).isoformat(timespec="microseconds"),
            "user_id": user_id,
            "conversation_id": conversation_id,
            "event": event,
            "details": details,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _hash(prev_hash: str, canonical: str) -> str:
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


def append_event(
    db: Session,
    *,
    event: str,
    user_id: int | None,
    conversation_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append one event to the chain and commit it.

    Args:
        db: Database session.
        event: Short event name, e.g. ``message``, ``input_blocked``, ``tool_call``.
        user_id: The acting user, from the verified session.
        conversation_id: The conversation, when there is one.
        details: Masked, JSON-serialisable details. Must not contain raw identifiers.

    Returns:
        The stored row.
    """
    payload = json.loads(json.dumps(details or {}, default=str))
    with _write_lock:
        previous = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
        prev_hash = previous.hash if previous else GENESIS_HASH
        ts = dt.datetime.now(dt.UTC)
        row = AuditLog(
            ts=ts,
            user_id=user_id,
            conversation_id=conversation_id,
            event=event,
            details_masked=payload,
            prev_hash=prev_hash,
            hash=_hash(prev_hash, _canonical(ts, user_id, conversation_id, event, payload)),
        )
        db.add(row)
        db.commit()
    return row


@dataclass(frozen=True)
class ChainReport:
    """Result of verifying the audit chain.

    Attributes:
        ok: True when every row's hash and link are intact.
        rows: Number of rows checked.
        first_bad_id: Id of the first row that fails, or None.
        reason: What failed, in one line.
    """

    ok: bool
    rows: int
    first_bad_id: int | None = None
    reason: str = ""


def _as_utc(value: dt.datetime) -> dt.datetime:
    """SQLite returns naive datetimes; they were stored as UTC."""
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


def verify_chain(db: Session) -> ChainReport:
    """Recompute every hash in order and report the first break, if any."""
    prev_hash = GENESIS_HASH
    count = 0
    for row in db.scalars(select(AuditLog).order_by(AuditLog.id)):
        count += 1
        if row.prev_hash != prev_hash:
            return ChainReport(False, count, row.id, "previous-hash link is broken")
        expected = _hash(
            prev_hash,
            _canonical(
                _as_utc(row.ts), row.user_id, row.conversation_id, row.event, row.details_masked
            ),
        )
        if row.hash != expected:
            return ChainReport(False, count, row.id, "row content does not match its hash")
        prev_hash = row.hash
    return ChainReport(True, count)
