"""Provider search functionality and authorization tests."""

from datetime import date
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Provider
from app.gateway.tool_registry import ToolContext, execute, tools_for_role
from app.tools.providers import FindProviderArgs, find_provider


@pytest.fixture
def ctx():
    engine = create_engine("sqlite:///:memory:")
    Provider.__table__.create(engine)

    with Session(engine) as db:
        for i in range(8):
            db.add(
                Provider(
                    npi=str(1000000000 + i),
                    name=f"Test Provider {i}",
                    specialty="Cardiovascular Disease",
                    specialty_group="Cardiovascular Disease",
                    taxonomy_code=None,
                    address="Test Address",
                    city="Dallas",
                    state="TX",
                    zip_code="75001",
                    phone=None,
                    in_network=i < 6,
                    network_rule="Test fixture",
                    source="test",
                    source_url="https://example.com",
                    retrieved_on=date.today(),
                )
            )

        db.commit()

        yield cast(
            ToolContext,
            SimpleNamespace(
                db=db,
                member=object(),
                user=SimpleNamespace(role="member"),
            ),
        )

    engine.dispose()


def test_cardiologist_alias(ctx):
    result = find_provider(
        ctx,
        FindProviderArgs(
            specialty="cardiologist",
            city="Dallas",
        ),
    )

    assert result.ok
    assert result.data["count"] == 5
    assert all(p["in_network"] for p in result.data["providers"])


def test_case_insensitive_search(ctx):
    result = find_provider(
        ctx,
        FindProviderArgs(
            specialty="CARDIOLOGY",
            city="dallas",
        ),
    )

    assert result.ok
    assert result.data["count"] == 5


def test_unknown_city(ctx):
    result = find_provider(
        ctx,
        FindProviderArgs(
            specialty="cardiologist",
            city="Unknown City",
        ),
    )

    assert result.ok
    assert result.data["providers"] == []
    assert result.data["count"] == 0


def test_unknown_specialty(ctx):
    result = find_provider(
        ctx,
        FindProviderArgs(
            specialty="Unknown Specialty",
            city="Dallas",
        ),
    )

    assert result.ok
    assert result.data["count"] == 0


def test_network_filter(ctx):
    for row in ctx.db.query(Provider).all():
        row.in_network = False

    ctx.db.commit()

    filtered = find_provider(
        ctx,
        FindProviderArgs(
            specialty="cardiology",
            city="Dallas",
        ),
    )

    unfiltered = find_provider(
        ctx,
        FindProviderArgs(
            specialty="cardiology",
            city="Dallas",
            in_network_only=False,
        ),
    )

    assert filtered.data["count"] == 0
    assert unfiltered.data["count"] == 5


def test_network_disclaimer(ctx):
    result = find_provider(
        ctx,
        FindProviderArgs(
            specialty="cardiology",
            city="Dallas",
        ),
    )

    assert result.data["network_membership_simulated"] is True
    assert "simulated" in result.data["notice"]


@pytest.mark.parametrize(
    "args",
    [
        {"specialty": "", "city": "Dallas"},
        {"specialty": "cardiology", "city": ""},
        {"specialty": "cardiology", "city": "Dallas", "member_id": "M10555"},
        {"specialty": "cardiology", "city": "Dallas", "in_network_only": "yes"},
    ],
)
def test_invalid_arguments(args):
    with pytest.raises(ValidationError):
        FindProviderArgs.model_validate(args)


def test_missing_member(ctx):
    ctx.member = None

    result = find_provider(
        ctx,
        FindProviderArgs(
            specialty="cardiology",
            city="Dallas",
        ),
    )

    assert not result.ok


def test_role_restrictions():
    assert "find_provider" in {tool.name for tool in tools_for_role("member")}

    for role in ("agent", "admin", "provider"):
        assert "find_provider" not in {tool.name for tool in tools_for_role(role)}


def test_unauthorized_execution(ctx):
    ctx.user.role = "provider"

    result = execute(
        "find_provider",
        {"specialty": "cardiology", "city": "Dallas"},
        ctx,
    )

    assert not result.ok
