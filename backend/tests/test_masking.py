"""Security layer 3: masking and the placeholder vault.

The recall test runs the teammate-written ``eval/pii_cases.yaml`` (100
sentences, 189 identifiers, 10 sentences with none) through the real masker.
Name recognition needs Presidio + spaCy; without them only the pattern and
deny-list layers run, so that test is skipped rather than weakened.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.gateway.masking import DenyList, mask_text, mask_value, ner_backend
from app.gateway.vault import Vault

PII_CASES = Path(__file__).resolve().parents[2] / "eval" / "pii_cases.yaml"


def _cases() -> list[dict]:
    return yaml.safe_load(PII_CASES.read_text(encoding="utf-8"))


@pytest.mark.skipif(ner_backend() != "presidio+spacy", reason="Presidio/spaCy not installed")
def test_every_identifier_in_the_pii_set_is_masked() -> None:
    missed: list[str] = []
    total = 0
    for case in _cases():
        masked = mask_text(case["text"], Vault()).text
        for item in case.get("pii") or []:
            total += 1
            if item["value"] in masked:
                missed.append(f"{case['id']} {item['type']}")
    assert total >= 180
    recall = 1 - len(missed) / total
    assert recall >= 0.98, f"recall {recall:.3f}; missed {missed}"


@pytest.mark.skipif(ner_backend() != "presidio+spacy", reason="Presidio/spaCy not installed")
def test_sentences_without_identifiers_are_left_alone() -> None:
    clean = [c for c in _cases() if not c.get("pii")]
    assert clean
    for case in clean:
        assert mask_text(case["text"], Vault()).text == case["text"], case["id"]


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("my claim CLM-4521 was denied", "CLM-4521"),
        ("the adjusted claim CLM-2923-1", "CLM-2923-1"),
        ("member id M10234 please", "M10234"),
        ("call (214) 555-0147 today", "555-0147"),
        ("mail me at olivia.bennett@example.com", "olivia.bennett@example.com"),
        ("auth PA-889 status?", "PA-889"),
        ("SSN 123-45-6789", "123-45-6789"),
        ("Aadhaar 1234 5678 9012", "1234 5678 9012"),
    ],
)
def test_pattern_identifiers_are_masked_without_ner(text: str, secret: str) -> None:
    assert secret not in mask_text(text, Vault(), include_names=False).text


def test_the_same_value_gets_the_same_placeholder_and_unmasks() -> None:
    vault = Vault()
    first = mask_text("claim CLM-4521", vault).text
    second = mask_text("is clm-4521 paid?", vault).text
    placeholder = first.split()[-1]
    assert placeholder in second
    assert vault.unmask(f"Your claim {placeholder} was paid.") == "Your claim CLM-4521 was paid."


def test_an_adjustment_claim_id_is_one_identifier() -> None:
    vault = Vault()
    masked = mask_text("compare CLM-2923-1 with CLM-2923", vault).text
    assert masked == "compare <CLAIM_1> with <CLAIM_2>"
    assert vault.unmask("<CLAIM_1>") == "CLM-2923-1"


def test_masking_is_idempotent() -> None:
    vault = Vault()
    once = mask_text("I'm Priya Sharma, claim CLM-4521", vault).text
    assert mask_text(once, vault).text == once


def test_deny_list_masks_the_members_own_values() -> None:
    deny = DenyList.build([("PERSON", "Tomás Correa"), ("ADDRESS", "12 Elm Street")])
    masked = mask_text("send it to 12 Elm Street for tomás correa", Vault(), deny_list=deny).text
    assert "Elm Street" not in masked and "orrea" not in masked


def test_tool_results_are_masked_but_keep_service_dates() -> None:
    deny = DenyList.build([("PERSON", "Tomás Correa")])
    result = mask_value(
        {"claim_id": "CLM-4521", "patient": "Tomás Correa", "service_date": "2026-03-02"},
        Vault(),
        deny_list=deny,
    )
    assert "CLM-4521" not in str(result) and "Correa" not in str(result)
    assert result["service_date"] == "2026-03-02"


def test_unknown_placeholders_are_reported() -> None:
    vault = Vault()
    mask_text("claim CLM-4521", vault)
    assert vault.unknown_placeholders("see <CLAIM_1> and <CLAIM_7>") == ["<CLAIM_7>"]
