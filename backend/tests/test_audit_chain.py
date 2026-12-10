"""Security layer 8: the hash-chained audit log detects tampering."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Base
from app.gateway import audit


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[AuditLog.__table__])
    with Session(engine) as session:
        for i in range(5):
            audit.append_event(
                session, event="message", user_id=1, conversation_id=1, details={"turn": i}
            )
        yield session


def test_an_untouched_chain_verifies(db: Session) -> None:
    report = audit.verify_chain(db)
    assert report.ok and report.rows == 5


def test_editing_a_row_is_detected(db: Session) -> None:
    row = db.get(AuditLog, 3)
    assert row is not None
    row.details_masked = {"turn": 99}
    db.commit()
    report = audit.verify_chain(db)
    assert not report.ok and report.first_bad_id == 3


def test_deleting_a_row_is_detected(db: Session) -> None:
    db.delete(db.get(AuditLog, 2))
    db.commit()
    report = audit.verify_chain(db)
    assert not report.ok and report.first_bad_id == 3
