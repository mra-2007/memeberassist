"""Appeal letters without a database: layout, letter review, citations and plain text."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from app.gateway.vault import Vault
from app.services import appeals
from app.services.appeals import (
    AppealError,
    Citation,
    FilledLetter,
    LetterParts,
    citable,
    ensure_complete,
    format_reference,
    plain,
    render_text,
    review_body,
)

GOOD_BODY = (
    "I am writing to request an internal appeal of the denial of claim <CLAIM_1> for an MRI "
    "of a lower-extremity joint without contrast (procedure code 73721), which I received from "
    "<PROVIDER_1> on October 4, 2026. The claim was denied because no prior authorization was "
    "on file by the date of service.\n\n"
    "The denial concerns a procedural requirement about timing rather than a finding that the "
    "service falls outside my plan's coverage. My plan's documents list diagnostic imaging as a "
    "service that requires preauthorization [S1], and preauthorization is defined as a decision "
    "the plan makes about a service before it is provided [S2]. A retroactive review would allow "
    "the plan to assess this service on its merits, as the appeals process is intended to do "
    "[S3].\n\n"
    "I therefore ask the plan to carry out a retroactive prior authorization review of this "
    "service, reverse the denial, and reprocess the claim under my plan's benefits. If the "
    "denial is upheld, I ask for a written explanation that identifies the specific plan "
    "provision relied on, and for copies of the documents used in the decision."
)

#: The sentences that made the reviewed sample letter wrong, masked as the model sees them.
BAD = {
    "third_person": "The member, <PERSON_1> (Member ID <MEMBER_ID_1>), received an MRI.",
    "third_person_name": "<PERSON_1> received an MRI from <PROVIDER_1> on October 4, 2026.",
    "provider_prepared": (
        "The ordering provider is prepared to submit a retroactive prior-authorization request."
    ),
    "provider_submitted": "<PROVIDER_1> has already submitted the authorization request.",
    "enclosed": (
        "All supporting documentation, including the provider's retroactive authorization "
        "request, is enclosed for your review."
    ),
    "told": "I was told by the office that no authorization was needed.",
    "necessary": "The MRI was medically necessary to diagnose my knee pain.",
    "markdown": "- I ask the plan to reverse the denial.",
}


def _letter() -> FilledLetter:
    return FilledLetter(
        sender_lines=["Jane Doe", "1 Main St", "Austin, TX 78701", "Phone: 512-555-0100"],
        date="December 11, 2026",
        recipient_lines=["Example Health", "Attn: Appeals Department"],
        subject="Re: Request for internal appeal of a denied claim",
        reference_lines=["Member ID: M10234", "Claim number: CLM-4521"],
        paragraphs=["I am writing to appeal [S1].", "Please reprocess the claim."],
        sign_off=["Sincerely,", "", "", "______________________________", "Jane Doe"],
        enclosures=["Copy of the denial notice (Explanation of Benefits) for claim CLM-4521"],
        references=["[S1] Member plan SBC, page 3. https://example.org/sbc.pdf"],
    )


def test_text_letter_has_every_part_in_order() -> None:
    text = render_text(_letter())
    order = ["Jane Doe", "Phone:", "December 11, 2026", "Attn: Appeals Department",
             "Re: Request for internal appeal", "Claim number: CLM-4521",
             "Dear Appeals Department,", "I am writing", "Sincerely,", "_____", "Enclosure:",
             "References:"]  # fmt: skip
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert text.count("\n\n\n") == 1  # only the space left for the signature


@pytest.mark.parametrize("body", ["About <CLAIM_1>.", "To <PLAN_NAME>.", "Dear <MEMBER>."])
def test_letters_with_any_placeholder_left_are_refused(body: str) -> None:
    with pytest.raises(AppealError):
        ensure_complete(body)


def test_complete_letters_pass() -> None:
    ensure_complete("I ask the plan to reprocess claim CLM-4521 [S1].")


def test_a_good_first_person_body_passes_review() -> None:
    assert review_body(GOOD_BODY) == []


@pytest.mark.parametrize("name", sorted(BAD))
def test_review_catches_invented_facts_third_person_and_markdown(name: str) -> None:
    body = GOOD_BODY.replace("I therefore ask", BAD[name] + "\n\nI therefore ask", 1)
    assert review_body(body), f"{name} was not caught"


def test_review_needs_first_person_and_a_letter_shape() -> None:
    third = GOOD_BODY.replace("I ", "The member ").replace("my ", "their ")
    assert "not_first_person" in {p for p, _ in review_body(third)}
    assert "shape" in {p for p, _ in review_body("I appeal claim <CLAIM_1> [S1].")}


def test_only_the_members_plan_and_federal_guidance_are_citable() -> None:
    plan = "47501TX0040002"
    assert citable("sbc_47501TX0040002", plan, plan)
    assert citable("cms_uniform_glossary", "ALL", plan)
    assert citable("hcgov_appeals_internal", "ALL", plan)
    assert not citable("aetna_precertification_lists", "ALL", plan)  # another insurer
    assert not citable("memberassist_member_faq", "ALL", plan)  # this app's own FAQ
    assert not citable("medicare_ncd_220_2_mri", "ALL", plan)  # Medicare-only rule
    assert not citable("sbc_33602TX0461124", "33602TX0461124", plan)  # another plan


def test_lookalike_hyphens_and_spaces_become_plain_ascii() -> None:
    nbh, nbsp = chr(0x2011), chr(0x00A0)
    assert plain(f"2026{nbh}10{nbh}04 prior{nbh}authorization{nbsp}request") == (
        "2026-10-04 prior-authorization request"
    )
    assert plain("MyBlue Health Gold" + chr(0x2120) + " 403") == "MyBlue Health Gold 403"


def test_references_drop_repeated_titles_and_pages_of_web_pages() -> None:
    glossary = {"label": "S1", "title": "Uniform Glossary", "section": "Uniform Glossary",
                "page": 3, "url": "https://www.cms.gov/x/uniform-glossary-final.pdf"}  # fmt: skip
    web = {"label": "S2", "title": "Internal appeals", "section": "Internal appeals",
           "page": 1, "url": "https://www.healthcare.gov/appeal/internal-appeals/"}  # fmt: skip
    assert format_reference(glossary) == (
        "[S1] Uniform Glossary, page 3. https://www.cms.gov/x/uniform-glossary-final.pdf"
    )
    assert format_reference(web) == (
        "[S2] Internal appeals. https://www.healthcare.gov/appeal/internal-appeals/"
    )


def test_appeal_window_is_only_claimed_when_certain() -> None:
    today = dt.date(2026, 12, 11)
    assert appeals.within_appeal_window(dt.date(2026, 10, 4), today)
    assert not appeals.within_appeal_window(dt.date(2026, 1, 4), today)


def _parts() -> LetterParts:
    vault = Vault()
    for kind, value in [("PERSON", "Jane Doe"), ("MEMBER_ID", "M10234"),
                        ("ADDRESS", "1 Main St"), ("CLAIM", "CLM-4521"), ("PROVIDER", "Dr X")]:  # fmt: skip
        vault.placeholder_for(kind, value)
    citations = [
        Citation(f"S{i}", "Plan SBC", "Imaging", 2, "https://www.cms.gov/a.pdf", "cms_x", "text")
        for i in (1, 2, 3)
    ]
    return LetterParts(vault=vault, facts={"claim": "<CLAIM_1>"}, citations=citations)


class Drafts:
    """Stands in for the router (plumbing only): returns queued drafts, records prompts."""

    def __init__(self, *drafts: str) -> None:
        self.drafts = list(drafts)
        self.calls: list[list[Any]] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        self.calls.append(list(messages))
        return llm_router.Completion(
            text=self.drafts.pop(0), provider="stub", model="stub", latency_ms=1
        )


def test_a_rejected_draft_is_rewritten_once_with_the_problems_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.gateway import llm_router

    bad = GOOD_BODY.replace("I therefore ask", BAD["provider_prepared"] + " I therefore ask")
    model = Drafts(bad, GOOD_BODY)
    monkeypatch.setattr(llm_router, "complete", model)
    body, _ = appeals.draft_body(_parts())
    assert body == GOOD_BODY
    assert len(model.calls) == 2 and "rejected" in model.calls[1][-1].content


def test_two_rejected_drafts_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.gateway import llm_router

    bad = GOOD_BODY.replace("I am writing", "The member is writing")
    monkeypatch.setattr(llm_router, "complete", Drafts(bad, bad))
    with pytest.raises(AppealError):
        appeals.draft_body(_parts())


def test_an_uncited_claim_about_what_the_plan_allows_is_caught() -> None:
    # From a live letter: a reasonable-sounding rule that no cited passage states.
    sentence = (
        "Because the plan's documents allow a retroactive review of a service when the "
        "procedural requirement was unmet, the claim should be reconsidered on its merits."
    )
    body = GOOD_BODY.replace("I therefore ask", sentence + "\n\nI therefore ask", 1)
    assert "uncited_plan_claim" in {p for p, _ in review_body(body)}
    cited = GOOD_BODY.replace("I therefore ask", sentence[:-1] + " [S3].\n\nI therefore ask", 1)
    assert "uncited_plan_claim" not in {p for p, _ in review_body(cited)}


def test_curly_quotes_dashes_and_spaced_percent_become_ascii() -> None:
    text = f"{chr(0x201C)}a {chr(0x2026)} b{chr(0x201D)} {chr(0x2014)} 40{chr(0x202F)}% plan{chr(0x2019)}s"
    assert plain(text) == '"a ... b" - 40% plan\'s'
