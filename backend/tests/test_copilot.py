"""Agent copilot: case brief, cited draft reply and sending the reply.

Plumbing tests on an in-memory SQLite database, so they run without the seeded
database. The language model is stubbed (CLAUDE.md rule 7): these tests check
masking, citation checking, the one-call-per-handoff limit and authorization,
not the wording of a real draft.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.deps import current_user
from app.db.models import (
    AppealLetter,
    Base,
    Claim,
    Conversation,
    Handoff,
    Member,
    Message,
    PaRequest,
    Plan,
    Provider,
    User,
)
from app.db.session import get_db
from app.gateway import audit, llm_router
from app.gateway.vault import vault_store
from app.main import create_app
from app.services import copilot

TODAY = dt.date(2026, 12, 1)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    _seed(session)
    copilot.clear_drafts()
    vault_store.clear()
    try:
        yield session
    finally:
        session.close()
        copilot.clear_drafts()
        vault_store.clear()
        engine.dispose()


def _seed(db: Session) -> None:
    db.add(
        Plan(
            plan_id="P1", hios_id="H1", issuer="Synthetic Health", name="Silver Saver 3000",
            metal_level="Silver", plan_type="PPO", year=2026, state="TX",
            deductible_ind=Decimal("3000"), oop_max_ind=Decimal("8000"), source="test",
            source_url="https://example.test", retrieved_on=TODAY,
        )
    )  # fmt: skip
    db.add(
        Provider(
            npi="1234567890", name="Dr Test Clinic", specialty="Radiology",
            specialty_group="Radiology", address="1 Main", city="Austin", state="TX",
            zip_code="78701", in_network=False, network_rule="test", source="test",
            source_url="https://example.test", retrieved_on=TODAY,
        )
    )  # fmt: skip
    db.add(
        Member(
            member_id="M10234", first_name="Dana", last_name="Quill", dob=dt.date(1980, 3, 14),
            gender="F", phone="214-555-0147", email="dana@example.test", address="9 Elm St",
            city="Austin", state="TX", zip_code="78701", plan_id="P1",
        )
    )  # fmt: skip
    db.flush()
    db.add_all(
        [
            User(id=1, username="dana", password_hash="x", role="member", member_id="M10234",
                 display_name="Dana Quill"),
            User(id=2, username="agent", password_hash="x", role="agent", display_name="Agent A"),
            User(id=3, username="other", password_hash="x", role="member", member_id="M10234",
                 display_name="Someone Else"),
        ]
    )  # fmt: skip
    db.add_all(
        [
            Claim(
                claim_id="CLM-4521", member_id="M10234", provider_npi="1234567890",
                service_date=dt.date(2026, 10, 4), icd10_codes=["M25.561"], hcpcs_code="73721",
                place_of_service="facility", billed=Decimal("1200"), allowed=Decimal("0"),
                plan_paid=Decimal("0"), member_resp=Decimal("1200"), status="DENIED",
                denial_code="PA_MISSING", denial_reason="Prior authorization was not on file.",
                status_rule="test",
            ),
            Claim(
                claim_id="CLM-1000", member_id="M10234", provider_npi="1234567890",
                service_date=dt.date(2026, 2, 1), icd10_codes=[], hcpcs_code="99213",
                place_of_service="office", billed=Decimal("150"), allowed=Decimal("100"),
                plan_paid=Decimal("80"), member_resp=Decimal("20"), status="PAID",
                status_rule="test",
            ),
        ]
    )  # fmt: skip
    db.add(
        PaRequest(
            pa_id="PA-2001", member_id="M10234", provider_npi="1234567890", hcpcs_code="73721",
            icd10_codes=[], status="NEEDS_INFO",
            submitted_at=dt.datetime(2026, 11, 2, tzinfo=dt.UTC),
            missing_items=["imaging report"],
        )
    )  # fmt: skip
    db.add(Conversation(id=10, user_id=1))
    db.flush()
    db.add_all(
        [
            Message(conversation_id=10, role="user",
                    text_masked="Why was my MRI claim <CLAIM_1> denied?", frustration=0.4),
            Message(conversation_id=10, role="assistant", path="answered",
                    text_masked="It was denied for missing prior authorization."),
            Message(conversation_id=10, role="user",
                    text_masked="This is ridiculous, I want a person.", frustration=0.8),
        ]
    )  # fmt: skip
    handoff = Handoff(
        id=5, conversation_id=10, trigger="member_button", status="open",
        summary_masked="Wants: the member wants claim <CLAIM_1> paid\nFound: denied\nNext: help",
    )  # fmt: skip
    db.add(handoff)
    db.commit()
    for path, tools, failed in (
        ("answered", ["get_claim"], []),
        ("not_found", ["search_plan_documents"], []),
        ("not_found", ["search_plan_documents"], []),
    ):
        audit.append_event(
            db, event="message", user_id=1, conversation_id=10,
            details={"path": path, "tools": tools, "tool_failures": failed},
        )  # fmt: skip


def _conversation_vault() -> None:
    vault = vault_store.get(10)
    vault.placeholder_for("CLAIM", "CLM-4521")


def _search(_: str, *, plan_id: str | None) -> Any:
    chunk = SimpleNamespace(
        doc_id="sbc_P1", page=4, section="Prior authorization", title="Summary of Benefits",
        source_url="https://www.cms.gov/sbc.pdf", plan_id=plan_id,
        text="Imaging such as MRI needs prior authorization. You may appeal within 180 days.",
    )  # fmt: skip
    return SimpleNamespace(results=[SimpleNamespace(chunk=chunk)])


class StubModel:
    """Records every prompt and answers with a fixed reply."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[list[llm_router.Message]] = []

    def __call__(self, messages: list[llm_router.Message], **_: Any) -> llm_router.Completion:
        self.calls.append(messages)
        return llm_router.Completion(self.reply, "stub", "stub-model", 1)


def _handoff(db: Session) -> Handoff:
    handoff = db.get(Handoff, 5)
    assert handoff is not None
    return handoff


# -- case brief -----------------------------------------------------------------
def test_brief_needs_no_language_model(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("the brief must not call a model")

    monkeypatch.setattr(llm_router, "complete", refuse)
    _conversation_vault()
    brief = copilot.build_brief(db, _handoff(db)).as_dict()

    assert brief["member"]["plan"] == "Silver Saver 3000"
    assert brief["issue"] == "The member wants claim CLM-4521 paid"
    assert brief["tried"] == [
        "Looked up a claim, then answered",
        "Searched plan documents, then could not find an answer (2 times)",
    ]
    assert [c["claim_id"] for c in brief["claims"]] == ["CLM-4521"]  # the paid one is left out
    assert brief["claims"][0]["mentioned"] is True
    assert brief["prior_auths"][0]["missing_items"] == ["imaging report"]


def _appeal_step(db: Session, *, failed: bool = False) -> str:
    audit.append_event(
        db,
        event="message",
        user_id=1,
        conversation_id=10,
        details={
            "path": "answered",
            "tools": ["draft_appeal_letter"],
            "tool_failures": ["draft_appeal_letter"] if failed else [],
        },
    )
    return copilot.tried_steps(db, 10)[0][-1]


def _save_letter(db: Session, owner: int = 1, conversation: int = 10) -> None:
    db.add(
        AppealLetter(
            user_id=owner,
            conversation_id=conversation,
            claim_id="CLM-4521",
            body_masked="I appeal the denial of <CLAIM_1>.",
        )
    )
    db.commit()


def test_appeal_status_requires_a_saved_letter_for_this_turn(db: Session) -> None:
    _save_letter(db)
    assert _appeal_step(db) == "Drafted an appeal letter, then answered"
    assert "Drafted" not in _appeal_step(db)
    failed = _appeal_step(db, failed=True)
    assert "Drafted" not in failed
    assert "draft_appeal_letter failed" in failed
    assert copilot.tried_steps(db, 10)[2] == ["draft_appeal_letter"]


def test_appeal_status_rejects_unrelated_letters_and_failed_tools(db: Session) -> None:
    _save_letter(db, owner=3)
    _save_letter(db, conversation=11)
    assert "Drafted" not in _appeal_step(db)
    _save_letter(db)
    assert "Drafted" not in _appeal_step(db, failed=True)


# -- draft reply ----------------------------------------------------------------
GOOD_DRAFT = (
    "Hi <PERSON_1>, I can see your claim <CLAIM_1> was denied because prior authorization "
    "was not on file [S2]. Your provider's request is waiting on an imaging report [S3]. "
    "MRI needs prior authorization, and you may appeal within 180 days [S4]."
)


def test_draft_is_cited_masked_and_unmasked_for_the_agent(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _conversation_vault()
    model = StubModel(GOOD_DRAFT)
    monkeypatch.setattr(llm_router, "complete", model)

    draft = copilot.write_draft(db, _handoff(db), search=_search)
    assert draft.source == "model", draft.note
    assert set(draft.cited) == {"S2", "S3", "S4"}

    prompt = "\n".join(m.content for m in model.calls[0])
    for raw in ("Dana", "Quill", "CLM-4521", "PA-2001", "M10234", "214-555-0147"):
        assert raw not in prompt

    view = copilot.draft_view(draft, vault_store.peek(10))
    assert view["text"].startswith("Hi Dana,")
    assert "CLM-4521" in view["text"]
    assert [s["kind"] for s in view["sources"]] == ["record", "record", "record", "document"]


def test_only_one_model_call_per_handoff(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _conversation_vault()
    model = StubModel(GOOD_DRAFT)
    monkeypatch.setattr(llm_router, "complete", model)
    first = copilot.write_draft(db, _handoff(db), search=_search)
    second = copilot.write_draft(db, _handoff(db), search=_search)
    assert first is second and len(model.calls) == 1


def test_uncited_or_invented_draft_falls_back_to_the_template(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _conversation_vault()
    monkeypatch.setattr(
        llm_router, "complete", StubModel("Hi <PERSON_9>, your claim is approved now.")
    )
    draft = copilot.write_draft(db, _handoff(db), search=_search)
    assert draft.source == "template"
    assert "unknown_placeholder" in draft.note or "missing_citation" in draft.note
    assert "[S" in draft.text_masked  # the template cites the denied claim record


def test_no_model_reachable_gives_the_template(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_: Any, **__: Any) -> None:
        raise llm_router.LlmError("all", "quota", retryable=False)

    monkeypatch.setattr(llm_router, "complete", down)
    draft = copilot.write_draft(db, _handoff(db), search=_search)
    assert draft.source == "template"
    assert "No language model" in draft.note


def test_search_failure_still_drafts_from_records(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError("no index")

    monkeypatch.setattr(llm_router, "complete", StubModel("Hi <PERSON_2>, see [S2]."))
    draft = copilot.write_draft(db, _handoff(db), search=broken)
    assert all(f.kind == "record" for f in draft.sources)


# -- sending the reply ----------------------------------------------------------
def test_sent_reply_is_stored_masked_and_shown_to_the_member(db: Session) -> None:
    _conversation_vault()
    copilot.send_reply(db, _handoff(db), "Hi Dana Quill, I reopened CLM-4521 for review [S2].")
    row = db.scalars(select(Message).where(Message.role == "system")).one()
    assert "Dana" not in row.text_masked and "CLM-4521" not in row.text_masked
    assert row.path == "handoff"
    replies = copilot.agent_replies(db, 10)
    assert replies[0]["text"] == "Hi Dana Quill, I reopened CLM-4521 for review."


def test_resolved_handoff_refuses_replies(db: Session) -> None:
    handoff = _handoff(db)
    handoff.status = "resolved"
    with pytest.raises(copilot.CopilotError):
        copilot.send_reply(db, handoff, "Hello")


# -- API and authorization ------------------------------------------------------
@pytest.fixture
def api(db: Session) -> Iterator[tuple[TestClient, dict[str, int]]]:
    app = create_app()
    who = {"id": 2}

    def session() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = session
    app.dependency_overrides[current_user] = lambda: db.get(User, who["id"])
    with TestClient(app) as client:
        yield client, who


def test_agent_endpoints_round_trip(
    api: tuple[TestClient, dict[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.rag.answer as answer

    client, who = api
    _conversation_vault()
    monkeypatch.setattr(answer, "search", _search)
    monkeypatch.setattr(llm_router, "complete", StubModel(GOOD_DRAFT))

    view = client.get("/api/agent/handoffs/5/copilot").json()
    assert view["draft"] is None and view["brief"]["claims"]

    draft = client.post("/api/agent/handoffs/5/copilot/draft").json()["draft"]
    assert draft["source"] == "model" and draft["text"].startswith("Hi Dana")

    sent = client.post("/api/agent/handoffs/5/reply", json={"text": "Hi Dana, on it."}).json()
    assert sent["handoff"]["transcript"][-1]["role"] == "agent"

    who["id"] = 1
    replies = client.get("/api/handoff/10/replies").json()["replies"]
    assert replies[0]["text"] == "Hi Dana, on it."


def test_members_cannot_use_the_copilot_or_read_others_replies(
    api: tuple[TestClient, dict[str, int]],
) -> None:
    client, who = api
    who["id"] = 1
    assert client.get("/api/agent/handoffs/5/copilot").status_code == 403
    assert client.post("/api/agent/handoffs/5/reply", json={"text": "x"}).status_code == 403
    who["id"] = 3
    assert client.get("/api/handoff/10/replies").status_code == 404
