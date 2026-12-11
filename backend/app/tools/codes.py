"""Code explainer: turn diagnosis and procedure codes into plain language.

Sources, in order: the project's verified mapping tables (checked against NLM
Clinical Tables in Phase 1), then the live NLM Clinical Tables API for a title
and MedlinePlus Connect for a patient-friendly summary. The external calls are
cached and are allowed to fail: a code whose summary cannot be fetched is
returned with its title only, and says so, rather than with invented text.

Only codes are sent to these public APIs — never anything about the member.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from app.external import clinical_tables, medlineplus
from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register
from app.tools.reference import code_benefits, icd10_titles

logger = logging.getLogger(__name__)


class ExplainCodesArgs(BaseModel):
    """Arguments for ``explain_codes``."""

    codes: list[str] = Field(
        min_length=1, max_length=6, description='diagnosis or procedure codes, e.g. ["M17.11"]'
    )


def explain_one(code: str) -> dict[str, Any]:
    """Explain one code from verified tables and public NLM sources; never invented text."""
    value = code.strip().upper()
    kind = clinical_tables.classify_code(value)
    entry: dict[str, Any] = {"code": value, "system": kind}

    if kind == "icd10cm":
        title = icd10_titles().get(value)
        try:
            title = title or clinical_tables.lookup_icd10(value)
            summary = medlineplus.explain_code(value)
        except Exception as error:  # public API unreachable: answer with what is verified
            logger.warning("code lookup failed for %s: %s", value, error)
            summary = None
            entry["note"] = "Plain-language summary unavailable right now."
        if title:
            entry["title"] = title
        if summary:
            entry["plain_language"] = summary.get("summary", "")
            entry["topic"] = summary.get("title", "")
            entry["source_url"] = summary.get("url", "")
            entry["source"] = "MedlinePlus (U.S. National Library of Medicine)"
    else:
        mapping = code_benefits().get(value)
        if mapping:
            entry["title"] = mapping.notes
            entry["plan_benefit_category"] = mapping.benefit_name
        elif kind == "hcpcs_level2":
            try:
                title = clinical_tables.lookup_hcpcs(value)
            except Exception as error:
                logger.warning("HCPCS lookup failed for %s: %s", value, error)
                title = None
            if title:
                entry["title"] = title

    if "title" not in entry:
        entry["title"] = ""
        entry["note"] = "I don't have a verified description for this code."
    return entry


def explain_codes(_: ToolContext, args: ExplainCodesArgs) -> ToolResult:
    """Explain each code in plain language."""
    return ToolResult(ok=True, data={"codes": [explain_one(code) for code in args.codes]})


register(
    Tool(
        name="explain_codes",
        description="Explain diagnosis (ICD-10) or procedure codes in plain language.",
        args_model=ExplainCodesArgs,
        roles=frozenset({"member", "agent", "provider"}),
        handler=explain_codes,
    )
)
