from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.tools.benefits import NoArgs, get_benefits_balance, load_balance
from app.tools.cost_estimator import EstimateArgs


def make_context(row=None):
    plan = SimpleNamespace(
        name="Test Plan",
        plan_type="HMO",
        metal_level="Bronze",
        year=2026,
        deductible_ind=Decimal("4000"),
        oop_max_ind=Decimal("8000"),
    )
    db = MagicMock()
    db.get.return_value = plan
    db.scalar.return_value = row
    member = SimpleNamespace(member_id="TEST", plan_id="TEST_PLAN")
    return SimpleNamespace(db=db, member=member)


def test_missing_balance_is_not_reported_as_zero():
    ctx = make_context()
    result = get_benefits_balance(ctx, NoArgs())

    assert result.ok
    assert result.data["deductible"] == "$4,000.00"
    assert result.data["deductible_used"] is None
    assert result.data["deductible_left"] is None
    assert result.data["out_of_pocket_used"] is None
    assert result.data["out_of_pocket_left"] is None
    assert result.data["accumulator_year"] is None


def test_missing_balance_prevents_personalized_calculation():
    ctx = make_context()

    with pytest.raises(LookupError, match="No accumulator record"):
        load_balance(ctx, ctx.member)


def test_verified_balance_and_provenance():
    row = SimpleNamespace(
        deductible_used=Decimal("640.37"),
        oop_used=Decimal("1000"),
        plan_year=2026,
        computed_at=None,
    )
    ctx = make_context(row)
    result = get_benefits_balance(ctx, NoArgs())

    assert result.ok
    assert result.data["deductible_used"] == "$640.37"
    assert result.data["deductible_left"] == "$3,359.63"
    assert result.data["accumulator_year"] == 2026
    assert result.data["balance_source"] == "Member accumulator record"

    statement = str(ctx.db.scalar.call_args.args[0])
    assert "accumulators.plan_year =" in statement
    assert "accumulators.member_id =" in statement


@pytest.mark.parametrize("quantity", [0, -1, 101])
def test_invalid_quantity_is_rejected(quantity):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        EstimateArgs(procedure="physical therapy", quantity=quantity)
