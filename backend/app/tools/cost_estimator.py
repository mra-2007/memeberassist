"""Cost estimator: what a procedure is likely to cost this member.

**All arithmetic happens here, in Python.** The language model receives the
finished figures and the steps behind them and only explains them. The
calculation itself is `app/services/cost_sharing.settle`, the same function
that settles claims, so an estimate and a claim for the same service cannot
disagree.

Inputs, all real or derived from real data:

* the plan's cost sharing for the procedure's benefit category (CMS filings);
* the member's remaining deductible and out-of-pocket maximum;
* a Medicare benchmark price for the procedure code (CMS fee schedules).

The price is a **Medicare benchmark**, not this insurer's contracted rate, and
the result always says so. Where CMS's average submitted charge is unavailable
(see PROGRESS.md, blocker B7) there is a single estimate rather than a low-high
range; no multiplier is invented to manufacture one.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.db.models import PlanBenefit, ProcedurePrice
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register
from app.services.cost_sharing import Accumulators, BenefitRule, Settlement, settle
from app.tools.benefits import load_balance
from app.tools.reference import code_benefits, match_procedures

DISCLAIMER = (
    "This is an estimate, not a bill. It uses a Medicare benchmark price; "
    "your provider's actual charge and your plan's contracted rate may differ."
)


class EstimateArgs(BaseModel):
    """Arguments for ``estimate_cost``."""

    procedure: str = Field(description='plain name or 5-digit code, e.g. "knee MRI" or "73721"')
    setting: Literal["office", "facility"] | None = Field(
        default=None, description="where it is done, if the member said"
    )
    network: Literal["in_network", "out_of_network"] = Field(
        default="in_network", description='"in_network" or "out_of_network"'
    )

    quantity: int = Field(
        default=1,
        ge=1,
        le=100,
        description="Number of billable services or units requested",
    )

    @field_validator("network", mode="before")
    @classmethod
    def _normalise_network(cls, value: object) -> object:
        """Accept the spellings a model actually sends: "in-network", "Out of network", null."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return "in_network"
        if isinstance(value, str):
            key = value.strip().lower().replace("-", "_").replace(" ", "_")
            if key in ("in_network", "innetwork", "network", "in"):
                return "in_network"
            if key in ("out_of_network", "outofnetwork", "out_network", "oon", "out"):
                return "out_of_network"
        return value

    @field_validator("setting", mode="before")
    @classmethod
    def _normalise_setting(cls, value: object) -> object:
        """Treat unknown or empty settings as "use the procedure's usual setting"."""
        if isinstance(value, str):
            key = value.strip().lower()
            if key in ("office", "clinic", "doctor's office"):
                return "office"
            if key in ("facility", "hospital", "outpatient facility", "outpatient"):
                return "facility"
            return None
        return value


def _rule(row: PlanBenefit | None, benefit_name: str, tier: str) -> BenefitRule:
    if row is None:
        return BenefitRule(
            benefit_name, tier, None, None, False, False, "Not listed in this plan's filing"
        )
    return BenefitRule(
        benefit_name=row.benefit_name,
        network_tier=row.network_tier,
        copay=row.copay,
        coinsurance=row.coinsurance,
        after_deductible=row.after_deductible,
        is_covered=row.is_covered,
        display_text=row.display_text,
    )


#: Price tables by the name members can look up, not our internal key.
_PRICE_SOURCES = {
    "cms_pfs_rvu": "CMS Physician Fee Schedule",
    "cms_clfs": "CMS Clinical Laboratory Fee Schedule",
}


def _price_source(price: ProcedurePrice) -> str:
    return _PRICE_SOURCES.get(price.source, price.source)


def _money(value: Decimal) -> str:
    return f"${value:,.2f}"


def _settlement_view(result: Settlement) -> dict[str, Any]:
    return {
        "price_used": _money(result.price_used),
        "you_pay": _money(result.member_pays),
        "plan_pays": _money(result.plan_pays),
        "goes_to_deductible": _money(result.applied_to_deductible),
        "steps": result.steps,
    }


def _series_estimate(
    price: Decimal,
    rule: BenefitRule,
    left: Accumulators,
    quantity: int,
) -> dict[str, Any]:
    """Simulate repeated services without changing stored balances."""
    total_member = Decimal("0.00")
    total_plan = Decimal("0.00")
    total_deductible = Decimal("0.00")

    for _ in range(quantity):
        result = settle(price, rule, left)
        total_member += result.member_pays
        total_plan += result.plan_pays
        total_deductible += result.applied_to_deductible
        left = Accumulators(
            deductible_left=max(
                Decimal("0.00"),
                left.deductible_left - result.applied_to_deductible,
            ),
            oop_left=max(
                Decimal("0.00"),
                left.oop_left - result.member_pays,
            ),
        )

    return {
        "quantity": quantity,
        "total_member_pays": _money(total_member),
        "total_plan_pays": _money(total_plan),
        "total_applied_to_deductible": _money(total_deductible),
        "deductible_left_after": _money(left.deductible_left),
        "out_of_pocket_left_after": _money(left.oop_left),
    }


def estimate_cost(ctx: ToolContext, args: EstimateArgs) -> ToolResult:
    """Estimate the member's share for one procedure."""
    if ctx.member is None:
        return ToolResult(ok=False, error="This is only available to members.")

    codes = match_procedures(args.procedure)
    if not codes:
        return ToolResult(
            ok=False,
            error=(
                "I don't have a price for that service. I can estimate common services such as "
                "an MRI, X-ray, office visit, blood test, physical therapy or an ER visit."
            ),
        )
    code = codes[0]
    mapping = code_benefits()[code]
    setting = args.setting or mapping.place_of_service

    prices = ctx.db.scalars(select(ProcedurePrice).where(ProcedurePrice.hcpcs_code == code)).all()
    price = next(
        (p for p in prices if p.place_of_service == setting), prices[0] if prices else None
    )
    if price is None:
        return ToolResult(ok=False, error="I don't have a benchmark price for that service.")

    try:
        plan, _, _, left = load_balance(ctx, ctx.member)
    except LookupError:
        return ToolResult(
            ok=False,
            error=(
                "A personalized estimate is unavailable because "
                "the member's plan or current plan-year balance is missing."
            ),
        )
    row = ctx.db.scalar(
        select(PlanBenefit).where(
            PlanBenefit.plan_id == plan.plan_id,
            PlanBenefit.benefit_name == mapping.benefit_name,
            PlanBenefit.network_tier == args.network,
        )
    )
    rule = _rule(row, mapping.benefit_name, args.network)

    if args.network == "out_of_network" and rule.is_covered and rule.coinsurance == 1:
        from app.rag.answer import documented_network_exclusion

        try:
            excluded = documented_network_exclusion(plan.plan_id, rule.benefit_name)
        except (ImportError, FileNotFoundError):
            excluded = False
        if excluded:
            return ToolResult(
                ok=True,
                data={
                    "procedure": mapping.notes or price.description,
                    "procedure_code": code,
                    "network": args.network,
                    "plan_benefit": rule.benefit_name,
                    "covered": False,
                    "plan_rule": "Not covered in the plan's Summary of Benefits and Coverage",
                    "estimate": None,
                    "coverage_source": "Member plan Summary of Benefits and Coverage",
                    "filing_discrepancy": (
                        "A filing lists 100% member coinsurance; the plan document "
                        "explicitly lists the same benefit as not covered in this network."
                    ),
                    "out_of_network_note": (
                        "The member is responsible for the provider's bill for this excluded "
                        "benefit. The provider can charge above the benchmark allowed amount."
                    ),
                },
            )

    low = settle(price.avg_allowed, rule, left)
    data: dict[str, Any] = {
        "procedure": mapping.notes or price.description,
        "procedure_code": code,
        "setting": price.place_of_service,
        "network": args.network,
        "plan": plan.name,
        "plan_benefit": mapping.benefit_name,
        "plan_rule": rule.display_text,
        "after_deductible": rule.after_deductible,
        "coinsurance_fraction": (str(rule.coinsurance) if rule.coinsurance is not None else None),
        "covered": rule.is_covered,
        "deductible_left_before": _money(left.deductible_left),
        "out_of_pocket_left_before": _money(left.oop_left),
        "estimate": _settlement_view(low),
        "price_basis": f"Medicare average allowed amount, {_price_source(price)}, {price.data_year}",
        "price_source_url": price.source_url,
        "prior_authorization_commonly_required": mapping.pa_commonly_required,
        "authorization_note": (
            "A general procedure flag is not confirmation of this plan's "
            "authorization requirements."
        ),
        "disclaimer": DISCLAIMER,
    }
    if args.quantity > 1:
        if args.network == "in_network" and rule.is_covered and rule.kind != "unpriced":
            data["multiple_service_estimate"] = _series_estimate(
                price.avg_allowed, rule, left, args.quantity
            )
            data["quantity_assumption"] = (
                "Each requested service is assumed to use one benchmark "
                "billing unit. A visit can contain multiple billing units, "
                "especially timed therapy. The actual total may differ."
            )
        else:
            data["quantity_note"] = (
                "A reliable combined estimate is unavailable for this "
                "coverage or network arrangement."
            )

    if price.avg_submitted_charge is not None:
        high = settle(price.avg_submitted_charge, rule, left)
        data["high_estimate"] = _settlement_view(high)
        data["range"] = f"{_money(low.member_pays)} to {_money(high.member_pays)}"
    else:
        data["range_note"] = (
            "A single benchmark estimate: CMS's average submitted charge is not available, "
            "so no high estimate is shown."
        )
    if args.network == "out_of_network":
        data["out_of_network_note"] = (
            "Out-of-network providers can bill more than the benchmark, "
            "and the difference may be yours to pay."
        )
    if len(codes) > 1:
        data["other_matches"] = [code_benefits()[c].notes or c for c in codes[1:3]]
    return ToolResult(ok=True, data=data)


register(
    Tool(
        name="estimate_cost",
        description=(
            "Estimate what a named procedure will cost the member, from their plan's rule, "
            "their remaining deductible and a Medicare benchmark price. Does all the arithmetic."
        ),
        args_model=EstimateArgs,
        roles=frozenset({"member"}),
        handler=estimate_cost,
    )
)
