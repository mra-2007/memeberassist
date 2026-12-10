"""Verified reference tables shared by the tools.

These are the Phase 1 mapping files, every row of which was checked against a
public source (`manage.py verify-mappings`): plain-language procedure names to
HCPCS codes, HCPCS codes to the benefit category a plan prices, and ICD-10-CM
codes to their official titles. Loaded once and cached.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import lru_cache

from app.config import DATA_DIR

MAPPINGS_DIR = DATA_DIR / "mappings"


@dataclass(frozen=True)
class CodeBenefit:
    """How one procedure code is priced by a plan.

    Attributes:
        hcpcs_code: The procedure code.
        benefit_name: The plan benefit category that prices it.
        place_of_service: Default setting, ``office`` or ``facility``.
        pa_commonly_required: True when prior authorization is commonly required.
        notes: Plain description of the procedure.
    """

    hcpcs_code: str
    benefit_name: str
    place_of_service: str
    pa_commonly_required: bool
    notes: str


@lru_cache(maxsize=1)
def code_benefits() -> dict[str, CodeBenefit]:
    """HCPCS code -> benefit category, default setting and PA flag."""
    with (MAPPINGS_DIR / "code_to_benefit.csv").open(newline="", encoding="utf-8") as handle:
        return {
            row["hcpcs_code"]: CodeBenefit(
                hcpcs_code=row["hcpcs_code"],
                benefit_name=row["benefit_name"],
                place_of_service=row["place_of_service"] or "office",
                pa_commonly_required=row.get("pa_commonly_required", "").strip().lower() == "true",
                notes=row.get("notes", "") or "",
            )
            for row in csv.DictReader(handle)
        }


@lru_cache(maxsize=1)
def procedure_synonyms() -> tuple[tuple[str, str], ...]:
    """(phrase, HCPCS code) pairs, longest phrase first."""
    with (MAPPINGS_DIR / "procedure_synonyms.csv").open(newline="", encoding="utf-8") as handle:
        pairs = [
            (row["phrase"].strip().lower(), row["hcpcs_code"]) for row in csv.DictReader(handle)
        ]
    return tuple(sorted(pairs, key=lambda pair: -len(pair[0])))


@lru_cache(maxsize=1)
def icd10_titles() -> dict[str, str]:
    """ICD-10-CM code -> verified official title."""
    with (MAPPINGS_DIR / "snomed_to_icd10.csv").open(newline="", encoding="utf-8") as handle:
        return {
            row["icd10_code"]: row["verified_title"]
            for row in csv.DictReader(handle)
            if row.get("verified_title")
        }


def match_procedures(text: str) -> list[str]:
    """HCPCS codes of every known procedure named in a text, best match first.

    A phrase matches as a whole word or as the start of one, so "physio"
    matches "physiotherapy" and "mri" matches "MRIs". Longer phrases win and a
    code is returned once.
    """
    lowered = text.lower()
    codes: list[str] = []
    for code in re.findall(r"\b\d{5}\b", lowered):
        if code in code_benefits() and code not in codes:
            codes.append(code)
    consumed: list[tuple[int, int]] = []
    for phrase, code in procedure_synonyms():
        for match in re.finditer(rf"(?<!\w){re.escape(phrase)}\w*", lowered):
            if any(match.start() < end and match.end() > start for start, end in consumed):
                continue
            consumed.append((match.start(), match.end()))
            if code not in codes:
                codes.append(code)
    return codes
