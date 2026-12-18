"""get_plan_benefit: the member's exact cost-sharing row for one service.

The unit tests run against an in-memory SQLite copy of the two tables the tool
reads, so they need no seeded database. The last group drives the real chat
endpoint against the seeded database with the language model stubbed (rule
2.1.7: plumbing only) and checks that the exact plan row reaches the answering
call. It skips when the database is not seeded.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.models import Member, Plan, PlanBenefit
from app.gateway.masking import DenyList
from app.gateway.system_prompt import planner_prompt
from app.gateway.tool_registry import ToolContext, execute, tools_for_role
from app.gateway.vault import Vault
from app.tools.plan_benefits import (
    AmbiguousServiceError,
    PlanBenefitArgs,
    get_plan_benefit,
    match_benefit,
)

IMAGING = "Imaging (CT/PET Scans, MRIs)"
IMAGING_IN = "40.00% Coinsurance after deductible"
IMAGING_OUT = "Not Covered"


def _benefit(plan_id: str, name: str, tier: str, **kw: Any) -> PlanBenefit:
    return PlanBenefit(
        plan_id=plan_id,
        benefit_name=name,
        network_tier=tier,
        copay=kw.get("copay"),
        coinsurance=kw.get("coinsurance"),
        after_deductible=kw.get("after_deductible", False),
        is_covered=kw.get("is_covered", True),
        pa_required=False,
        display_text=kw["text"],
        source="test",
    )


def _plan(plan_id: str, name: str) -> Plan:
    return Plan(
        plan_id=plan_id, hios_id=plan_id, issuer="Test issuer", name=name, metal_level="Silver",
        plan_type="HMO", year=2026, state="TX", county_fips=None,
        deductible_ind=Decimal("3500.00"), oop_max_ind=Decimal("9000.00"), hsa_eligible=False,
        source="cms_marketplace_puf", source_url="https://example.org/puf",
        retrieved_on=dt.date(2026, 10, 28),
    )  # fmt: skip


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Plan.__table__.create(engine)
    PlanBenefit.__table__.create(engine)
    with Session(engine) as session:
        session.add_all([_plan("P-OWN", "Own Silver HMO"), _plan("P-OTHER", "Other Gold PPO")])
        session.add_all(
            [
                _benefit("P-OWN", IMAGING, "in_network", coinsurance=Decimal("0.4000"),
                         after_deductible=True, text=IMAGING_IN),
                _benefit("P-OWN", IMAGING, "out_of_network", is_covered=False, text=IMAGING_OUT),
                _benefit("P-OWN", "Urgent Care Centers or Facilities", "in_network",
                         copay=Decimal("75.00"), text="$75.00 Copay"),
                _benefit("P-OWN", "Specialist Visit", "in_network", copay=Decimal("90.00"),
                         text="$90.00 Copay"),
                _benefit("P-OWN", "Specialist Visit", "out_of_network", is_covered=True,
                         coinsurance=Decimal("1.0000"), after_deductible=False, text="100.00%"),
                _benefit("P-OWN", "Primary Care Visit to Treat an Injury or Illness",
                         "in_network", copay=Decimal("30.00"), text="$30.00 Copay"),
                _benefit("P-OTHER", IMAGING, "in_network", coinsurance=Decimal("0.1000"),
                         after_deductible=False, text="10.00% Coinsurance"),
            ]
        )  # fmt: skip
        session.commit()
        yield session
    engine.dispose()


def _ctx(db: Session, plan_id: str | None = "P-OWN", role: str = "member") -> ToolContext:
    member = SimpleNamespace(member_id="M-OWN", plan_id=plan_id) if plan_id else None
    return ToolContext(
        db=db,
        user=SimpleNamespace(role=role),  # type: ignore[arg-type]
        member=member,  # type: ignore[arg-type]
        vault=Vault(),
        deny_list=DenyList(),
    )


# -- the exact row ------------------------------------------------------------
def test_mri_coverage_returns_the_exact_imaging_rows(db: Session) -> None:
    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="MRI"))
    assert result.ok
    assert result.data["plan"] == "Own Silver HMO"
    assert result.data["plan_benefit"] == IMAGING
    inn, oon = result.data["rules"]
    assert inn == {
        "network": "in_network",
        "covered": True,
        "plan_wording": IMAGING_IN,
        "cost_sharing_type": "coinsurance_after_deductible",
        "copay": None,
        "coinsurance": "40%",
        "after_deductible": True,
    }
    assert oon["network"] == "out_of_network"
    assert oon["covered"] is False
    assert oon["cost_sharing_type"] == "not_covered"
    assert result.data["plan_deductible"] == "$3,500.00"


def test_citation_is_attached_when_the_sbc_row_is_indexed(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.rag.retrieve as retrieve

    chunk = SimpleNamespace(
        doc_type="sbc", title="Own Silver HMO SBC", section="Imaging", page=3,
        source_url="https://example.org/sbc.pdf", doc_id="sbc_P-OWN",
        text=f"For {IMAGING} you pay: {IMAGING_IN}",
    )  # fmt: skip
    monkeypatch.setattr(retrieve, "plan_passages", lambda plan_id: [SimpleNamespace(chunk=chunk)])

    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="MRI"))
    assert result.ok
    assert len(result.sources) == 1
    citation = result.sources[0]
    assert (citation.doc_id, citation.page) == ("sbc_P-OWN", 3)
    assert result.data["passages"] == [
        {
            "label": citation.label,
            "document": citation.title,
            "evidence_scope": "member_plan",
            "section": citation.section,
            "page": citation.page,
            "text": citation.text,
        }
    ]


def test_no_citation_when_the_index_has_nothing_for_this_benefit(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.rag.retrieve as retrieve

    monkeypatch.setattr(retrieve, "plan_passages", lambda plan_id: [])
    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="MRI"))
    assert result.ok and result.sources == [] and "passages" not in result.data


def test_out_of_network_100_percent_coinsurance_is_reported_not_covered(db: Session) -> None:
    # Real CMS filings sometimes mark an out-of-network tier "Covered" at 100%
    # coinsurance with no copay: the plan pays nothing for it either way. That
    # must read as "not covered" to the member, not "covered with 100%".
    result = get_plan_benefit(
        _ctx(db), PlanBenefitArgs(service="specialist", network="out_of_network")
    )
    assert result.ok
    oon = result.data["rules"][0]
    assert oon["covered"] is False
    assert oon["cost_sharing_type"] == "not_covered"
    assert oon["coinsurance"] == "100%"  # the filed figure is still shown
    assert "not covered" in oon["note"]


def test_named_procedure_uses_the_verified_mapping_and_flags_authorization(db: Session) -> None:
    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="knee MRI"))
    assert result.ok
    assert result.data["matched_by"] == "procedure_mapping"
    assert result.data["procedure_code"] == "73721"
    assert result.data["plan_benefit"] == IMAGING
    assert result.data["prior_authorization_commonly_required"] is True
    assert "not confirmation" in result.data["authorization_note"]


def test_network_filter_and_copay_formatting(db: Session) -> None:
    result = get_plan_benefit(
        _ctx(db), PlanBenefitArgs(service="urgent care", network="In-Network")
    )
    assert result.ok
    assert [r["network"] for r in result.data["rules"]] == ["in_network"]
    assert result.data["rules"][0]["copay"] == "$75.00"
    assert result.data["rules"][0]["cost_sharing_type"] == "copay"


def test_a_tier_missing_from_the_filing_is_reported_not_invented(db: Session) -> None:
    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="urgent care"))
    assert result.ok
    assert len(result.data["rules"]) == 1
    assert result.data["not_in_filing"] == ["out-of-network: not listed in this plan's filing"]


# -- matching -----------------------------------------------------------------
def test_ambiguous_words_ask_which_benefit() -> None:
    names = ["Specialist Visit", "Primary Care Visit to Treat an Injury or Illness"]
    with pytest.raises(AmbiguousServiceError) as caught:
        match_benefit("visit", names)
    assert caught.value.candidates == sorted(names)


def test_ambiguous_service_is_a_question_not_a_guess(db: Session) -> None:
    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="visit"))
    assert not result.ok
    assert "Which one" in result.error


def test_unknown_service_is_not_found(db: Session) -> None:
    result = get_plan_benefit(_ctx(db), PlanBenefitArgs(service="veterinary grooming"))
    assert not result.ok
    assert "couldn't match" in result.error


# -- ownership and access -----------------------------------------------------
def test_the_plan_comes_from_the_session_member(db: Session) -> None:
    own = get_plan_benefit(_ctx(db, "P-OWN"), PlanBenefitArgs(service="MRI"))
    other = get_plan_benefit(_ctx(db, "P-OTHER"), PlanBenefitArgs(service="MRI"))
    assert own.data["rules"][0]["coinsurance"] == "40%"
    assert other.data["rules"][0]["coinsurance"] == "10%"


def test_arguments_cannot_name_a_member_or_plan(db: Session) -> None:
    for extra in ({"member_id": "M-OTHER"}, {"plan_id": "P-OTHER"}):
        run = execute("get_plan_benefit", {"service": "MRI", **extra}, _ctx(db))
        assert not run.ok
        assert "Invalid arguments" in run.error


def test_only_members_can_call_it(db: Session) -> None:
    run = execute("get_plan_benefit", {"service": "MRI"}, _ctx(db, role="provider"))
    assert not run.ok
    assert "not available" in run.error
    assert not get_plan_benefit(_ctx(db, None), PlanBenefitArgs(service="MRI")).ok


def test_registered_and_listed_for_the_planner() -> None:
    tools = tools_for_role("member")
    assert "get_plan_benefit" in {t.name for t in tools}
    assert "get_plan_benefit" not in {t.name for t in tools_for_role("provider")}
    assert "- get_plan_benefit:" in planner_prompt(tools)


def test_execute_masks_and_returns_the_row(db: Session) -> None:
    run = execute("get_plan_benefit", {"service": "MRI"}, _ctx(db))
    assert run.ok
    assert run.result["rules"][0]["plan_wording"] == IMAGING_IN


# -- end to end on the seeded database, model stubbed ---------------------------
HERO = "M10234"


def _seeded() -> bool:
    from app.db.session import session_scope

    try:
        with session_scope() as session:
            return bool(session.scalar(select(func.count()).select_from(Member)))
    except Exception:
        return False


class PlanRecordModel:
    """Plans a get_plan_benefit call and records what the answering call receives."""

    def __init__(self) -> None:
        self.answer_inputs: list[str] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        system, last = messages[0].content, messages[-1].content
        if "planning step" in system:
            text = json.dumps(
                {
                    "standalone_question": last,
                    "intent": "coverage",
                    "tools": [{"name": "get_plan_benefit", "args": {"service": "MRI"}}],
                }
            )
        elif "hand-off notes" in system:
            text = "Wants: help\nFound: nothing yet\nNext: call the member"
        else:
            self.answer_inputs.append(last)
            text = "Your plan covers MRIs under its imaging benefit [S1]."
        return llm_router.Completion(text=text, provider="stub", model="stub", latency_ms=1)


@pytest.fixture
def chat(isolated_db: None) -> Iterator[tuple[Any, PlanRecordModel]]:
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.gateway import llm_router

    if not _seeded():
        pytest.skip("database not seeded")
    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    model = PlanRecordModel()
    mp = pytest.MonkeyPatch()
    mp.setattr(llm_router, "complete", model)
    mp.setattr(settings, "local_guard_models", False)
    mp.setattr(settings, "warm_models", False)
    from app.gateway.rate_limit import limiter
    from app.main import create_app

    limiter.reset()
    client = TestClient(create_app())
    r = client.post("/api/auth/login", json={"username": HERO, "password": settings.demo_password})
    assert r.status_code == 200, r.text
    yield client, model
    mp.undo()


def test_mri_coverage_question_reaches_the_model_with_the_exact_row(chat: Any) -> None:
    from app.db.session import session_scope

    client, model = chat
    r = client.post(
        "/api/chat",
        json={"message": "Is an MRI covered by my plan?"},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    assert r.status_code == 200, r.text
    events = [json.loads(b.split("data: ", 1)[1]) for b in r.text.split("\n\n") if "data: " in b]
    assert events[-1]["path"] == "answered"

    with session_scope() as session:
        member = session.get(Member, HERO)
        assert member is not None
        row = session.scalar(
            select(PlanBenefit).where(
                PlanBenefit.plan_id == member.plan_id,
                PlanBenefit.benefit_name == IMAGING,
                PlanBenefit.network_tier == "in_network",
            )
        )
        assert row is not None
        wording = row.display_text
    assert model.answer_inputs, "the answering call never ran"
    sent = model.answer_inputs[-1]
    assert "get_plan_benefit" in sent
    assert json.dumps(wording)[1:-1] in sent


def test_mri_coverage_question_gets_a_citable_sbc_passage(chat: Any) -> None:
    # get_plan_benefit alone answers this (no search_plan_documents call), so
    # this exercises the gateway's own merge of its citation into <context>.
    client, model = chat
    r = client.post(
        "/api/chat",
        json={"message": "Is an MRI covered by my plan?"},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    assert r.status_code == 200, r.text
    events = [json.loads(b.split("data: ", 1)[1]) for b in r.text.split("\n\n") if "data: " in b]
    assert events[-1]["path"] == "answered"
    assert model.answer_inputs, "the answering call never ran"
    sent = model.answer_inputs[-1]
    assert "<context>" in sent
    assert "[S1]" in sent  # the SBC passage is labelled and quotable


# -- comparing two named services (T13, 17 Dec eval) ---------------------------
class TwoBenefitModel:
    """Plans get_plan_benefit for two different services, as a comparison asks."""

    def __init__(self) -> None:
        self.answer_inputs: list[str] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        system, last = messages[0].content, messages[-1].content
        if "planning step" in system:
            text = json.dumps(
                {
                    "standalone_question": last,
                    "intent": "coverage",
                    "tools": [
                        {"name": "get_plan_benefit", "args": {"service": "urgent care"}},
                        {"name": "get_plan_benefit", "args": {"service": "emergency room"}},
                    ],
                }
            )
        elif "hand-off notes" in system:
            text = "Wants: help\nFound: nothing yet\nNext: call the member"
        else:
            self.answer_inputs.append(last)
            text = "Both urgent care and the ER are covered."
        return llm_router.Completion(text=text, provider="stub", model="stub", latency_ms=1)


@pytest.fixture
def two_benefit_chat(isolated_db: None) -> Iterator[tuple[Any, TwoBenefitModel]]:
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.gateway import llm_router

    if not _seeded():
        pytest.skip("database not seeded")
    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    model = TwoBenefitModel()
    mp = pytest.MonkeyPatch()
    mp.setattr(llm_router, "complete", model)
    mp.setattr(settings, "local_guard_models", False)
    mp.setattr(settings, "warm_models", False)
    from app.gateway.rate_limit import limiter
    from app.main import create_app

    limiter.reset()
    client = TestClient(create_app())
    r = client.post("/api/auth/login", json={"username": HERO, "password": settings.demo_password})
    assert r.status_code == 200, r.text
    yield client, model
    mp.undo()


def test_two_named_services_both_reach_the_answering_call(two_benefit_chat: Any) -> None:
    # T13: "urgent care instead of an ER visit" was answered from only the
    # urgent-care lookup -- a second get_plan_benefit call for the same tool
    # name overwrote the first's result instead of being kept alongside it.
    client, model = two_benefit_chat
    r = client.post(
        "/api/chat",
        json={"message": "Does my plan cover an urgent care visit instead of an ER visit?"},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    assert r.status_code == 200, r.text
    events = [json.loads(b.split("data: ", 1)[1]) for b in r.text.split("\n\n") if "data: " in b]
    done = events[-1]
    assert done["path"] == "answered"
    tool_names = [t["name"] for t in done["trace"]["tools"]]
    assert tool_names == ["get_plan_benefit", "get_plan_benefit"]
    assert all(t["ok"] for t in done["trace"]["tools"])
    assert model.answer_inputs, "the answering call never ran"
    sent = model.answer_inputs[-1]
    assert "Urgent Care Centers or Facilities" in sent
    assert "Emergency Room Services" in sent
