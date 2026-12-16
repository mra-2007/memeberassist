"""'Before your visit': one checklist for a planned service.

Chains the tools and services that already exist, in Python, so a member who
asks "I'm getting a knee MRI next week, what should I know?" gets every fact
in one tool result and the language model explains it:

1. **Coverage** — the plan's rule for the service (``plan_benefits``).
2. **Network** — whether the named provider is in network (``providers``
   table; network membership is simulated for the demo and says so).
3. **Cost** — the estimate from ``estimate_cost``, which uses
   ``app/services/cost_sharing.settle``. No arithmetic happens here.
4. **Prior authorization** — the member's own PA requests for that procedure
   (``app/services/pa``) and the general procedure flag.

Who the member is comes only from the verified session. The provider NPI is a
public directory id, not a way to reach anyone's records.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import Provider
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register
from app.services import pa
from app.tools.cost_estimator import EstimateArgs, estimate_cost
from app.tools.plan_benefits import AUTHORIZATION_NOTE, lookup_plan_benefit

NETWORK_SIMULATED_NOTE = (
    "Provider details come from the NPI Registry. Network membership is simulated "
    "for this demo; confirm with the plan before the visit."
)


class BeforeVisitArgs(BaseModel):
    """Arguments for ``before_visit``. There is deliberately no member argument."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    service: str = Field(
        min_length=2,
        max_length=120,
        description='the planned service in plain words or a 5-digit code, e.g. "knee MRI"',
    )
    provider_npi: str | None = Field(
        default=None,
        description="the provider's 10-digit NPI, only if the member gave one",
    )

    @field_validator("provider_npi", mode="before")
    @classmethod
    def _clean_npi(cls, value: object) -> object:
        """Empty means "not given"; otherwise exactly ten digits."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, str):
            digits = re.sub(r"[\s-]", "", value)
            if re.fullmatch(r"\d{10}", digits):
                return digits
            raise ValueError("an NPI is 10 digits")
        return value


def _network_item(ctx: ToolContext, npi: str | None) -> tuple[dict[str, Any], str]:
    """The network check and the tier the estimate should use."""
    if npi is None:
        return (
            {
                "check": "network",
                "status": "not_checked",
                "detail": "No provider was named, so the estimate assumes an in-network provider.",
            },
            "in_network",
        )
    provider = ctx.db.get(Provider, npi)
    if provider is None:
        return (
            {
                "check": "network",
                "status": "unknown",
                "detail": "That NPI is not in the provider directory, so the estimate assumes "
                "an in-network provider.",
            },
            "in_network",
        )
    tier = "in_network" if provider.in_network else "out_of_network"
    return (
        {
            "check": "network",
            "status": tier,
            "provider": provider.name,
            "specialty": provider.specialty,
            "city": provider.city,
            "note": NETWORK_SIMULATED_NOTE,
        },
        tier,
    )


def _coverage_item(coverage: dict[str, Any], tier: str) -> dict[str, Any]:
    rule = next((r for r in coverage.get("rules", []) if r["network"] == tier), None)
    item: dict[str, Any] = {
        "check": "coverage",
        "plan_benefit": coverage["plan_benefit"],
        "network": tier,
    }
    if rule is None:
        item["status"] = "not_in_filing"
        return item
    item["status"] = "covered" if rule["covered"] else "not_covered"
    item.update({k: rule[k] for k in ("plan_wording", "copay", "coinsurance", "after_deductible")})
    return item


def _cost_item(ctx: ToolContext, service: str, tier: str) -> dict[str, Any]:
    result = estimate_cost(
        ctx, EstimateArgs.model_validate({"procedure": service, "network": tier})
    )
    if not result.ok:
        return {"check": "cost", "status": "unavailable", "detail": result.error}
    data = result.data
    estimate = data["estimate"]
    item: dict[str, Any] = {
        "check": "cost",
        "status": "estimated",
        "network": tier,
        "you_pay": estimate["you_pay"],
        "plan_pays": estimate["plan_pays"],
        "goes_to_deductible": estimate["goes_to_deductible"],
        "price_used": estimate["price_used"],
        "deductible_left_before": data["deductible_left_before"],
        "out_of_pocket_left_before": data["out_of_pocket_left_before"],
        "steps": estimate["steps"],
        "price_basis": data["price_basis"],
        "disclaimer": data["disclaimer"],
    }
    for key in ("range", "out_of_network_note"):
        if key in data:
            item[key] = data[key]
    return item


def _authorization_item(ctx: ToolContext, code: str | None, flagged: bool) -> dict[str, Any]:
    if code is None:
        return {
            "check": "prior_authorization",
            "status": "unknown",
            "detail": "The service did not match a specific procedure code, so no "
            "authorization record could be checked.",
        }
    on_file = [p for p in pa.visible_pas(ctx.db, ctx.user) if p.hcpcs_code == code]
    if on_file:
        requests = []
        for request in on_file:
            view = pa.pa_view(request)
            view.pop("member_id", None)
            requests.append(view)
        return {
            "check": "prior_authorization",
            "status": "on_file",
            "requests": requests,
            "commonly_required": flagged,
        }
    return {
        "check": "prior_authorization",
        "status": "commonly_required_none_on_file" if flagged else "not_flagged_none_on_file",
        "procedure_code": code,
        "commonly_required": flagged,
        "authorization_note": AUTHORIZATION_NOTE,
    }


def before_visit(ctx: ToolContext, args: BeforeVisitArgs) -> ToolResult:
    """Coverage, network, cost and prior authorization for one planned service."""
    if ctx.member is None:
        return ToolResult(ok=False, error="This is only available to members.")
    coverage = lookup_plan_benefit(ctx, ctx.member, args.service)
    if not coverage.ok:
        return coverage

    network_item, tier = _network_item(ctx, args.provider_npi)
    code = coverage.data.get("procedure_code")
    checklist = [
        _coverage_item(coverage.data, tier),
        network_item,
        _cost_item(ctx, args.service, tier),
        _authorization_item(
            ctx, code, bool(coverage.data.get("prior_authorization_commonly_required"))
        ),
    ]
    data: dict[str, Any] = {
        "service_asked": args.service,
        "plan": coverage.data["plan"],
        "checklist": checklist,
        "plan_source_url": coverage.data["source_url"],
    }
    if code:
        data["procedure"] = coverage.data.get("procedure")
        data["procedure_code"] = code
    return ToolResult(ok=True, data=data)


register(
    Tool(
        name="before_visit",
        description=(
            "A before-your-visit checklist for one planned service: the plan's coverage rule, "
            "whether the named provider is in network, the member's cost estimate, and prior "
            "authorization status. Use when the member plans or schedules a service and asks "
            "what to know, expect or do before it."
        ),
        args_model=BeforeVisitArgs,
        roles=frozenset({"member"}),
        handler=before_visit,
    )
)
