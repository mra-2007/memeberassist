"""Search real NPI providers with simulated network membership."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select

from app.db.models import Provider
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register

SPECIALTY_ALIASES = {
    "cardiologist": "Cardiovascular Disease",
    "cardiology": "Cardiovascular Disease",
    "heart doctor": "Cardiovascular Disease",
    "orthopedic surgeon": "Orthopaedic Surgery",
    "orthopedic surgery": "Orthopaedic Surgery",
    "orthopedics": "Orthopaedic Surgery",
    "orthopaedics": "Orthopaedic Surgery",
    "dermatologist": "Dermatology",
    "radiologist": "Radiology",
    "neurologist": "Neurology",
    "family doctor": "Family Medicine",
    "primary care": "Family Medicine",
}


class FindProviderArgs(BaseModel):
    """Validated provider search arguments."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    specialty: str = Field(
        min_length=2,
        max_length=160,
        description="Medical specialty, for example cardiologist.",
    )
    city: str = Field(
        min_length=2,
        max_length=80,
        description="City name, for example Dallas.",
    )
    in_network_only: bool = Field(
        default=True,
        strict=True,
        description="Return only simulated in-network providers.",
    )


def find_provider(
    ctx: ToolContext,
    args: FindProviderArgs,
) -> ToolResult:
    """Return up to five matching providers from the database."""

    if ctx.member is None:
        return ToolResult(
            ok=False,
            error="This is only available to members.",
        )

    specialty = SPECIALTY_ALIASES.get(
        args.specialty.casefold(),
        args.specialty,
    ).lower()

    query = select(Provider).where(
        func.lower(Provider.city) == args.city.lower(),
        or_(
            func.lower(Provider.specialty_group) == specialty,
            func.lower(Provider.specialty) == specialty,
        ),
    )

    if args.in_network_only:
        query = query.where(Provider.in_network.is_(True))

    rows = ctx.db.scalars(
        query.order_by(
            Provider.in_network.desc(),
            Provider.name,
            Provider.npi,
        ).limit(5)
    ).all()

    return ToolResult(
        ok=True,
        data={
            "providers": [
                {
                    "name": row.name,
                    "specialty": row.specialty,
                    "city": row.city,
                    "phone": row.phone,
                    "in_network": row.in_network,
                }
                for row in rows
            ],
            "count": len(rows),
            "source": "CMS NPI Registry",
            "network_membership_simulated": True,
            "notice": (
                "Provider details come from the NPI Registry. "
                "Network membership is simulated for this demo. "
                "Confirm actual coverage with your insurer."
            ),
        },
    )


register(
    Tool(
        name="find_provider",
        description=(
            "Find up to five doctors by specialty and city, "
            "optionally limited to simulated in-network providers. "
            "Use this when a member asks to find a doctor. "
            "Explain that network membership is simulated."
        ),
        args_model=FindProviderArgs,
        roles=frozenset({"member"}),
        handler=find_provider,
    )
)
