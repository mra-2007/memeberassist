"""Cost what-if: the series arithmetic, its edge cases and the API route.

In-memory SQLite; no seeded database and no model needed.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.deps import current_user
from app.db.models import Accumulator, Base, Member, Plan, PlanBenefit, ProcedurePrice, User
from app.db.session import get_db
from app.main import create_app
from app.services import what_if

TODAY = dt.date(2026, 6, 15)
IMAGING = "Imaging (CT/PET Scans, MRIs)"
PT = "Outpatient Rehabilitation Services"


def _price(code: str, allowed: str, setting: str = "office") -> ProcedurePrice:
    return ProcedurePrice(
        hcpcs_code=code,
        description=f"code {code}",
        place_of_service=setting,
        avg_allowed=Decimal(allowed),
        avg_payment=Decimal(allowed),
        data_year=2026,
        source="cms_pfs",
        source_url="https://example.test/pfs",
        derivation="test",
        retrieved_on=TODAY,
    )


def _benefit(name: str, text: str, **values: object) -> PlanBenefit:
    return PlanBenefit(
        plan_id="P1",
        benefit_name=name,
        network_tier="in_network",
        display_text=text,
        source="test",
        **values,
    )


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        session.add(
            Plan(
                plan_id="P1",
                hios_id="P1",
                issuer="Test Issuer",
                name="Test Silver",
                metal_level="Silver",
                plan_type="HMO",
                year=2026,
                state="TX",
                deductible_ind=Decimal("1000.00"),
                oop_max_ind=Decimal("2000.00"),
                source="test",
                source_url="https://example.test/plans",
                retrieved_on=TODAY,
            )
        )
        session.add_all(
            [
                _benefit(
                    IMAGING,
                    "20.00% Coinsurance after deductible",
                    coinsurance=Decimal("0.20"),
                    after_deductible=True,
                ),
                _benefit(PT, "$40.00 Copay", copay=Decimal("40.00")),
            ]
        )
        session.add_all(
            [
                _price("73721", "1200.00"),
                _price("73721", "1500.00", "facility"),
                _price("97110", "30.00"),
                _price("97810", "45.00"),
            ]
        )
        session.add(
            Member(
                member_id="M1", first_name="Test", last_name="One", dob=dt.date(1980, 1, 1),
                gender="F", phone="0", email="m1@example.test", address="x", city="Austin",
                state="TX", zip_code="78701", plan_id="P1",
            )
        )  # fmt: skip
        session.flush()
        session.add(
            Accumulator(
                member_id="M1",
                plan_year=2026,
                deductible_used=Decimal("100.00"),
                oop_used=Decimal("100.00"),
            )
        )
        session.add_all(
            [
                User(id=1, username="m1", password_hash="x", role="member", member_id="M1",
                     display_name="Member One"),
                User(id=2, username="agent", password_hash="x", role="agent",
                     display_name="Agent"),
            ]
        )  # fmt: skip
        session.commit()
        yield session


def _run(db: Session, **kwargs: object) -> dict:
    member = db.get(Member, "M1")
    assert member is not None
    return what_if.what_if(db, member, **kwargs)  # type: ignore[arg-type]


def test_specification_example_then_coinsurance_only(db: Session) -> None:
    # $900 deductible left, 20% after deductible, $1,200 benchmark: $960, then $240.
    result = _run(db, code="73721", visits=2)
    first, second = result["series"]
    assert first["you_pay"] == "960.00"
    assert first["to_deductible"] == "900.00"
    assert first["deductible_left_after"] == "0.00"
    assert second["you_pay"] == "240.00"
    assert second["to_deductible"] == "0.00"
    assert result["total"] == {"cost": "2400.00", "you_pay": "1200.00", "plan_pays": "1200.00"}
    assert result["deductible_met_at_visit"] == 1
    assert result["price_is_benchmark"] is True
    assert result["service"]["setting"] == "office"


def test_out_of_pocket_cap_stops_further_cost(db: Session) -> None:
    # $1,900 out-of-pocket left: 960 + 240 + 240 + 240 = 1680, then capped at 220, then 0.
    series = _run(db, code="73721", visits=6)["series"]
    assert [v["you_pay"] for v in series] == [
        "960.00",
        "240.00",
        "240.00",
        "240.00",
        "220.00",
        "0.00",
    ]
    assert series[4]["oop_capped"] is True
    assert series[4]["oop_left_after"] == "0.00"
    assert _run(db, code="73721", visits=6)["oop_reached_at_visit"] == 5


def test_custom_price_replaces_the_benchmark(db: Session) -> None:
    result = _run(db, code="73721", visits=1, price=Decimal("500"))
    assert result["price_is_benchmark"] is False
    assert result["series"][0]["you_pay"] == "500.00"


def test_copay_not_subject_to_deductible(db: Session) -> None:
    result = _run(db, code="97110", visits=3)
    # The $40 copay is more than the $30 price, so the member pays the price.
    assert [v["you_pay"] for v in result["series"]] == ["30.00"] * 3
    assert result["deductible_met_at_visit"] is None


def test_not_covered_service_counts_toward_nothing(db: Session) -> None:
    result = _run(db, code="97810", visits=2)
    assert result["rule"]["covered"] is False
    assert [v["you_pay"] for v in result["series"]] == ["45.00", "45.00"]
    assert result["series"][-1]["oop_left_after"] == "1900.00"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"code": "73721", "visits": 0}, "between 1 and"),
        ({"code": "73721", "visits": 1, "price": Decimal("-1")}, "price"),
        ({"code": "00000", "visits": 1}, "don't have a price"),
    ],
)
def test_bad_inputs_are_refused(db: Session, kwargs: dict, message: str) -> None:
    with pytest.raises(what_if.WhatIfError, match=message):
        _run(db, **kwargs)


def test_services_list_only_priced_codes(db: Session) -> None:
    codes = {s.code for s in what_if.services(db)}
    assert codes == {"73721", "97110", "97810"}


def _client(db: Session, user_id: int) -> TestClient:
    app = create_app()

    def _db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[current_user] = lambda: db.get(User, user_id)
    return TestClient(app)


def test_api_estimate_and_services(db: Session) -> None:
    client = _client(db, 1)
    body = client.get("/api/member/what-if", params={"code": "73721", "visits": 2}).json()
    assert body["total"]["you_pay"] == "1200.00"
    services = client.get("/api/member/what-if/services").json()
    assert {s["code"] for s in services["services"]} == {"73721", "97110", "97810"}


def test_api_validates_and_checks_role(db: Session) -> None:
    client = _client(db, 1)
    assert (
        client.get("/api/member/what-if", params={"code": "73721", "visits": 99}).status_code == 422
    )
    assert client.get("/api/member/what-if", params={"code": "abc", "visits": 1}).status_code == 422
    assert _client(db, 2).get("/api/member/what-if/services").status_code == 403
