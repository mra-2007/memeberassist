from decimal import Decimal

from app.services.cost_sharing import Accumulators, BenefitRule
from app.tools.cost_estimator import _series_estimate

D = Decimal


def rule(rate="0.40", after=True):
    return BenefitRule(
        benefit_name="Physical therapy",
        network_tier="in_network",
        copay=None,
        coinsurance=D(rate),
        after_deductible=after,
        is_covered=True,
        display_text="Test benefit",
    )


def test_six_units_before_deductible():
    left = Accumulators(D("3359.63"), D("5000"))
    result = _series_estimate(D("29.06"), rule(), left, 6)
    assert result["total_member_pays"] == "$174.36"
    assert result["total_plan_pays"] == "$0.00"
    assert result["deductible_left_after"] == "$3,185.27"
    assert left.deductible_left == D("3359.63")


def test_crossing_deductible():
    left = Accumulators(D("150"), D("5000"))
    result = _series_estimate(D("100"), rule(), left, 3)
    assert result["total_member_pays"] == "$210.00"
    assert result["total_plan_pays"] == "$90.00"
    assert result["deductible_left_after"] == "$0.00"


def test_out_of_pocket_cap():
    left = Accumulators(D("0"), D("50"))
    result = _series_estimate(D("100"), rule(), left, 3)
    assert result["total_member_pays"] == "$50.00"
    assert result["total_plan_pays"] == "$250.00"
    assert result["out_of_pocket_left_after"] == "$0.00"


def test_fully_covered():
    left = Accumulators(D("0"), D("5000"))
    result = _series_estimate(D("100"), rule("0", False), left, 6)
    assert result["total_member_pays"] == "$0.00"
    assert result["total_plan_pays"] == "$600.00"
