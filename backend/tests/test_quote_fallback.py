"""Quoting fallback: when every language model is down, quote the plan verbatim.

Plumbing tests only. The real ``llm_router.complete`` runs, with stub provider
adapters that fail (or answer) on demand, so "every provider unavailable" is
decided by the router exactly as in production. Retrieval is stubbed with a
fixed passage, and the database is a throwaway in-memory SQLite one, so these
run without the seeded PostgreSQL database, the search index or any network.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

PLAN_ID = "TEST-PLAN"
PLAN_TEXT = (
    "Diagnostic test (x-ray, blood work): 40% coinsurance after deductible. "
    "Imaging (CT/PET scans, MRIs): 40% coinsurance after deductible. "
    "Preauthorization is required."
)
GUIDANCE_TEXT = "An Explanation of Benefits (EOB) is not a bill."


# -- stubs --------------------------------------------------------------------------
class StubAdapter:
    """A provider that fails, or answers, the way the test asks."""

    def __init__(self, name: str, behaviour: dict[str, str]) -> None:
        self.name = name
        self.model = f"{name}-stub"
        self.behaviour = behaviour
        self.calls = 0

    def complete(
        self,
        messages: list[Any],
        *,
        temperature: float,
        max_tokens: int,
        timeout_seconds: float | None = None,
    ) -> Any:
        from app.gateway import llm_router

        self.calls += 1
        step = "plan" if "planning step" in messages[0].content else "answer"
        mode = self.behaviour.get(f"{self.name}:{step}", self.behaviour.get(self.name, "down"))
        if mode == "down":
            raise llm_router.LlmError(self.name, "503 unavailable", retryable=True)
        if mode == "fatal":
            raise llm_router.LlmError(self.name, "400 bad request", retryable=False)
        if step == "plan":
            text = json.dumps(
                {
                    "standalone_question": "Is a knee MRI covered?",
                    "intent": "coverage",
                    "tools": [{"name": "search_plan_documents", "args": {"question": "knee MRI"}}],
                }
            )
        else:
            text = "Imaging is covered at 40% coinsurance after the deductible [S1]."
        return llm_router.Completion(text=text, provider=self.name, model=self.model, latency_ms=1)

    def list_models(self) -> tuple[str, ...]:
        return (self.model,)


def _chunk(text: str, *, plan_id: str, doc_id: str, title: str) -> Any:
    from app.rag.chunk import Chunk

    return Chunk(
        chunk_id=f"{doc_id}-1", doc_id=doc_id, plan_id=plan_id, doc_type="sbc", title=title,
        section="Common medical events", page=3, source_file=f"kb/files/{doc_id}.pdf",
        source_url="https://www.healthcare.gov/sbc-glossary/", text=text, kind="table",
        word_count=len(text.split()),
    )  # fmt: skip


class StubSearch:
    """Stands in for ``rag.answer.search``; records how often it ran."""

    def __init__(self) -> None:
        self.calls = 0
        self.plan_passage = True
        self.answerable = True
        self.text = PLAN_TEXT

    def __call__(self, question: str, *, plan_id: str | None, original_question: str = "") -> Any:
        from app.rag import answer as rag_answer
        from app.rag.retrieve import Retrieved

        self.calls += 1
        chunks = [_chunk(GUIDANCE_TEXT, plan_id="ALL", doc_id="glossary", title="Glossary")]
        if self.plan_passage:
            chunks.insert(
                0, _chunk(self.text, plan_id=PLAN_ID, doc_id="sbc_test", title="Test plan SBC")
            )
        # Guidance ranked first, so the fallback must pick the member's own plan.
        chunks.reverse()
        found = [
            Retrieved(chunk=c, vector_score=None, vector_rank=None, bm25_score=1.0,
                      bm25_rank=i + 1, rrf_score=0.0, rerank_score=0.9)
            for i, c in enumerate(chunks)
        ]  # fmt: skip
        # An unconfident search still returns facet-selected plan rows as passages.
        selected = {} if self.answerable else {"imaging": found[-1].chunk.chunk_id}
        return rag_answer.SearchOutcome(
            found, self.answerable, 0.9, question, [], evidence_chunks=selected
        )


# -- fixtures ---------------------------------------------------------------------
@pytest.fixture
def db() -> Iterator[Session]:
    from app.db.models import Base

    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch) -> StubSearch:
    from app.config import get_settings
    from app.rag import answer as rag_answer

    stub = StubSearch()
    monkeypatch.setattr(rag_answer, "search", stub)
    monkeypatch.setattr(get_settings(), "local_guard_models", False)
    return stub


def _providers(monkeypatch: pytest.MonkeyPatch, **behaviour: str) -> dict[str, StubAdapter]:
    from app.gateway import llm_router

    rules = {key.replace("__", ":"): value for key, value in behaviour.items()}
    adapters = {name: StubAdapter(name, rules) for name in ("gemini", "groq")}
    monkeypatch.setattr(llm_router, "provider_chain", lambda kind="main": list(adapters))
    monkeypatch.setattr(llm_router, "_adapter_for", lambda name: adapters.get(name))
    return adapters


def _ask(db: Session, text: str = "Is a knee MRI covered?") -> dict[str, Any]:
    from app.db.models import Conversation, Member, Plan, User
    from app.gateway import secure_gateway

    db.add(
        Plan(
            plan_id=PLAN_ID, hios_id=PLAN_ID, issuer="Test issuer", name="Test plan",
            metal_level="Gold", plan_type="PPO", year=2026, state="TX",
            deductible_ind=Decimal("4000"), oop_max_ind=Decimal("9000"),
            source="test", source_url="https://example.org", retrieved_on=dt.date(2026, 1, 1),
        )
    )  # fmt: skip
    db.add(
        Member(
            member_id="M99999", first_name="Dana", last_name="Rivera", dob=dt.date(1980, 1, 1),
            gender="F", phone="555-010-0000", email="dana.rivera@example.org",
            address="1 Test St", city="Houston", state="TX", zip_code="77002", plan_id=PLAN_ID,
        )
    )  # fmt: skip
    user = User(username="M99999", password_hash="x", role="member", member_id="M99999",
                display_name="Dana Rivera")  # fmt: skip
    db.add(user)
    db.flush()
    conversation = Conversation(user_id=user.id)
    db.add(conversation)
    db.commit()
    try:
        events = list(
            secure_gateway.handle_message(db=db, user=user, conversation=conversation, text=text)
        )
    finally:
        secure_gateway.reset_states()
    done = events[-1]
    assert done["type"] == "done"
    return done


def _is_quote(done: dict[str, Any]) -> bool:
    from app.gateway.secure_gateway import QUOTE_FALLBACK_LINE

    return done["reply"].startswith(QUOTE_FALLBACK_LINE)


# -- tests ---------------------------------------------------------------------------
def test_all_providers_down_quotes_the_members_plan_verbatim(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapters = _providers(monkeypatch)  # every provider down for every call
    done = _ask(db)

    assert _is_quote(done), done["reply"]
    assert f'"{PLAN_TEXT}" [S2]' in done["reply"]  # exact text, own plan, not the guidance
    assert GUIDANCE_TEXT not in done["reply"]
    assert "(Test plan SBC, Common medical events, page 3)" in done["reply"]
    assert done["path"] == "llm_unavailable"  # counted apart from answers by the evaluation
    assert done["offer_human"] is True
    assert [s["label"] for s in done["sources"]] == ["S2"]
    assert done["trace"]["fallback"]["kind"] == "quote"
    assert done["trace"]["fallback"]["guard_allowed"] is True
    assert search.calls == 1
    assert all(adapter.calls >= 1 for adapter in adapters.values())  # the router tried both


def test_answer_step_down_reuses_the_search_that_already_ran(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _providers(monkeypatch, gemini__plan="ok", gemini__answer="down", groq="down")
    done = _ask(db)

    assert _is_quote(done), done["reply"]
    assert PLAN_TEXT in done["reply"]
    assert search.calls == 1  # planned search reused, not run twice
    assert done["path"] == "llm_unavailable"


def test_a_working_provider_means_a_normal_llm_answer(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _providers(monkeypatch, gemini="down", groq="ok")  # first fails, second answers
    done = _ask(db)

    assert not _is_quote(done)
    assert done["path"] == "answered"
    assert done["reply"] == "Imaging is covered at 40% coinsurance after the deductible [S1]."
    assert "fallback" not in done["trace"]


def test_one_provider_refusing_is_not_every_provider_down(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.gateway.secure_gateway import LLM_UNAVAILABLE_REPLY

    # A non-retryable error stops the router before it tries the rest of the chain.
    _providers(monkeypatch, gemini="fatal", groq="ok")
    done = _ask(db)

    assert done["reply"] == LLM_UNAVAILABLE_REPLY
    assert search.calls == 0
    assert "fallback" not in done["trace"]


def test_no_passage_from_the_members_own_plan_means_no_quote(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.gateway.secure_gateway import LLM_UNAVAILABLE_REPLY

    search.plan_passage = False  # only shared guidance found
    _providers(monkeypatch)
    done = _ask(db)

    assert done["reply"] == LLM_UNAVAILABLE_REPLY
    assert done["sources"] == []


def test_an_unconfident_search_means_no_quote(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.gateway.secure_gateway import LLM_UNAVAILABLE_REPLY

    search.answerable = False  # below the relevance cutoff: the top passage may be off-topic
    _providers(monkeypatch)
    done = _ask(db)

    assert done["reply"] == LLM_UNAVAILABLE_REPLY
    assert done["sources"] == []


def test_the_quote_still_passes_the_output_guard(
    db: Session, search: StubSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.gateway.secure_gateway import LLM_UNAVAILABLE_REPLY

    search.text = "Covered drugs: take 500 mg twice daily with food, as listed in the formulary."
    _providers(monkeypatch)
    done = _ask(db)

    assert done["reply"] == LLM_UNAVAILABLE_REPLY
    assert done["sources"] == []
    assert done["trace"]["fallback"]["guard_allowed"] is False
