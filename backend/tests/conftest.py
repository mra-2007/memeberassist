"""Shared pytest fixtures."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import sessionmaker

from app.main import create_app


@pytest.fixture(autouse=True)
def _independent_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """No provider outage or background search carries over between tests."""
    from app.config import get_settings
    from app.gateway import llm_router

    llm_router._cooling_until.clear()
    monkeypatch.setattr(get_settings(), "search_prefetch", False)


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client bound to the ASGI app, with no network involved."""
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


@pytest.fixture
def isolated_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Roll back everything this test writes, even through the real HTTP app.

    A few tests (prior authorization, appeals, chat, statement uploads) exercise
    real endpoints against the seeded development database rather than a stub,
    because that is the only way to check authorization and masking end to end.
    Without this, every run of the fast suite left extra rows behind in the same
    database the live evaluation and demo read from — a PA request, an appeal
    letter, a conversation. That is a real defect the 2026-12-12 evaluation hit:
    "my pending prior authorization" became ambiguous once the suite had added a
    second one for the same member (see `docs/evaluation.md`, T52/T67).

    `get_db` and `session_scope` both call `get_session_factory()` fresh on every
    use, so replacing that one function for the duration of a test redirects every
    session the test or the app creates onto a single connection whose outer
    transaction is rolled back at teardown. `join_transaction_mode="create_savepoint"`
    (SQLAlchemy 2.0) means `session.commit()` inside application code — the PA and
    appeal services call it directly — only ends a SAVEPOINT; a new one opens
    automatically, and the outer transaction is still there to roll back.
    """
    from app.db import session as db_session
    from app.gateway.secure_gateway import reset_states

    # Rolled-back conversation IDs can be reused on SQLite.
    reset_states()
    engine = db_session.get_engine()
    connection = engine.connect()
    outer_transaction = connection.begin()
    factory = sessionmaker(
        bind=connection,
        expire_on_commit=False,
        future=True,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(db_session, "get_session_factory", lambda: factory)

    # Streaming chat holds a directly imported reference to the factory.
    from app.api import chat as chat_api

    def streaming_factory():
        # Authentication may retain a read-only SAVEPOINT until streaming ends.
        # Release it before opening the streaming session.
        nested = connection.get_nested_transaction()
        if nested is not None and nested.is_active:
            nested.commit()
        return factory

    monkeypatch.setattr(chat_api, "get_session_factory", streaming_factory)
    try:
        yield
    finally:
        outer_transaction.rollback()
        connection.close()
        reset_states()
