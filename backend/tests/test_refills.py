"""Refill schedule and member isolation tests."""

from datetime import date, timedelta
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Refill
from app.gateway.tool_registry import ToolContext, execute, tools_for_role
from app.tools.refills import RefillArgs, get_my_refills


@pytest.fixture
def ctx():
    engine = create_engine("sqlite:///:memory:")
    Refill.__table__.create(engine)

    today = date.today()

    with Session(engine) as db:
        for i, offset in enumerate((-2, 0, 3, 15)):
            db.add(
                Refill(
                    member_id="M10234",
                    rxcui=str(1000 + i),
                    drug_name=f"Test Medication {i}",
                    last_fill=today + timedelta(days=offset - 30),
                    days_supply=30,
                    next_due=today + timedelta(days=offset),
                    is_synthetic=True,
                )
            )

        db.add(
            Refill(
                member_id="M10555",
                rxcui="9999",
                drug_name="Other Member Medication",
                last_fill=today - timedelta(days=27),
                days_supply=30,
                next_due=today + timedelta(days=3),
                is_synthetic=True,
            )
        )

        db.commit()

        yield cast(
            ToolContext,
            SimpleNamespace(
                db=db,
                member=SimpleNamespace(member_id="M10234"),
                user=SimpleNamespace(role="member"),
            ),
        )

    engine.dispose()


def test_returns_own_refills(ctx):
    result = get_my_refills(ctx, RefillArgs())

    assert result.ok
    assert result.data["count"] == 4


def test_member_isolation(ctx):
    result = get_my_refills(ctx, RefillArgs())

    names = [r["drug_name"] for r in result.data["refills"]]

    assert "Other Member Medication" not in names


def test_second_member(ctx):
    ctx.member.member_id = "M10555"

    result = get_my_refills(ctx, RefillArgs())

    assert result.data["count"] == 1
    assert result.data["refills"][0]["drug_name"] == "Other Member Medication"


def test_refill_statuses(ctx):
    result = get_my_refills(ctx, RefillArgs())

    statuses = [r["status"] for r in result.data["refills"]]

    assert statuses == [
        "overdue",
        "due_today",
        "due_soon",
        "upcoming",
    ]


def test_due_soon_count(ctx):
    result = get_my_refills(ctx, RefillArgs())

    assert result.data["due_soon_count"] == 3


def test_sorted_by_due_date(ctx):
    result = get_my_refills(ctx, RefillArgs())

    dates = [r["next_due"] for r in result.data["refills"]]

    assert dates == sorted(dates)


def test_no_refills(ctx):
    ctx.member.member_id = "M99999"

    result = get_my_refills(ctx, RefillArgs())

    assert result.ok
    assert result.data["count"] == 0
    assert result.data["refills"] == []


def test_reject_member_id_argument():
    with pytest.raises(ValidationError):
        RefillArgs.model_validate({"member_id": "M10555"})


def test_missing_member(ctx):
    ctx.member = None

    assert not get_my_refills(ctx, RefillArgs()).ok


def test_role_restrictions():
    assert "get_my_refills" in {t.name for t in tools_for_role("member")}

    for role in ("agent", "admin", "provider"):
        assert "get_my_refills" not in {t.name for t in tools_for_role(role)}


def test_unauthorized_execution(ctx):
    ctx.user.role = "provider"

    result = execute("get_my_refills", {}, ctx)

    assert not result.ok


def test_medication_disclaimer(ctx):
    result = get_my_refills(ctx, RefillArgs())

    assert "not medication or dosing instructions" in result.data["notice"]
