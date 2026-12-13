"""Phase 10: appeal letters.

Done-when (specification 3.3 #2): correct letters for 3 denial types, and no
unmasked data sent. The language model is stubbed here, which rule 2.1.7 allows
for plumbing: the stub records exactly what a model would have received, and
writes a body from the placeholders it was given. The real models are checked
by the live evaluation.

Runs against the seeded development database and the built search index, and
skips cleanly when either is missing. Every write happens inside
`isolated_db`'s transaction, so no appeal_letters or audit rows survive the run.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import AppealLetter, Claim, Member, User
from app.db.session import session_scope

HERO = "M10234"
OTHER = "M10555"
RAW = re.compile(r"M1\d{4}|CLM-\d{3,6}|555-01\d\d")


def _seeded() -> bool:
    try:
        with session_scope() as db:
            return bool(db.scalar(select(func.count()).select_from(Member)))
    except Exception:
        return False


pytestmark = [
    pytest.mark.skipif(not _seeded(), reason="database not seeded"),
    pytest.mark.usefixtures("isolated_db"),
]


class LetterModel:
    """Stands in for the router: records prompts, writes a body from placeholders."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        llm_router._assert_masked(messages)
        text = "\n".join(m.content for m in messages)
        self.prompts.append(text)
        if "appeal letters" in messages[0].content:
            placeholders = dict.fromkeys(re.findall(r"<[A-Z_]+_\d+>", messages[-1].content))
            _person, _member_id, claim, provider = [*placeholders, "", "", "", ""][:4]
            label = (re.findall(r"\[(S\d+)\]", messages[-1].content) or ["S1"])[0]
            body = (
                f"The denial of claim {claim} rests on the reason stated in the denial notice "
                "and does not, on its face, find that the service is excluded from my plan's "
                f"coverage or question the judgment of {provider}. A denial of this kind can "
                "be resolved by reviewing the service on its merits.\n\n"
                "My plan documents describe the review process that applies to a decision like "
                f"this one [{label}]. That process exists so the plan can take a full and fair "
                "second look at its decision, and a fresh review is the natural way to give the "
                "service the consideration it is due under my benefits."
            )
        elif "planning step" in messages[0].content:
            body = json.dumps(
                {
                    "standalone_question": messages[-1].content,
                    "intent": "claim",
                    "tools": [{"name": "draft_appeal_letter", "args": {"which": "latest_denied"}}],
                }
            )
        else:
            body = "I've drafted your appeal letter. You can download it below."
        return llm_router.Completion(text=body, provider="stub", model="stub", latency_ms=1)


@pytest.fixture(scope="module")
def stubs() -> Iterator[LetterModel]:
    from app.gateway import llm_router
    from app.rag import answer as rag_answer
    from app.rag.retrieve import Retrieved, bm25_search

    def keyword_search(question: str, *, plan_id: str | None, original_question: str = "") -> Any:
        expanded, benefits = rag_answer.expand_query(question)
        try:
            hits = bm25_search(expanded, plan_id=plan_id, limit=5)
        except Exception:
            pytest.skip("search index not built")
        found = [
            Retrieved(chunk=c, vector_score=None, vector_rank=None, bm25_score=s,
                      bm25_rank=i + 1, rrf_score=0.0, rerank_score=0.5)
            for i, (c, s) in enumerate(hits)
        ]  # fmt: skip
        return rag_answer.SearchOutcome(found, bool(found), 0.5, expanded, benefits)

    model = LetterModel()
    mp = pytest.MonkeyPatch()
    mp.setattr(llm_router, "complete", model)
    mp.setattr(rag_answer, "search", keyword_search)
    settings = get_settings()
    mp.setattr(settings, "local_guard_models", False)
    mp.setattr(settings, "warm_models", False)
    yield model
    mp.undo()


def _context(db: Any, member_id: str) -> Any:
    from app.gateway.secure_gateway import build_deny_list
    from app.gateway.tool_registry import ToolContext
    from app.gateway.vault import Vault

    member = db.get(Member, member_id)
    user = db.scalar(select(User).where(User.role == "member").order_by(User.id).limit(1))
    return ToolContext(
        db=db, user=user, member=member, vault=Vault(), deny_list=build_deny_list(user, member)
    )


def _denied(db: Any, code: str) -> Claim | None:
    return db.scalar(
        select(Claim).where(Claim.denial_code == code).order_by(Claim.claim_id).limit(1)
    )


@pytest.mark.parametrize("code", ["PA_MISSING", "OUT_OF_NETWORK", "NOT_COVERED"])
def test_a_letter_is_drafted_for_each_appealable_denial(stubs: LetterModel, code: str) -> None:
    from app.services import appeals
    from app.tools.appeals import DraftAppealArgs, draft_appeal_letter

    with session_scope() as db:
        claim = _denied(db, code)
        if claim is None:
            pytest.skip(f"no {code} claim in the seed")
        ctx = _context(db, claim.member_id)
        before = len(stubs.prompts)
        result = draft_appeal_letter(ctx, DraftAppealArgs(claim_ref=claim.claim_id))
        assert result.ok, result.error
        assert result.sources, "the letter must cite plan text"

        letter = db.get(AppealLetter, result.data["appeal_letter"]["letter_id"])
        assert letter is not None and letter.denial_code == code
        # Stored masked: no real identifier in the saved body.
        assert claim.claim_id not in letter.body_masked
        assert "<CLAIM_1>" in letter.body_masked

        # No real identifier reached the model.
        sent = "\n".join(stubs.prompts[before:])
        assert sent, "the letter must be drafted by a model"
        assert not RAW.search(sent), RAW.search(sent)
        member = db.get(Member, claim.member_id)
        assert member is not None and member.last_name not in sent

        # Filled in on the server: the real values appear only in the rendered letter.
        filled = appeals.fill(db, letter)
        text = "\n".join(filled.paragraphs)
        assert claim.claim_id in text and "I therefore ask the plan" in text
        assert f"Member ID: {member.member_id}" in filled.reference_lines
        assert member.last_name in filled.sender_lines[0]
        assert not re.search(r"<[A-Z_]+_\d+>", text), "a placeholder was left unfilled"
        assert filled.references


def test_pdf_and_docx_render_with_the_real_details(stubs: LetterModel) -> None:
    from app.services import appeals
    from app.tools.appeals import DraftAppealArgs, draft_appeal_letter

    with session_scope() as db:
        claim = _denied(db, "PA_MISSING")
        if claim is None:
            pytest.skip("no PA_MISSING claim")
        result = draft_appeal_letter(
            _context(db, claim.member_id), DraftAppealArgs(claim_ref=claim.claim_id)
        )
        letter = db.get(AppealLetter, result.data["appeal_letter"]["letter_id"])
        filled = appeals.fill(db, letter)
        pdf = appeals.render_pdf(filled)
        assert pdf.startswith(b"%PDF")
        docx = appeals.render_docx(filled)
        xml = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode()
        assert claim.claim_id in xml and "Synthetic demo data" in xml


def test_only_denied_and_own_claims_can_be_appealed(stubs: LetterModel) -> None:
    from app.tools.appeals import DraftAppealArgs, draft_appeal_letter

    with session_scope() as db:
        ctx = _context(db, HERO)
        paid = db.scalar(
            select(Claim).where(Claim.member_id == HERO, Claim.status != "DENIED").limit(1)
        )
        if paid is not None:
            result = draft_appeal_letter(ctx, DraftAppealArgs(claim_ref=paid.claim_id))
            assert not result.ok and "not denied" in result.error

        others = db.scalar(
            select(Claim).where(Claim.member_id == OTHER, Claim.status == "DENIED").limit(1)
        )
        if others is not None:
            result = draft_appeal_letter(ctx, DraftAppealArgs(claim_ref=others.claim_id))
            assert not result.ok and "couldn't find" in result.error

        duplicate = _denied(db, "DUPLICATE")
        if duplicate is not None:
            result = draft_appeal_letter(
                _context(db, duplicate.member_id), DraftAppealArgs(claim_ref=duplicate.claim_id)
            )
            assert not result.ok and "duplicate" in result.error


def test_chat_offers_downloads_and_only_the_owner_can_fetch_them(stubs: LetterModel) -> None:
    from fastapi.testclient import TestClient

    from app.gateway.rate_limit import limiter
    from app.main import create_app

    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    limiter.reset()

    owner = TestClient(create_app())
    assert (
        owner.post(
            "/api/auth/login", json={"username": HERO, "password": settings.demo_password}
        ).status_code
        == 200
    )
    r = owner.post(
        "/api/chat",
        json={"message": "Please draft an appeal letter for my denied claim"},
        headers={"X-CSRF-Token": owner.cookies.get("ma_csrf", "")},
    )
    assert r.status_code == 200
    done = [json.loads(b.split("data: ", 1)[1]) for b in r.text.split("\n\n") if "data: " in b][-1]
    downloads = done.get("downloads") or []
    assert {d["label"] for d in downloads} == {"Appeal letter (PDF)", "Appeal letter (DOCX)"}
    pdf_url = next(d["url"] for d in downloads if "PDF" in d["label"])

    got = owner.get(pdf_url)
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert got.headers["cache-control"] == "no-store"

    # The copy-and-paste text: complete, real details, no placeholder or stray tag.
    text = owner.get(pdf_url.replace("/pdf", "/txt"))
    assert text.status_code == 200 and text.headers["content-type"].startswith("text/plain")
    assert HERO in text.text and "Dear Appeals Department," in text.text
    assert not re.search(r"<[A-Z][A-Z_]*(?:_\d+)?>", text.text), "placeholder left in letter"
    assert "[tool result]" not in text.text.lower()

    stranger = TestClient(create_app())
    assert (
        stranger.post(
            "/api/auth/login", json={"username": OTHER, "password": settings.demo_password}
        ).status_code
        == 200
    )
    assert stranger.get(pdf_url).status_code == 404
    assert stranger.get(pdf_url.replace("/pdf", "/txt")).status_code == 404
    assert TestClient(create_app()).get(pdf_url).status_code == 401
