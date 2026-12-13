"""Phase 11: provider mode, eligibility, PA pre-fill, submit and status.

Done-when (specification 3.3 #3): a provider completes eligibility -> pre-fill
-> submit -> status end to end, and cannot see unlinked members. The language
model is stubbed for plumbing only (rule 2.1.7): the stub records exactly what a
model would receive, and returns facts it reads from the masked notes.

Runs against the seeded development database; skips when it is empty. Every
write happens inside `isolated_db`'s transaction, so no pa_requests or audit
rows survive the run.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import Member, PaRequest, ProviderMemberLink, User
from app.db.session import session_scope

HERO = "M10234"
RAW = re.compile(r"M1\d{4}|PA-\d{3,6}|555-01\d\d")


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


class ExtractionModel:
    """Reads the masked notes and reports facts, as a model would; records every prompt."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        llm_router._assert_masked(messages)
        notes = messages[-1].content
        self.prompts.append("\n".join(m.content for m in messages))
        weeks = re.search(r"(\d+) weeks? of (?:physical therapy|PT|conservative)", notes)
        date = re.search(r"<DATE_\d+>", notes)
        facts = {
            "diagnoses": [{"code": "M17.11", "description": "Osteoarthritis of right knee"}],
            "last_visit_date": date.group(0) if date else None,
            "conservative_treatment_weeks": float(weeks.group(1)) if weeks else None,
            "conservative_treatments": ["physical therapy"] if weeks else [],
            "red_flags": ["suspected fracture"] if "fracture" in notes.lower() else [],
            "prior_imaging": ["knee X-ray"] if "x-ray" in notes.lower() else [],
            "neuro_findings": None,
            "functional_impairment": None,
            "bmi": None,
            "related_conditions": [],
            "supervised_weight_program": None,
            "indication": "knee pain",
        }
        return llm_router.Completion(
            text=json.dumps(facts), provider="stub", model="stub", latency_ms=1
        )


@pytest.fixture(scope="module")
def model() -> Iterator[ExtractionModel]:
    from app.gateway import llm_router

    stub = ExtractionModel()
    mp = pytest.MonkeyPatch()
    mp.setattr(llm_router, "complete", stub)
    settings = get_settings()
    mp.setattr(settings, "local_guard_models", False)
    mp.setattr(settings, "warm_models", False)
    yield stub
    mp.undo()


def _login(username: str) -> TestClient:
    from app.gateway.rate_limit import limiter
    from app.main import create_app

    password = get_settings().demo_password
    if not password:
        pytest.skip("DEMO_PASSWORD not set")
    limiter.reset()
    client = TestClient(create_app())
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return client


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("ma_csrf", "")}


def _unlinked_member() -> str:
    with session_scope() as db:
        provider = db.scalar(select(User).where(User.role == "provider"))
        assert provider is not None
        linked = set(
            db.scalars(
                select(ProviderMemberLink.member_id).where(
                    ProviderMemberLink.provider_npi == provider.provider_npi
                )
            )
        )
        member = db.scalar(select(Member.member_id).where(Member.member_id.not_in(linked)).limit(1))
        assert member is not None
        return member


def _notes(days_ago: int, extra: str) -> str:
    visit = (dt.date.today() - dt.timedelta(days=days_ago)).strftime("%m/%d/%Y")
    return (
        f"Patient Tomás Correa, member {HERO}, seen on {visit} for right knee pain. "
        f"Assessment: osteoarthritis of the right knee (M17.11). {extra} "
        "Plan: MRI of the right knee."
    )


def test_eligibility_only_for_linked_patients(model: ExtractionModel) -> None:
    provider = _login("provider")
    ok = provider.get(f"/api/provider/patients/{HERO}/eligibility")
    assert ok.status_code == 200 and ok.json()["eligibility"]["plan"]
    assert (
        provider.get(f"/api/provider/patients/{_unlinked_member()}/eligibility").status_code == 404
    )
    patients = {p["member_id"] for p in provider.get("/api/provider/patients").json()["patients"]}
    assert HERO in patients and _unlinked_member() not in patients


def test_members_cannot_use_the_provider_portal(model: ExtractionModel) -> None:
    member = _login(HERO)
    assert member.get("/api/provider/patients").status_code == 403
    assert member.get(f"/api/provider/patients/{HERO}/eligibility").status_code == 403


def test_prefill_lists_missing_documentation_then_submit_needs_info(model: ExtractionModel) -> None:
    provider = _login("provider")
    before = len(model.prompts)
    r = provider.post(
        "/api/provider/pa/prefill",
        json={
            "member_id": HERO,
            "hcpcs_code": "73721",
            "notes": _notes(10, "Two weeks of physical therapy so far."),
        },
        headers=_csrf(provider),
    )
    assert r.status_code == 200, r.text
    form = r.json()
    assert form["procedure"]["pa_required"] is True
    assert form["ready"] is False
    assert any("6 weeks" in item for item in form["missing"])
    assert any(c["status"] == "met" and "Visit on" in c["evidence"] for c in form["checklist"])
    assert form["diagnoses"] == [
        {"code": "M17.11", "verified": True, "title": form["diagnoses"][0]["title"]}
    ]

    sent = "\n".join(model.prompts[before:])
    assert sent and not RAW.search(sent) and "Correa" not in sent

    submitted = provider.post(
        "/api/provider/pa/submit", json={"draft_id": form["draft_id"]}, headers=_csrf(provider)
    )
    assert submitted.status_code == 200, submitted.text
    request = submitted.json()["request"]
    assert request["status"] == "NEEDS_INFO" and request["missing_items"]

    again = provider.post(
        "/api/provider/pa/submit", json={"draft_id": form["draft_id"]}, headers=_csrf(provider)
    )
    assert again.status_code == 404  # a draft is submitted once

    listed = {p["pa_id"] for p in provider.get("/api/provider/pa").json()["requests"]}
    assert request["pa_id"] in listed

    with session_scope() as db:
        row = db.get(PaRequest, request["pa_id"])
        assert row is not None and row.notes_masked and HERO not in row.notes_masked


def test_complete_documentation_is_submitted_as_pending(model: ExtractionModel) -> None:
    provider = _login("provider")
    form = provider.post(
        "/api/provider/pa/prefill",
        json={
            "member_id": HERO,
            "hcpcs_code": "73721",
            "notes": _notes(5, "Completed 8 weeks of physical therapy without relief."),
        },
        headers=_csrf(provider),
    ).json()
    assert form["ready"] is True and form["missing"] == []
    request = provider.post(
        "/api/provider/pa/submit", json={"draft_id": form["draft_id"]}, headers=_csrf(provider)
    ).json()["request"]
    assert request["status"] == "PENDING"  # never APPROVED: people decide


def test_red_flags_waive_conservative_care_for_imaging(model: ExtractionModel) -> None:
    provider = _login("provider")
    form = provider.post(
        "/api/provider/pa/prefill",
        json={
            "member_id": HERO,
            "hcpcs_code": "73721",
            "notes": _notes(3, "Fall yesterday, suspected fracture."),
        },
        headers=_csrf(provider),
    ).json()
    statuses = {c["requirement"]: c["status"] for c in form["checklist"]}
    assert any(s == "waived" for s in statuses.values())
    assert form["ready"] is True


def test_an_old_visit_is_reported_missing(model: ExtractionModel) -> None:
    provider = _login("provider")
    form = provider.post(
        "/api/provider/pa/prefill",
        json={
            "member_id": HERO,
            "hcpcs_code": "73721",
            "notes": _notes(120, "Completed 8 weeks of physical therapy."),
        },
        headers=_csrf(provider),
    ).json()
    assert any("60 days" in item for item in form["missing"])


def test_prefill_refuses_unlinked_patients(model: ExtractionModel) -> None:
    provider = _login("provider")
    r = provider.post(
        "/api/provider/pa/prefill",
        json={"member_id": _unlinked_member(), "hcpcs_code": "73721", "notes": "Knee pain."},
        headers=_csrf(provider),
    )
    assert r.status_code == 404


def test_pa_status_tool_respects_ownership(model: ExtractionModel) -> None:
    from app.gateway.secure_gateway import build_deny_list
    from app.gateway.tool_registry import ToolContext
    from app.gateway.vault import Vault
    from app.tools.pa import PaStatusArgs, get_pa_status

    with session_scope() as db:
        hero_user = db.scalar(select(User).where(User.member_id == HERO))
        assert hero_user is not None
        hero = db.get(Member, HERO)
        ctx = ToolContext(
            db=db, user=hero_user, member=hero, vault=Vault(),
            deny_list=build_deny_list(hero_user, hero),
        )  # fmt: skip
        own = get_pa_status(ctx, PaStatusArgs(pa_ref="PA-889"))
        assert own.ok and own.data["prior_authorization"]["status"] == "PENDING"

        other = db.scalar(select(PaRequest.pa_id).where(PaRequest.member_id != HERO).limit(1))
        assert other is not None
        assert not get_pa_status(ctx, PaStatusArgs(pa_ref=other)).ok


def test_providers_may_name_only_linked_patients_in_chat() -> None:
    from app.gateway.input_guard import check_input

    linked = frozenset({HERO})
    assert check_input(
        f"Is {HERO} eligible?", own_member_id=None, allowed_member_ids=linked
    ).allowed
    blocked = check_input("Is M19999 eligible?", own_member_id=None, allowed_member_ids=linked)
    assert not blocked.allowed and blocked.category == "other_member"
    # Members are unchanged: only their own id.
    assert not check_input(f"show {HERO}", own_member_id="M10555").allowed
