"""Plan-record lookup: the member's exact cost-sharing rule for one service.

Answers "is an MRI covered, and what do I pay?" from the member's own plan
filing in PostgreSQL (``plans`` and ``plan_benefits``, loaded from the CMS
Marketplace PUFs) instead of from document search alone. The service is
matched to the plan's benefit category with the verified mapping files
(``procedure_synonyms.csv`` and ``code_to_benefit.csv``); when no procedure
phrase matches, the words are compared with the plan's own category names
(a plain lookup, not AI).

The member comes only from the verified session (``ctx.member``). The tool has
no argument that could name another member or plan. No amount is calculated
here: the rule is reported as filed, and the cost-sharing type is named by
``app/services/cost_sharing.BenefitRule``, the same class the estimator uses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.db.models import Member, Plan, PlanBenefit
from app.gateway.tool_registry import Source, Tool, ToolContext, ToolResult, register
from app.services.cost_sharing import BenefitRule
from app.tools.reference import code_benefits, match_procedures

NETWORK_TIERS = ("in_network", "out_of_network")

#: The SBC's own wording for a priced row, e.g. "For Imaging (CT/PET scans, MRIs) you pay:".
_BENEFIT_ROW = "for {benefit} you pay"

#: Words that say nothing about which benefit is meant.
_FILLER = frozenset(
    {"a", "an", "and", "the", "my", "of", "for", "to", "in", "on", "or", "is", "get", "getting",
     "service", "services", "cost", "costs", "covered", "coverage", "plan", "benefit"}
)  # fmt: skip

AUTHORIZATION_NOTE = (
    "A general procedure flag is not confirmation of this plan's authorization requirements."
)


class PlanBenefitArgs(BaseModel):
    """Arguments for ``get_plan_benefit``. There is deliberately no member argument."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    service: str = Field(
        min_length=2,
        max_length=120,
        description='the service in plain words or a 5-digit code, e.g. "knee MRI", "urgent care"',
    )
    network: Literal["in_network", "out_of_network"] | None = Field(
        default=None, description='"in_network" or "out_of_network"; omit to get both'
    )

    @field_validator("network", mode="before")
    @classmethod
    def _normalise_network(cls, value: object) -> object:
        """Accept "in-network", "Out of network" or empty, as models send them."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, str):
            key = value.strip().lower().replace("-", "_").replace(" ", "_")
            if key in ("in_network", "innetwork", "in"):
                return "in_network"
            if key in ("out_of_network", "outofnetwork", "out_network", "oon", "out"):
                return "out_of_network"
        return value


@dataclass(frozen=True)
class BenefitMatch:
    """Which plan benefit category a service falls under, and how it was found.

    Attributes:
        benefit_name: The plan's benefit category.
        procedure_code: The HCPCS code, when a procedure phrase or code matched.
        procedure: Plain description of that procedure.
        matched_by: ``procedure_mapping`` or ``benefit_name``.
    """

    benefit_name: str
    procedure_code: str | None
    procedure: str | None
    matched_by: str


class AmbiguousServiceError(LookupError):
    """The service words fit more than one benefit category equally well."""

    def __init__(self, candidates: list[str], *, complete: bool = True) -> None:
        super().__init__(", ".join(candidates))
        self.candidates = candidates
        #: False when more categories tied than are listed.
        self.complete = complete


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER]


def match_benefit(service: str, benefit_names: list[str]) -> BenefitMatch | None:
    """Map a service to one of the plan's benefit categories.

    A known procedure phrase or code wins (verified mapping files). Otherwise
    each category scores one point per service word that starts one of its
    words ("mri" matches "MRIs"); the single best category is returned.

    Raises:
        AmbiguousServiceError: when two or more categories tie for best.
    """
    codes = match_procedures(service)
    if codes:
        mapping = code_benefits()[codes[0]]
        return BenefitMatch(
            mapping.benefit_name, mapping.hcpcs_code, mapping.notes, "procedure_mapping"
        )

    wanted = _words(service)
    if not wanted:
        return None
    scores: dict[str, int] = {}
    for name in benefit_names:
        name_words = re.findall(r"[a-z0-9]+", name.lower())
        score = sum(1 for w in wanted if any(nw.startswith(w) for nw in name_words))
        if score:
            scores[name] = score
    if not scores:
        return None
    best = max(scores.values())
    top = sorted(name for name, score in scores.items() if score == best)
    if len(top) > 1:
        # "Imaging" names "Imaging (CT/PET Scans, MRIs)" outright, not "X-rays and
        # Diagnostic Imaging": a category whose whole short name was said wins a tie.
        named = [n for n in top if set(_words(n.partition("(")[0])) <= set(wanted)]
        if len(named) == 1:
            return BenefitMatch(named[0], None, None, "benefit_name")
        raise AmbiguousServiceError(top[:5], complete=len(top) <= 5)
    return BenefitMatch(top[0], None, None, "benefit_name")


#: Words in a category name that do not say which service it is.
_GENERIC = frozenset(
    {"visit", "visits", "care", "service", "services", "outpatient", "inpatient",
     "professional", "physician", "surgical", "surgery", "health"}
)  # fmt: skip
#: "Ordered by a specialist" says who asked for the service, not which one it is.
_ORDERED_BY = re.compile(
    r"\b(?:order|refer|recommend|prescrib|request)\w* by (?:(?:a|an|my|the|your) )?\w+", re.I
)


def _named_outright(text: str) -> list[str]:
    """Categories whose own name, or an example in its brackets, is in the text.

    "Imaging" and "MRI" both name "Imaging (CT/PET Scans, MRIs)", and "X-ray" names
    "X-rays and Diagnostic Imaging".
    """
    said = {word.rstrip("s") for word in _words(_ORDERED_BY.sub(" ", text))}
    found = []
    for name in dict.fromkeys(benefit.benefit_name for benefit in code_benefits().values()):
        short, _, examples = name.partition("(")
        for label in (*short.split(" and "), *re.split(r"[,/)]", examples)):
            words = {word.rstrip("s") for word in _words(label) if word not in _GENERIC}
            if words and words <= said:
                found.append(name)
                break
    return found


def unasked_benefits(text: str, services: list[str]) -> list[str]:
    """Benefit categories of procedures a text names that no listed service covers."""

    def categories(words: str) -> list[str]:
        return [code_benefits()[code].benefit_name for code in match_procedures(words)]

    covered = {name for service in services for name in categories(service)}
    # A lookup by category name ("imaging") has no procedure phrase: compare its words.
    plain = {word for s in services if not categories(s) for word in _words(s) if len(word) > 3}
    return [
        name
        for name in dict.fromkeys(categories(text) or _named_outright(text))
        if name not in covered
        and not plain.intersection(re.findall(r"[a-z0-9]+", name.lower())) - {"visit", "care"}
    ]


def _percent(fraction: Decimal | None) -> str | None:
    """A stored coinsurance fraction (0.4) shown as the filing states it (40%)."""
    if fraction is None:
        return None
    return f"{fraction * 100:.2f}".rstrip("0").rstrip(".") + "%"


def rule_view(row: PlanBenefit) -> dict[str, Any]:
    """One filed rule as members should read it; the only place filings are interpreted."""
    rule = BenefitRule(
        benefit_name=row.benefit_name,
        network_tier=row.network_tier,
        copay=row.copay,
        coinsurance=row.coinsurance,
        after_deductible=row.after_deductible,
        is_covered=row.is_covered,
        display_text=row.display_text,
    )
    # Some real CMS filings mark a tier "Covered" with 100% coinsurance and no
    # copay -- the plan pays nothing for it either way, out of network there is
    # no negotiated rate to discount the billed charge. That is "not covered"
    # to a member, not "covered at 100%"; report it that way without changing
    # the filed wording itself (still shown in plan_wording and coinsurance).
    no_plan_payment = (
        row.network_tier == "out_of_network"
        and row.is_covered
        and row.coinsurance is not None
        and row.coinsurance >= 1
        and not row.copay
    )
    view = {
        "network": row.network_tier,
        "covered": False if no_plan_payment else row.is_covered,
        "plan_wording": row.display_text,
        "cost_sharing_type": "not_covered" if no_plan_payment else rule.kind,
        "copay": f"${row.copay:,.2f}" if row.copay is not None else None,
        "coinsurance": _percent(row.coinsurance),
        "after_deductible": row.after_deductible,
    }
    if no_plan_payment:
        view["note"] = (
            "100% coinsurance with no copay: the plan pays nothing for this service in this "
            "network tier. Report it as not covered, not as covered with 100% coinsurance."
        )
    return view


def _citation(plan_id: str, benefit_name: str) -> Source | None:
    """The member's own SBC chunk that prices this benefit row, if it is indexed.

    Looked up by the exact filed benefit name against the plan's own Summary
    of Benefits and Coverage; the SBC's uniform template prices each benefit
    under that same name, so this is a plain text match, not a search. A
    missing or unbuilt index degrades to no citation rather than failing the
    tool, since the DB row above is already the authoritative answer.
    """
    try:
        from app.rag.retrieve import plan_passages
    except Exception:  # pragma: no cover - heavy deps unavailable
        return None
    needle = benefit_name.lower()
    row = _BENEFIT_ROW.format(benefit=benefit_name).lower()
    try:
        chunks = [hit.chunk for hit in plan_passages(plan_id) if hit.chunk.doc_type == "sbc"]
    except Exception:
        return None
    best = next((c for c in chunks if row in c.text.lower()), None) or next(
        (c for c in chunks if needle in c.text.lower()), None
    )
    if best is None:
        return None
    return Source(
        label="S1", title=best.title, section=best.section, page=best.page,
        url=best.source_url, doc_id=best.doc_id, text=best.text,
    )  # fmt: skip


def lookup_plan_benefit(
    ctx: ToolContext, member: Member, service: str, network: str | None = None
) -> ToolResult:
    """The member's plan rule for one service, as a tool result.

    Shared with ``before_visit`` so both tools read the plan the same way.
    ``member`` must be the session's member; callers never pass anything else.
    """
    plan = ctx.db.get(Plan, member.plan_id)
    if plan is None:
        return ToolResult(ok=False, error="Your plan record is not available right now.")
    rows = ctx.db.scalars(select(PlanBenefit).where(PlanBenefit.plan_id == plan.plan_id)).all()
    names = sorted({row.benefit_name for row in rows})
    try:
        match = match_benefit(service, names)
    except AmbiguousServiceError as error:
        tied = [rule_view(r) for r in rows if r.benefit_name in error.candidates]
        if tied and not any(rule["covered"] for rule in tied) and error.complete:
            # Every category it could mean is excluded, so the answer is settled.
            by_tier = {
                rule["network"]: rule for rule in tied if not network or rule["network"] == network
            }
            return ToolResult(
                ok=True,
                data={
                    "service_asked": service,
                    "plan": plan.name,
                    "plan_benefit": ", ".join(error.candidates),
                    "matched_by": "benefit_name",
                    "rules": [by_tier[tier] for tier in NETWORK_TIERS if tier in by_tier],
                    "source": f"Plan filing ({plan.source})",
                    "source_url": plan.source_url,
                },
            )
        return ToolResult(
            ok=False,
            error=(
                "That service fits more than one benefit in your plan: "
                f"{', '.join(error.candidates)}. Which one do you mean?"
            ),
        )
    if match is None:
        return ToolResult(
            ok=False,
            error="I couldn't match that service to a benefit in your plan's filing.",
        )

    tiers = (network,) if network else NETWORK_TIERS
    found = sorted(
        (r for r in rows if r.benefit_name == match.benefit_name and r.network_tier in tiers),
        key=lambda r: NETWORK_TIERS.index(r.network_tier),
    )
    data: dict[str, Any] = {
        "service_asked": service,
        "plan": plan.name,
        "plan_type": plan.plan_type,
        "metal_level": plan.metal_level,
        "plan_year": plan.year,
        "plan_benefit": match.benefit_name,
        "matched_by": match.matched_by,
        "rules": [rule_view(r) for r in found],
        "plan_deductible": f"${plan.deductible_ind:,.2f}",
        "plan_out_of_pocket_maximum": f"${plan.oop_max_ind:,.2f}",
        "source": f"Plan filing ({plan.source})",
        "source_url": plan.source_url,
    }
    if match.procedure_code:
        mapping = code_benefits()[match.procedure_code]
        data["procedure_code"] = match.procedure_code
        data["procedure"] = match.procedure
        data["prior_authorization_commonly_required"] = mapping.pa_commonly_required
        data["authorization_note"] = AUTHORIZATION_NOTE
    missing = [t for t in tiers if t not in {r.network_tier for r in found}]
    if missing:
        data["not_in_filing"] = [
            f"{t.replace('_', '-')}: not listed in this plan's filing" for t in missing
        ]
    citation = _citation(plan.plan_id, match.benefit_name)
    sources = [citation] if citation else []
    if citation:
        # Mirrors search_plan_documents's own "passages" shape; the gateway
        # relabels both this and the Source above together before the answer
        # call, so the label here is only a placeholder.
        data["passages"] = [
            {
                "label": citation.label,
                "document": citation.title,
                "evidence_scope": "member_plan",
                "section": citation.section,
                "page": citation.page,
                "text": citation.text,
            }
        ]
    return ToolResult(ok=True, data=data, sources=sources)


def get_plan_benefit(ctx: ToolContext, args: PlanBenefitArgs) -> ToolResult:
    """Return the member's copay, coinsurance and deductible rule for one service."""
    if ctx.member is None:
        return ToolResult(ok=False, error="This is only available to members.")
    return lookup_plan_benefit(ctx, ctx.member, args.service, args.network)


register(
    Tool(
        name="get_plan_benefit",
        description=(
            "The member's own plan rule for one service, from their plan's filing: whether it "
            "is covered, the copay or coinsurance, and whether the deductible applies first, "
            "in network and out of network. Use for 'is X covered' and 'what is my copay for X'."
        ),
        args_model=PlanBenefitArgs,
        roles=frozenset({"member"}),
        handler=get_plan_benefit,
    )
)
