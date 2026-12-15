"""My plan at a glance: arithmetic, deadlines, member isolation and the API route.

Runs on an in-memory SQLite database, so it needs neither the seeded Postgres
database nor any model. No language model is involved in this feature at all.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.deps import current_user
from app.db.models import (
    Accumulator,
    AppealLetter,
    AuditLog,
    Base,
    Claim,
    Member,
    PaRequest,
    Plan,
    Provider,
    Refill,
    User,
)
from app.db.session import get_db
from app.main import create_app
from app.services import plan_glance

TODAY = dt.date(2026, 6, 15)
YEAR = 2026


def _plan(plan_id: str, deductible: str, oop: str) -> Plan:
    return Plan(
        plan_id=plan_id,
        hios_id=plan_id,
        issuer="Test Issuer",
        name=f"Test Silver {plan_id}",
        metal_level="Silver",
        plan_type="HMO",
        year=YEAR,
        state="TX",
        deductible_ind=Decimal(deductible),
        oop_max_ind=Decimal(oop),
        source="test",
        source_url="https://example.test/plans",
        retrieved_on=TODAY,
    )


def _member(member_id: str, plan_id: str) -> Member:
    return Member(
        member_id=member_id,
        first_name="Test",
        last_name=member_id,
        dob=dt.date(1980, 1, 1),
        gender="F",
        phone="000",
        email=f"{member_id}@example.test",
        address="1 Test St",
        city="Austin",
        state="TX",
        zip_code="78701",
        plan_id=plan_id,
    )


def _claim(claim_id: str, member_id: str, days_ago: int, status: str, **extra: object) -> Claim:
    values: dict[str, object] = {
        "claim_id": claim_id,
        "member_id": member_id,
        "provider_npi": "1234567890",
        "service_date": TODAY - dt.timedelta(days=days_ago),
        "icd10_codes": ["M25.561"],
        "hcpcs_code": "73721",
        "place_of_service": "office",
        "billed": Decimal("100.00"),
        "allowed": Decimal("80.00"),
        "plan_paid": Decimal("60.00"),
        "member_resp": Decimal("20.00"),
        "status": status,
        "status_rule": "test",
    }
    if status == "DENIED":
        values["denial_code"] = extra.pop("denial_code", "PA_MISSING")
    values.update(extra)
    return Claim(**values)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([_plan("P1", "2000.00", "8000.00"), _plan("P2", "0.00", "5000.00")])
        session.add(
            Provider(
                npi="1234567890",
                name="Test Clinic",
                specialty="Radiology",
                specialty_group="Radiology",
                address="1 Test St",
                city="Austin",
                state="TX",
                zip_code="78701",
                in_network=True,
                network_rule="test",
                source="test",
                source_url="https://example.test/npi",
                retrieved_on=TODAY,
            )
        )
        session.add_all([_member("M1", "P1"), _member("M2", "P1"), _member("M3", "P2")])
        session.flush()
        session.add_all(
            [
                User(id=1, username="m1", password_hash="x", role="member", member_id="M1",
                     display_name="Member One"),
                User(id=2, username="m2", password_hash="x", role="member", member_id="M2",
                     display_name="Member Two"),
                User(id=3, username="doc", password_hash="x", role="provider",
                     provider_npi="1234567890", display_name="Dr Test"),
            ]
        )  # fmt: skip
        session.add(
            Accumulator(
                member_id="M1",
                plan_year=YEAR,
                deductible_used=Decimal("500.00"),
                oop_used=Decimal("1200.00"),
            )
        )
        session.add(
            Accumulator(
                member_id="M2",
                plan_year=YEAR,
                deductible_used=Decimal("2500.00"),
                oop_used=Decimal("9000.00"),
            )
        )
        session.add_all(
            [
                _claim("C-PAID", "M1", 40, "PAID"),
                _claim("C-PEND", "M1", 5, "PENDING"),
                # Inside the window: 160 days left, 10 days left (urgent), expired.
                _claim("C-DEN-NEW", "M1", 20, "DENIED"),
                _claim("C-DEN-URG", "M1", 170, "DENIED", denial_code="OUT_OF_NETWORK"),
                _claim("C-DEN-OLD", "M1", 200, "DENIED", denial_code="NOT_COVERED"),
                # Duplicates are a billing-office fix, not an appeal.
                _claim("C-DUP", "M1", 10, "DENIED", denial_code="DUPLICATE"),
                # Last plan year: not in year-to-date totals.
                _claim("C-LASTYR", "M1", 200, "PAID"),
                _claim("C-OTHER", "M2", 15, "DENIED"),
            ]
        )
        session.add_all(
            [
                PaRequest(pa_id="PA-OPEN", member_id="M1", provider_npi="1234567890",
                          hcpcs_code="73721", status="PENDING",
                          submitted_at=dt.datetime(2026, 6, 10, tzinfo=dt.UTC),
                          missing_items=["6 weeks of conservative care"]),
                PaRequest(pa_id="PA-INFO", member_id="M1", provider_npi="1234567890",
                          hcpcs_code="73721", status="NEEDS_INFO",
                          submitted_at=dt.datetime(2026, 6, 1, tzinfo=dt.UTC)),
                PaRequest(pa_id="PA-DONE", member_id="M1", provider_npi="1234567890",
                          hcpcs_code="73721", status="APPROVED",
                          submitted_at=dt.datetime(2026, 5, 1, tzinfo=dt.UTC)),
                PaRequest(pa_id="PA-M2", member_id="M2", provider_npi="1234567890",
                          hcpcs_code="73721", status="PENDING",
                          submitted_at=dt.datetime(2026, 6, 12, tzinfo=dt.UTC)),
            ]
        )  # fmt: skip
        for name, offset in (("Overdue", -2), ("Soon", 3), ("Later", 25), ("Far", 60)):
            session.add(
                Refill(
                    member_id="M1",
                    rxcui=name,
                    drug_name=f"{name}mycin",
                    last_fill=TODAY + dt.timedelta(days=offset - 30),
                    days_supply=30,
                    next_due=TODAY + dt.timedelta(days=offset),
                )
            )
        session.add(
            Refill(
                member_id="M2",
                rxcui="x",
                drug_name="Othermycin",
                last_fill=TODAY - dt.timedelta(days=28),
                days_supply=30,
                next_due=TODAY + dt.timedelta(days=2),
            )
        )
        session.add(AppealLetter(user_id=1, claim_id="C-DEN-NEW", body_masked="x", citations=[]))
        session.commit()
        yield session


def _glance(db: Session, member_id: str = "M1", user_id: int = 1) -> dict:
    member = db.get(Member, member_id)
    assert member is not None
    return plan_glance.build_glance(db, member, user_id=user_id, today=TODAY)


def test_balances_use_plan_limits_and_accumulator(db: Session) -> None:
    balances = _glance(db)["balances"]
    assert balances["available"] is True
    assert balances["deductible"] == {
        "limit": "2000.00",
        "used": "500.00",
        "left": "1500.00",
        "percent": 25.0,
        "met": False,
    }
    assert balances["out_of_pocket"]["left"] == "6800.00"
    assert balances["out_of_pocket"]["percent"] == 15.0


def test_balances_cap_at_the_limit(db: Session) -> None:
    balances = _glance(db, "M2", 2)["balances"]
    assert balances["deductible"]["met"] is True
    assert balances["deductible"]["left"] == "0.00"
    assert balances["deductible"]["percent"] == 100.0
    assert balances["out_of_pocket"]["used"] == "8000.00"


def test_missing_accumulator_is_reported_not_invented(db: Session) -> None:
    balances = _glance(db, "M3", 99)["balances"]
    assert balances == {
        "available": False,
        "deductible": None,
        "out_of_pocket": None,
        "as_of": None,
    }


def test_year_to_date_counts_only_this_members_plan_year(db: Session) -> None:
    ytd = _glance(db)["year_to_date"]
    # TODAY is 15 June, so anything over 165 days ago fell in the previous plan
    # year: C-DEN-URG, C-DEN-OLD and C-LASTYR are out; C-OTHER is another member.
    assert ytd["claims"] == 4
    assert ytd["paid"] == 1
    assert ytd["pending"] == 1
    assert ytd["denied"] == 2
    assert ytd["you_owe"] == "80.00"
    assert ytd["plan_paid"] == "240.00"


def test_open_prior_authorizations_only(db: Session) -> None:
    pas = _glance(db)["prior_authorizations"]
    assert [p["pa_id"] for p in pas] == ["PA-OPEN", "PA-INFO"]
    assert pas[0]["days_waiting"] == 5
    assert pas[0]["missing_items"] == ["6 weeks of conservative care"]
    assert pas[0]["procedure"].startswith("MRI")


def test_appeal_deadlines(db: Session) -> None:
    appeals = _glance(db)["appeals"]
    assert [a["claim_id"] for a in appeals] == ["C-DEN-URG", "C-DEN-NEW"]
    urgent, recent = appeals
    assert urgent["days_left"] == 10
    assert urgent["urgent"] is True
    assert urgent["deadline"] == (TODAY + dt.timedelta(days=10)).isoformat()
    assert recent["days_left"] == 160
    assert recent["urgent"] is False
    assert recent["letter_drafted"] is True
    assert urgent["letter_drafted"] is False


def test_refills_within_horizon_with_status(db: Session) -> None:
    refills = _glance(db)["refills"]
    assert [(r["drug_name"], r["status"]) for r in refills] == [
        ("Overduemycin", "overdue"),
        ("Soonmycin", "due_soon"),
        ("Latermycin", "upcoming"),
    ]


def test_next_steps_put_urgent_first(db: Session) -> None:
    steps = _glance(db)["next_steps"]
    kinds = [(s["kind"], s["tone"]) for s in steps]
    assert kinds[0] == ("appeal", "urgent")
    assert ("prior_authorization", "urgent") in kinds
    assert ("refill", "urgent") in kinds
    assert kinds[-1] == ("deductible", "normal")
    # Already drafted, so no "appeal C-DEN-NEW" step.
    assert not any("C-DEN-NEW" in s["title"] for s in steps)
    assert all(s["ask"] for s in steps)
    assert steps[-1]["title"] == "$1,500.00 left before your deductible is met"


def test_another_members_rows_never_appear(db: Session) -> None:
    text = repr(_glance(db))
    for foreign in ("C-OTHER", "PA-M2", "Othermycin"):
        assert foreign not in text


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plan_glance, "current_date", lambda: TODAY)


def _client(db: Session, user_id: int) -> TestClient:
    app = create_app()

    def _db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[current_user] = lambda: db.get(User, user_id)
    return TestClient(app)


def test_api_returns_the_signed_in_members_glance(db: Session) -> None:
    response = _client(db, 2).get("/api/member/glance")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert [a["claim_id"] for a in body["appeals"]] == ["C-OTHER"]
    assert [p["pa_id"] for p in body["prior_authorizations"]] == ["PA-M2"]
    event = db.scalar(select(AuditLog).where(AuditLog.event == "plan_glance_view"))
    assert event is not None and event.user_id == 2


def test_api_ignores_member_id_in_query(db: Session) -> None:
    body = _client(db, 2).get("/api/member/glance", params={"member_id": "M1"}).json()
    assert "C-DEN-URG" not in repr(body)


def test_api_refuses_non_members(db: Session) -> None:
    assert _client(db, 3).get("/api/member/glance").status_code == 403


def test_api_needs_a_session(db: Session) -> None:
    app = create_app()

    def _db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _db
    assert TestClient(app).get("/api/member/glance").status_code == 401
