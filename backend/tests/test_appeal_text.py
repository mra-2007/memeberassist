"""Appeal letters without a database: layout, letter review, citations and plain text."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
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
    "This denial rests on a procedural requirement about timing, not on the substance of the "
    "care I received. It does not state that the service is excluded from my plan's coverage, "
    "nor does it question the clinical judgment of <PROVIDER_1>. A denial of this kind can therefore be resolved by reviewing the service on "
    "its merits rather than on when the paperwork arrived.\n\n"
    "My plan's Summary of Benefits and Coverage lists diagnostic imaging as a covered service "
    "that requires preauthorization, which confirms that the service falls within my benefits "
    "[S1]. The federal Uniform Glossary describes preauthorization as a decision the plan makes "
    "about a service before it is provided, separate from whether the service is covered [S2]. "
    "The internal appeals process exists so that the plan can take a full and fair second look "
    "at decisions of this kind [S3], and a retroactive review is the natural way to do so here."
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
    "markdown": "- The denial is procedural.",
    "restates_request": "I ask the plan to reverse the denial.",
    "denial_code": "The denial was issued under code PA_MISSING.",
    "member_id": "My member ID is <MEMBER_ID_1>.",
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
    body = GOOD_BODY.replace("My plan's Summary", BAD[name] + " My plan's Summary", 1)
    if name == "markdown":
        body = GOOD_BODY.replace("My plan's Summary", "\n" + BAD[name] + "\nMy plan's Summary", 1)
    assert review_body(body), f"{name} was not caught"


def test_review_needs_first_person_and_a_letter_shape() -> None:
    third = GOOD_BODY.replace("I ", "The member ").replace("my ", "their ")
    assert "not_first_person" in {p for p, _ in review_body(third)}
    assert "shape" in {p for p, _ in review_body("My claim <CLAIM_1> was denied [S1].")}
    three = GOOD_BODY + "\n\nMy plan documents describe the appeals process [S3]."
    assert "shape" in {p for p, _ in review_body(three)}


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

    bad = GOOD_BODY.replace("My plan's Summary", BAD["provider_prepared"] + " My plan's Summary")
    model = Drafts(bad, GOOD_BODY)
    monkeypatch.setattr(llm_router, "complete", model)
    body, _ = appeals.draft_body(_parts())
    assert body == GOOD_BODY
    assert len(model.calls) == 2 and "rejected" in model.calls[1][-1].content


def test_two_rejected_drafts_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.gateway import llm_router

    bad = GOOD_BODY.replace("My plan's Summary", "The member received the MRI. My plan's Summary")
    monkeypatch.setattr(llm_router, "complete", Drafts(bad, bad, bad))
    with pytest.raises(AppealError):
        appeals.draft_body(_parts())


def test_hitting_the_token_limit_is_retried_once_with_a_shorter_instruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.gateway import llm_router

    calls: list[list[Any]] = []

    def answers(messages: list[Any], **_: Any) -> Any:
        calls.append(list(messages))
        if len(calls) == 1:
            raise llm_router.LlmError(
                "groq",
                "openai/gpt-oss-120b hit the 2000-token limit before writing any reply",
                retryable=True,
            )
        return llm_router.Completion(text=GOOD_BODY, provider="stub", model="stub", latency_ms=1)

    monkeypatch.setattr(llm_router, "complete", answers)
    body, _ = appeals.draft_body(_parts())
    assert body == GOOD_BODY
    assert len(calls) == 2
    assert "140 to 180 words" in calls[1][-1].content


def test_a_non_length_router_failure_is_not_retried_as_a_shorten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.gateway import llm_router

    def fails(messages: list[Any], **_: Any) -> Any:
        raise llm_router.LlmError("groq", "no provider in the chain could answer", retryable=False)

    monkeypatch.setattr(llm_router, "complete", fails)
    with pytest.raises(AppealError, match="unavailable"):
        appeals.draft_body(_parts())


def test_an_uncited_claim_about_what_the_plan_allows_is_caught() -> None:
    # From a live letter: a reasonable-sounding rule that no cited passage states.
    sentence = (
        "Because the plan's documents allow a retroactive review of a service when the "
        "procedural requirement was unmet, the claim should be reconsidered on its merits."
    )
    body = GOOD_BODY.replace("My plan's Summary", sentence + " My plan's Summary", 1)
    assert "uncited_plan_claim" in {p for p, _ in review_body(body)}
    cited = GOOD_BODY.replace("My plan's Summary", sentence[:-1] + " [S3]. My plan's Summary", 1)
    assert "uncited_plan_claim" not in {p for p, _ in review_body(cited)}


def test_curly_quotes_dashes_and_spaced_percent_become_ascii() -> None:
    text = f"{chr(0x201C)}a {chr(0x2026)} b{chr(0x201D)} {chr(0x2014)} 40{chr(0x202F)}% plan{chr(0x2019)}s"
    assert plain(text) == '"a ... b" - 40% plan\'s'


def _claim(code: str, hcpcs: str = "73721") -> Any:
    return SimpleNamespace(
        claim_id="CLM-4521", denial_code=code, hcpcs_code=hcpcs,
        service_date=dt.date(2026, 10, 4),
    )  # fmt: skip


def test_the_server_writes_the_opening_and_the_request() -> None:
    provider = SimpleNamespace(name="Natalia Cabrera Almonte, MD")
    opening = appeals.opening_paragraph(_claim("PA_MISSING"), provider)  # type: ignore[arg-type]
    assert opening == (
        "I am writing to request an internal appeal of the denial of claim CLM-4521 for the MRI "
        "of a lower-extremity joint without contrast (procedure code 73721) that I received from "
        "Natalia Cabrera Almonte, MD on October 4, 2026. The claim was denied because no prior "
        "authorization was on file by the date of service."
    )
    for code in appeals.APPEALABLE:
        request = appeals.request_paragraph(_claim(code))  # type: ignore[arg-type]
        assert request.startswith("I therefore ask the plan to ") and appeals.IF_UPHELD in request
        assert review_body(opening) and "  " not in request
