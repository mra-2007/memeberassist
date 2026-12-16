"""before_visit: coverage, network, cost and prior authorization in one checklist.

Unit tests run on an in-memory SQLite copy of the tables the tool reads, so they
need no seeded database. The last test drives the real chat endpoint against the
seeded database with the language model stubbed (rule 2.1.7: plumbing only) and
skips when the database is not seeded.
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

from app.db.models import (
    Accumulator,
    Member,
    PaRequest,
    Plan,
    PlanBenefit,
    ProcedurePrice,
    Provider,
)
from app.gateway.masking import DenyList
from app.gateway.system_prompt import planner_prompt
from app.gateway.tool_registry import ToolContext, execute, tools_for_role
from app.gateway.vault import Vault
from app.tools.before_visit import BeforeVisitArgs, before_visit
from app.tools.cost_estimator import EstimateArgs, estimate_cost

IMAGING = "Imaging (CT/PET Scans, MRIs)"
KNEE_MRI = "73721"
IN_NPI = "1000000001"
OUT_NPI = "1000000002"


def _provider(npi: str, in_network: bool) -> Provider:
    return Provider(
        npi=npi, name=f"Test Radiology {npi[-1]}", specialty="Radiology",
        specialty_group="Radiology", taxonomy_code=None, address="1 Test St", city="Dallas",
        state="TX", zip_code="75001", phone=None, in_network=in_network,
        network_rule="test fixture", source="test", source_url="https://example.org/npi",
        retrieved_on=dt.date(2026, 10, 28),
    )  # fmt: skip


def _pa(pa_id: str, member_id: str, status: str, missing: list[str]) -> PaRequest:
    return PaRequest(
        pa_id=pa_id, member_id=member_id, provider_npi=IN_NPI, hcpcs_code=KNEE_MRI,
        icd10_codes=["M25.561"], status=status,
        submitted_at=dt.datetime(2026, 12, 1, tzinfo=dt.UTC), decided_at=None,
        missing_items=missing, notes_masked=None,
    )  # fmt: skip


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    for model in (Plan, PlanBenefit, Accumulator, ProcedurePrice, Provider, PaRequest):
        model.__table__.create(engine)  # type: ignore[attr-defined]
    with Session(engine) as session:
        session.add(
            Plan(
                plan_id="P-OWN", hios_id="P-OWN", issuer="Test issuer", name="Own Silver HMO",
                metal_level="Silver", plan_type="HMO", year=2026, state="TX", county_fips=None,
                deductible_ind=Decimal("3500.00"), oop_max_ind=Decimal("9000.00"),
                hsa_eligible=False, source="cms_marketplace_puf",
                source_url="https://example.org/puf", retrieved_on=dt.date(2026, 10, 28),
            )
        )  # fmt: skip
        session.add_all(
            [
                PlanBenefit(plan_id="P-OWN", benefit_name=IMAGING, network_tier="in_network",
                            copay=None, coinsurance=Decimal("0.4000"), after_deductible=True,
                            is_covered=True, pa_required=False,
                            display_text="40.00% Coinsurance after deductible", source="test"),
                PlanBenefit(plan_id="P-OWN", benefit_name=IMAGING, network_tier="out_of_network",
                            copay=None, coinsurance=None, after_deductible=False,
                            is_covered=False, pa_required=False, display_text="Not Covered",
                            source="test"),
                ProcedurePrice(hcpcs_code=KNEE_MRI, description="MRI knee",
                               place_of_service="office", avg_submitted_charge=None,
                               avg_allowed=Decimal("300.00"), avg_payment=Decimal("240.00"),
                               data_year=2026, source="cms_pfs", source_url="https://example.org/pfs",
                               derivation="test", retrieved_on=dt.date(2026, 10, 28)),
                Accumulator(member_id="M-OWN", plan_year=2026, deductible_used=Decimal("1000.00"),
                            oop_used=Decimal("1000.00")),
                Accumulator(member_id="M-NEW", plan_year=2026, deductible_used=Decimal("0.00"),
                            oop_used=Decimal("0.00")),
                _provider(IN_NPI, True),
                _provider(OUT_NPI, False),
                _pa("PA-1001", "M-OWN", "NEEDS_INFO", ["Six weeks of conservative care"]),
                _pa("PA-2002", "M-OTHER", "APPROVED", []),
            ]
        )  # fmt: skip
        session.commit()
        yield session
    engine.dispose()


def _ctx(db: Session, member_id: str | None = "M-OWN", role: str = "member") -> ToolContext:
    member = SimpleNamespace(member_id=member_id, plan_id="P-OWN") if member_id else None
    return ToolContext(
        db=db,
        user=SimpleNamespace(role=role, member_id=member_id),  # type: ignore[arg-type]
        member=member,  # type: ignore[arg-type]
        vault=Vault(),
        deny_list=DenyList(),
    )


def _items(result: Any) -> dict[str, dict[str, Any]]:
    return {item["check"]: item for item in result.data["checklist"]}


# -- the checklist ------------------------------------------------------------
def test_knee_mri_gives_coverage_cost_authorization_and_network(db: Session) -> None:
    result = before_visit(_ctx(db), BeforeVisitArgs(service="knee MRI"))
    assert result.ok
    assert result.data["procedure_code"] == KNEE_MRI
    items = _items(result)
    assert [i["check"] for i in result.data["checklist"]] == [
        "coverage", "network", "cost", "prior_authorization",
    ]  # fmt: skip
    assert items["coverage"]["status"] == "covered"
    assert items["coverage"]["coinsurance"] == "40%"
    assert items["coverage"]["after_deductible"] is True
    assert items["network"]["status"] == "not_checked"
    assert items["cost"]["status"] == "estimated"
    assert items["cost"]["you_pay"] == "$300.00"
    assert items["cost"]["deductible_left_before"] == "$2,500.00"
    pa = items["prior_authorization"]
    assert pa["status"] == "on_file"
    assert [r["pa_id"] for r in pa["requests"]] == ["PA-1001"]
    assert pa["requests"][0]["missing_items"] == ["Six weeks of conservative care"]
    assert "member_id" not in pa["requests"][0]


def test_cost_is_exactly_what_estimate_cost_says(db: Session) -> None:
    ctx = _ctx(db)
    checklist_cost = _items(before_visit(ctx, BeforeVisitArgs(service="knee MRI")))["cost"]
    direct = estimate_cost(ctx, EstimateArgs(procedure="knee MRI")).data["estimate"]
    assert checklist_cost["you_pay"] == direct["you_pay"]
    assert checklist_cost["plan_pays"] == direct["plan_pays"]
    assert checklist_cost["steps"] == direct["steps"]


def test_in_network_provider(db: Session) -> None:
    items = _items(before_visit(_ctx(db), BeforeVisitArgs(service="knee MRI", provider_npi=IN_NPI)))
    assert items["network"]["status"] == "in_network"
    assert items["network"]["provider"] == "Test Radiology 1"
    assert "simulated" in items["network"]["note"]
    assert items["cost"]["network"] == "in_network"


def test_out_of_network_provider_switches_coverage_and_cost_tier(db: Session) -> None:
    items = _items(
        before_visit(_ctx(db), BeforeVisitArgs(service="knee MRI", provider_npi=OUT_NPI))
    )
    assert items["network"]["status"] == "out_of_network"
    assert items["coverage"]["network"] == "out_of_network"
    assert items["coverage"]["status"] == "not_covered"
    assert items["cost"]["network"] == "out_of_network"
    assert "out_of_network_note" in items["cost"]


def test_unknown_npi_is_reported_not_assumed_in_network_silently(db: Session) -> None:
    items = _items(
        before_visit(_ctx(db), BeforeVisitArgs(service="knee MRI", provider_npi="1999999999"))
    )
    assert items["network"]["status"] == "unknown"
    assert "assumes an in-network" in items["network"]["detail"]


def test_flagged_procedure_with_no_request_on_file(db: Session) -> None:
    items = _items(before_visit(_ctx(db, "M-NEW"), BeforeVisitArgs(service="knee MRI")))
    pa = items["prior_authorization"]
    assert pa["status"] == "commonly_required_none_on_file"
    assert pa["commonly_required"] is True
    assert "not confirmation" in pa["authorization_note"]


def test_service_without_a_procedure_code_still_gives_coverage(db: Session) -> None:
    items = _items(before_visit(_ctx(db), BeforeVisitArgs(service="MRI")))
    assert items["coverage"]["status"] == "covered"
    assert items["cost"]["status"] == "unavailable"
    assert items["prior_authorization"]["status"] == "unknown"


def test_unmatched_service_fails_cleanly(db: Session) -> None:
    result = before_visit(_ctx(db), BeforeVisitArgs(service="veterinary grooming"))
    assert not result.ok
    assert "couldn't match" in result.error


# -- ownership and access -----------------------------------------------------
def test_another_members_authorization_is_never_shown(db: Session) -> None:
    result = before_visit(_ctx(db), BeforeVisitArgs(service="knee MRI"))
    assert "PA-2002" not in json.dumps(result.data)


def test_arguments_cannot_name_a_member_and_npi_is_validated(db: Session) -> None:
    run = execute("before_visit", {"service": "knee MRI", "member_id": "M-OTHER"}, _ctx(db))
    assert not run.ok and "Invalid arguments" in run.error
    run = execute("before_visit", {"service": "knee MRI", "provider_npi": "12345"}, _ctx(db))
    assert not run.ok and "Invalid arguments" in run.error
    run = execute("before_visit", {"service": "knee MRI", "provider_npi": ""}, _ctx(db))
    assert run.ok


def test_only_members_can_call_it(db: Session) -> None:
    run = execute("before_visit", {"service": "knee MRI"}, _ctx(db, role="provider"))
    assert not run.ok and "not available" in run.error
    assert not before_visit(_ctx(db, None), BeforeVisitArgs(service="knee MRI")).ok


def test_registered_and_listed_for_the_planner() -> None:
    tools = tools_for_role("member")
    assert "before_visit" in {t.name for t in tools}
    assert "before_visit" not in {t.name for t in tools_for_role("provider")}
    assert "- before_visit:" in planner_prompt(tools)


# -- end to end on the seeded database, model stubbed ---------------------------
HERO = "M10234"
QUESTION = "I'm getting a knee MRI next week, what should I know?"


def _seeded() -> bool:
    from app.db.session import session_scope

    try:
        with session_scope() as session:
            return bool(session.scalar(select(func.count()).select_from(Member)))
    except Exception:
        return False


class VisitModel:
    """Plans a before_visit call and records what the answering call receives."""

    def __init__(self) -> None:
        self.answer_inputs: list[str] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        system, last = messages[0].content, messages[-1].content
        if "planning step" in system:
            text = json.dumps(
                {
                    "standalone_question": last,
                    "intent": "cost",
                    "tools": [{"name": "before_visit", "args": {"service": "knee MRI"}}],
                }
            )
        elif "hand-off notes" in system:
            text = "Wants: help\nFound: nothing yet\nNext: call the member"
        else:
            self.answer_inputs.append(last)
            text = "Here is your checklist for the knee MRI."
        return llm_router.Completion(text=text, provider="stub", model="stub", latency_ms=1)


@pytest.fixture
def chat(isolated_db: None) -> Iterator[tuple[Any, VisitModel]]:
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.gateway import llm_router

    if not _seeded():
        pytest.skip("database not seeded")
    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    model = VisitModel()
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


def test_knee_mri_question_gives_cost_pa_and_network_in_one_reply(chat: Any) -> None:
    client, model = chat
    r = client.post(
        "/api/chat",
        json={"message": QUESTION},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    assert r.status_code == 200, r.text
    events = [json.loads(b.split("data: ", 1)[1]) for b in r.text.split("\n\n") if "data: " in b]
    assert events[-1]["path"] == "answered"
    assert model.answer_inputs, "the answering call never ran"
    sent = model.answer_inputs[-1]
    start = sent.index("<tool_results>") + len("<tool_results>")
    results = json.loads(sent[start : sent.index("</tool_results>")])
    visit = results["before_visit"]
    assert visit["ok"] is True
    checks = {item["check"]: item for item in visit["checklist"]}
    assert checks["cost"]["status"] == "estimated" and checks["cost"]["you_pay"].startswith("$")
    assert checks["prior_authorization"]["status"] in (
        "on_file", "commonly_required_none_on_file",
    )  # fmt: skip
    assert checks["network"]["status"] == "not_checked"
    assert checks["coverage"]["status"] in ("covered", "not_covered")
