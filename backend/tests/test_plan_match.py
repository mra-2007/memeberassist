"""Plan matchmaker: re-pricing a member's year under each plan, and the API route.

In-memory SQLite; no seeded database and no model needed. Figures are worked
out by hand in each test's comment.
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
from app.db.models import AuditLog, Base, Claim, Member, Plan, PlanBenefit, Provider, User
from app.db.session import get_db
from app.main import create_app
from app.services import plan_match

TODAY = dt.date(2026, 6, 15)
IMAGING = "Imaging (CT/PET Scans, MRIs)"
REHAB = "Outpatient Rehabilitation Services"


def _plan(plan_id: str, plan_type: str, deductible: str, oop: str) -> Plan:
    return Plan(
        plan_id=plan_id,
        hios_id=plan_id,
        issuer="Test Issuer",
        name=f"Plan {plan_id}",
        metal_level="Silver",
        plan_type=plan_type,
        year=2026,
        state="TX",
        deductible_ind=Decimal(deductible),
        oop_max_ind=Decimal(oop),
        source="test",
        source_url="https://example.test/plans",
        retrieved_on=TODAY,
    )


def _benefit(plan_id: str, name: str, tier: str = "in_network", **values: object) -> PlanBenefit:
    return PlanBenefit(
        plan_id=plan_id,
        benefit_name=name,
        network_tier=tier,
        display_text="test",
        source="test",
        **values,
    )


def _provider(npi: str, in_network: bool) -> Provider:
    return Provider(
        npi=npi, name=f"Clinic {npi}", specialty="x", specialty_group="x", address="x",
        city="Austin", state="TX", zip_code="78701", in_network=in_network, network_rule="test",
        source="test", source_url="https://example.test/npi", retrieved_on=TODAY,
    )  # fmt: skip


def _claim(
    claim_id: str, when: dt.date, code: str, npi: str, allowed: str, billed: str, status: str,
    denial: str | None = None, member_id: str = "M1",
) -> Claim:  # fmt: skip
    return Claim(
        claim_id=claim_id, member_id=member_id, provider_npi=npi, service_date=when,
        icd10_codes=[], hcpcs_code=code, place_of_service="office", billed=Decimal(billed),
        allowed=Decimal(allowed), plan_paid=Decimal("0"), member_resp=Decimal("0"),
        status=status, denial_code=denial, status_rule="test",
    )  # fmt: skip


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        session.add_all(
            [
                _plan("P1", "HMO", "1000.00", "3000.00"),
                _plan("P2", "PPO", "0.00", "5000.00"),
                _plan("P3", "HMO", "3000.00", "9000.00"),
                _plan("OTHER-YEAR", "PPO", "0.00", "100.00"),
            ]
        )
        other = session.get(Plan, "OTHER-YEAR")
        assert other is not None
        other.year = 2025
        session.add_all(
            [
                _benefit("P1", IMAGING, coinsurance=Decimal("0.20"), after_deductible=True),
                _benefit("P1", REHAB, copay=Decimal("40.00")),
                _benefit("P2", IMAGING, copay=Decimal("100.00")),
                _benefit("P2", REHAB, copay=Decimal("20.00")),
                _benefit(
                    "P2",
                    IMAGING,
                    "out_of_network",
                    coinsurance=Decimal("0.50"),
                    after_deductible=True,
                ),
                _benefit("P3", IMAGING, coinsurance=Decimal("0.40"), after_deductible=True),
            ]
        )
        session.add_all([_provider("1111111111", True), _provider("2222222222", False)])
        session.add_all(
            [
                Member(
                    member_id=m,
                    first_name="Test",
                    last_name=m,
                    dob=dt.date(1980, 1, 1),
                    gender="F",
                    phone="0",
                    email=f"{m}@example.test",
                    address="x",
                    city="Austin",
                    state="TX",
                    zip_code="78701",
                    plan_id="P1",
                )
                for m in ("M1", "M2")
            ]
        )
        session.flush()
        session.add_all(
            [
                _claim("C1", dt.date(2026, 3, 1), "73721", "1111111111", "1200", "3000", "PAID"),
                _claim("C2", dt.date(2026, 4, 1), "97110", "1111111111", "30", "70", "PAID"),
                _claim("C3", dt.date(2026, 5, 1), "73721", "2222222222", "500", "1000",
                       "DENIED", "OUT_OF_NETWORK"),
                _claim("C4", dt.date(2026, 5, 2), "73721", "1111111111", "900", "2000",
                       "DENIED", "PA_MISSING"),
                _claim("C5", dt.date(2025, 11, 1), "73721", "1111111111", "900", "2000", "PAID"),
                _claim("C6", dt.date(2026, 2, 1), "73721", "1111111111", "5000", "9000",
                       "PAID", member_id="M2"),
            ]
        )  # fmt: skip
        session.add_all(
            [
                User(id=1, username="m1", password_hash="x", role="member", member_id="M1",
                     display_name="Member One"),
                User(id=2, username="admin", password_hash="x", role="admin",
                     display_name="Admin"),
            ]
        )  # fmt: skip
        session.commit()
        yield session


def _match(db: Session) -> dict:
    member = db.get(Member, "M1")
    assert member is not None
    return plan_match.match(db, member, today=TODAY)


def _by_id(result: dict) -> dict[str, dict]:
    return {row["plan_id"]: row for row in result["plans"]}


def test_current_plan_hmo_denies_out_of_network(db: Session) -> None:
    # C1: $1,000 deductible + 20% of $200 = $1,040. C2: $40 copay on a $30 price = $30.
    # C3: HMO, out of network: the full $1,000 charge. C4 (paperwork) and C5 (2025) left out.
    p1 = _by_id(_match(db))["P1"]
    assert p1["you_would_pay"] == "2070.00"
    assert p1["claims_not_paid"] == 1
    assert p1["deductible_met"] is True
    assert p1["is_current"] is True


def test_ppo_pays_out_of_network_with_balance_bill(db: Session) -> None:
    # C1: $100 copay. C2: $20 copay. C3: 50% of $500 allowed = $250, plus the $500
    # balance bill = $750. Total $870; the plan pays $1,100 + $10 + $250 = $1,360.
    p2 = _by_id(_match(db))["P2"]
    assert p2["you_would_pay"] == "870.00"
    assert p2["plan_would_pay"] == "1360.00"
    assert p2["claims_not_paid"] == 0


def test_uncovered_benefit_is_the_members_in_full(db: Session) -> None:
    # C1: all $1,200 to the $3,000 deductible. C2: rehab not in P3's filing, so the
    # $70 charge. C3: HMO out of network, $1,000. Total $2,270.
    p3 = _by_id(_match(db))["P3"]
    assert p3["you_would_pay"] == "2270.00"
    assert p3["claims_not_paid"] == 2


def test_ranking_saving_and_scope(db: Session) -> None:
    result = _match(db)
    assert [row["plan_id"] for row in result["plans"]] == ["P2", "P1", "P3"]
    assert result["best_plan_id"] == "P2"
    assert result["current_is_best"] is False
    assert result["saving"] == "1200.00"
    assert _by_id(result)["P3"]["difference"] == "200.00"
    assert result["claims_compared"] == 3
    assert "OTHER-YEAR" not in _by_id(result)
    assert any("premiums" in note for note in result["notes"])


def test_no_claims_is_an_honest_refusal(db: Session) -> None:
    member = db.get(Member, "M1")
    assert member is not None
    with pytest.raises(plan_match.PlanMatchError, match="no claims"):
        plan_match.match(db, member, today=dt.date(2026, 1, 1))


def _client(db: Session, user_id: int) -> TestClient:
    app = create_app()

    def _db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[current_user] = lambda: db.get(User, user_id)
    return TestClient(app)


def test_api_returns_only_the_members_own_claims(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plan_match, "current_date", lambda: TODAY)
    response = _client(db, 1).get("/api/member/plan-match")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    # M2's $5,000 claim would push every plan's total up if it leaked in.
    assert response.json()["claims_compared"] == 3
    assert db.scalar(select(AuditLog).where(AuditLog.event == "plan_match_view")) is not None
    assert _client(db, 2).get("/api/member/plan-match").status_code == 403
