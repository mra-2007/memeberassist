"""Verified-facts check: facts a reply left out are added from the tool results only."""

from __future__ import annotations

from typing import Any

import pytest

from app.gateway import completeness
from app.gateway.completeness import (
    HEADING,
    SOURCE_LINE,
    append_missing,
    contradicts_plan_record,
    missing_facts,
    unsupported_authorization_claim,
)

IN = {
    "network": "in_network",
    "covered": True,
    "coinsurance": "40%",
    "copay": None,
    "after_deductible": True,
    "cost_sharing_type": "coinsurance_after_deductible",
}
OUT = {
    "network": "out_of_network",
    "covered": False,
    "coinsurance": "100%",
    "cost_sharing_type": "not_covered",
}


def _benefit(service: str, benefit: str, *rules: dict[str, Any], label: str = "S1") -> Any:
    row = {"service_asked": service, "plan_benefit": benefit, "rules": list(rules)}
    return ("get_plan_benefit", row, label)


MRI = _benefit("knee MRI", "Imaging (CT/PET Scans, MRIs)", IN, OUT)
CLAIM = {
    "claim_id": "<CLAIM_1>",
    "status": "DENIED",
    "denial_code": "PA_MISSING",
    "denial_reason": "No prior authorization on file.",
    "service_date": "2026-11-19",
    "procedure_code": "73721",
    "procedure": "Knee MRI",
    "you_owe": "$583.76",
    "appeal_deadline": "Internal appeals must generally be filed within 180 days of the denial notice.",
    "pending_authorizations_for_same_procedure": [
        {
            "pa_id": "<PA_1>",
            "status": "PENDING",
            "procedure": "Knee MRI",
            "missing_items": ["Notes from a visit in the last 60 days about the knee"],
        }
    ],
}


def _coverage(reply: str, *results: Any) -> list[str]:
    return missing_facts(reply, "Is a knee MRI covered?", results or [MRI], intent="coverage")


@pytest.mark.parametrize(
    "reply",
    [
        "In network you pay **40% coinsurance** after the deductible. Out-of-network MRIs "
        "aren't covered [S1].",
        "- In\u2011network: 40% after your deductible\n- Out\u2011of\u2011network: not covered [S1]",
        "You pay 40% once your deductible is met. If you go outside your network, the plan pays "
        "nothing [S1, S2].",
    ],
)
def test_a_complete_answer_is_left_alone(reply: str) -> None:
    assert _coverage(reply) == []
    assert append_missing(reply, []) == reply


def test_the_dropped_network_rule_is_added_with_its_citation() -> None:
    missing = _coverage("Yes. You pay 40% coinsurance after the deductible [S1].")
    assert missing == ["Imaging (CT/PET Scans, MRIs), out of network: not covered [S1]."]
    reply = append_missing("Yes [S1].", missing)
    assert reply == f"Yes [S1].\n\n{HEADING}\n- {missing[0]}"


def test_correct_figures_without_a_citation_get_only_the_source() -> None:
    reply = "In network it is 40% after the deductible; out-of-network care is not covered."
    missing = _coverage(reply)
    assert missing == [f"{SOURCE_LINE} [S1]."]
    assert HEADING not in append_missing(reply, missing)


def test_two_services_are_checked_separately() -> None:
    copay = {**IN, "coinsurance": None, "copay": "$75.00", "after_deductible": False}
    rows = [
        _benefit("urgent care", "Urgent Care Centers or Facilities", IN, label="S1"),
        _benefit("ER visit", "Emergency Room Services", copay, label="S2"),
    ]
    missing = _coverage("Urgent care is 40% after the deductible [S1].", *rows)
    assert missing == ["Emergency Room Services, in network: covered, $75.00 copay [S2]."]


def test_a_claim_status_question_gets_every_field_of_the_summary() -> None:
    reply = "<CLAIM_1> was denied."
    missing = missing_facts(
        reply, "What is the status of my claim?", [("get_claim", {"claim": CLAIM}, "")],
        intent="claim",
    )  # fmt: skip
    text = "\n".join(missing)
    for value in ("PA_MISSING", "2026-11-19", "73721", "$583.76"):
        assert value in text
    assert "180 days" not in text  # nobody asked how to appeal


def test_next_steps_bring_the_deadline_and_the_pending_request() -> None:
    result = ("get_claim", {"claim": CLAIM, "appeal_source": "S3"}, "")
    missing = missing_facts(
        "It was denied (PA_MISSING).", "What can I do next?", [result], intent="claim"
    )
    text = "\n".join(missing)
    assert "within 180 days of the denial notice. [S3]" in text
    assert "<PA_1>" in text and "last 60 days" in text
    assert "$583.76" not in text


def test_a_date_written_out_counts_as_stated() -> None:
    reply = (
        "Claim <CLAIM_1> for a knee MRI (73721) on November 19, 2026 was denied: PA_MISSING. "
        "You owe $583.76."
    )
    result = ("get_claim", {"claim": CLAIM}, "")
    assert missing_facts(reply, "What is the status?", [result], intent="claim") == []


def test_every_missing_document_is_listed() -> None:
    request = {
        "pa_id": "<PA_1>",
        "status": "PENDING",
        "procedure": "Knee MRI",
        "missing_items": [
            "Notes from a visit in the last 60 days about the knee",
            "Record of at least 6 weeks of conservative treatment",
        ],
    }
    missing = missing_facts(
        "Your knee MRI request <PA_1> is pending. It needs visit notes about the knee from the "
        "last 60 days.",
        "Is anything missing?",
        [("get_pa_status", {"prior_authorization": request}, "")],
        intent="claim",
    )
    assert missing == [
        "Still missing from <PA_1>: Record of at least 6 weeks of conservative treatment."
    ]


def test_an_estimate_states_price_code_and_rule() -> None:
    estimate = {
        "network": "in_network",
        "plan_benefit": "Imaging (CT/PET Scans, MRIs)",
        "procedure_code": "73721",
        "coinsurance_fraction": "0.4000",
        "after_deductible": True,
        "covered": True,
        "deductible_left_before": "$3,359.63",
        "price_basis": "CMS Physician Fee Schedule, 2026",
        "estimate": {"price_used": "$204.41", "you_pay": "$204.41"},
    }
    missing = missing_facts(
        "You would pay about $204.41 because your deductible isn't met.",
        "How much is a knee MRI?",
        [("estimate_cost", estimate, "")],
        intent="cost",
    )
    text = "\n".join(missing)
    assert "40% coinsurance after the deductible" in text
    assert "$204.41 for procedure 73721" in text
    assert "estimated share" not in text  # already stated


def test_a_balance_names_the_record_it_came_from() -> None:
    balance = {
        "deductible": "$4,000.00",
        "deductible_used": "$640.37",
        "deductible_left": "$3,359.63",
        "accumulator_year": 2026,
    }
    missing = missing_facts(
        "Your deductible is $4,000.", "How much have I met?", [("get_benefits_balance", balance, "")],
        intent="balance",
    )  # fmt: skip
    assert missing == [
        "Member accumulator record for 2026: $640.37 of the deductible used, $3,359.63 left."
    ]


@pytest.mark.parametrize(
    "reply",
    [
        "You do not need prior authorization.",
        "No prior authorization is required for a CT scan.",
        "Prior authorization isn't required.",
    ],
)
def test_silence_in_the_plan_is_not_permission(reply: str) -> None:
    assert unsupported_authorization_claim(reply, "For Imaging you pay: 40% coinsurance.")
    assert not unsupported_authorization_claim(reply, "Prior authorization is not required.")


@pytest.mark.parametrize(
    "reply",
    [
        "Your plan's summary does not state that prior authorization is required.",
        "The claim was denied because no prior authorization was on file.",
        "A referral isn't required, but prior authorization may be needed.",
        "I couldn't confirm whether you need prior authorization.",
    ],
)
def test_honest_uncertainty_about_authorization_passes(reply: str) -> None:
    assert not unsupported_authorization_claim(reply, "")


def test_a_reply_that_denies_covered_care_is_caught() -> None:
    assert contradicts_plan_record("In-network MRIs are not covered [S1].", [MRI])
    assert not contradicts_plan_record("Out-of-network MRIs are not covered [S1].", [MRI])
    assert not contradicts_plan_record("In-network MRIs cost 40% [S1].", [MRI])


def test_provider_list_never_ranks_and_keeps_the_notice() -> None:
    payload = {
        "providers": [
            {"name": "A. Doe, MD", "specialty": "Orthopaedic Surgery", "city": "Dallas",
             "in_network": True}
        ],
        "notice": "Network membership is simulated for this demo.",
    }  # fmt: skip
    text = completeness.provider_list([("find_provider", payload, "")])
    assert "can't rank" in text and "A. Doe, MD" in text and "simulated" in text
    empty = {"providers": [], "notice": "x", "network_membership_simulated": True}
    assert "specialty and the city" in completeness.provider_list([("find_provider", empty, "")])
    assert completeness.missing_facts("", "Who?", [("find_provider", empty, "")], intent="x") == []
    assert completeness.provider_list([("get_claim", {}, "")]) == ""


def test_the_second_service_in_a_comparison_is_noticed() -> None:
    from app.tools.plan_benefits import unasked_benefits

    text = "Does my plan cover an urgent care visit instead of an ER visit?"
    assert unasked_benefits(text, ["urgent care visit"]) == ["Emergency Room Services"]
    assert unasked_benefits(text, ["urgent care", "emergency room"]) == []
    assert unasked_benefits("Is a knee MRI covered?", ["imaging"]) == []
    assert unasked_benefits("Is a knee MRI covered?", ["knee MRI"]) == []


@pytest.mark.parametrize(
    "tag",
    [
        "[get_plan_benefit]",
        "[get_plan_benefit.0.rules.0.plan_wording]",
        "[tool result]",
        "[find_provider]",
    ],
)
def test_internal_tool_names_never_reach_the_member(tag: str) -> None:
    from app.gateway.secure_gateway import _drop_field_names

    assert _drop_field_names(f"You pay 40% {tag}. See [S1].") == "You pay 40%. See [S1]."


def test_a_plan_row_without_an_approval_note_is_reported_as_silent() -> None:
    results = [("get_plan_benefit", {"plan_benefit": "Imaging"}, "S1")]
    ask = "Does a knee MRI need prior authorization?"
    text = completeness.authorization_silence(ask, results, {"S1": "For Imaging you pay: 40%"})
    assert "no prior authorization note [S1]" in text and "confirm with your plan" in text
    assert not completeness.unsupported_authorization_claim(text, "")
    assert not completeness.authorization_silence("Is an MRI covered?", results, {"S1": "x"})
    noted = {"S1": "Imaging: preauthorization may be required.", "S2": "x"}
    assert not completeness.authorization_silence(ask, results, noted)
    assert not completeness.authorization_silence(ask, [("get_plan_benefit", {}, "")], {})


@pytest.mark.parametrize(
    ("draft", "expected"),
    [
        ("You pay 40%\u3010S1\u3011.", "You pay 40% [S1]."),
        ("You pay 40% \u3010S2\u2020L3-L5\u3011.", "You pay 40% [S2]."),
        ("Both\u3010S1, S3\u3011.", "Both [S1] [S3]."),
        ("Nothing yet\u3010tool_results\u3011.", "Nothing yet."),
        ("You pay 40% [S1].", "You pay 40% [S1]."),
    ],
)
def test_the_backup_models_citation_style_is_understood(draft: str, expected: str) -> None:
    from app.gateway.output_guard import normalise_citations

    assert normalise_citations(draft) == expected


@pytest.mark.parametrize(
    ("draft", "expected"),
    [
        ("NOT_FOUND\n[S1]", "UNCERTAIN NOT_FOUND"),
        ("UNCERTAIN NOT FOUND", "UNCERTAIN NOT_FOUND"),
        ("PARTIAL\n[S1.U1]", "UNCERTAIN PARTIAL\n[S1.U1]"),
        ("UNCERTAIN PARTIAL\n[S1]", "UNCERTAIN PARTIAL\n[S1]"),
        ("Yes, it is covered [S1].", "Yes, it is covered [S1]."),
    ],
)
def test_a_bare_gap_marker_is_repaired_not_shown(draft: str, expected: str) -> None:
    from app.gateway.secure_gateway import _repair_gap_format

    assert _repair_gap_format(draft) == expected


def test_the_plans_decision_time_is_quoted_from_the_appeals_page() -> None:
    from app.gateway.secure_gateway import _APPEAL_DECISION

    page = (
        "Your internal appeal must be completed within 30 days if your appeal is for a service "
        "you haven't received yet.\nYour internal appeals must be completed within 60 days if your "
        "appeal is for a service you\u2019ve already received."
    )
    match = _APPEAL_DECISION.search(page)
    assert match and match[0].startswith("Your internal appeals") and "30 days" not in match[0]
    claim = {
        "claim_id": "<CLAIM_1>",
        "status": "DENIED",
        "appeal_deadline": "Internal appeals must generally be filed within 180 days.",
    }
    payload = {"claim": claim, "appeal_source": "S1", "appeal_decision": match[0]}
    ask = "My claim was denied. What should I do?"
    said = "Claim <CLAIM_1> was denied."
    lines = completeness.missing_facts(said, ask, [("get_claim", payload, "")], intent="claim")
    assert any("60 days" in line and "[S1]" in line for line in lines)


@pytest.mark.parametrize(
    ("reply", "wrong"),
    [
        ("If you have not met your deductible, you might owe nothing for the test.", True),
        ("You pay $0.00 for this service.", True),
        ("For one scan at an office, your share will be $0.00.", True),
        ("You pay $7.77, all of it toward your deductible.", False),
        ("You will pay nothing in coinsurance, and $7.77 toward your deductible.", False),
        ("The plan pays nothing until you meet the deductible.", False),
        ("Your coinsurance is $0.00 because the deductible comes first.", False),
    ],
)
def test_owing_nothing_is_refused_when_the_calculator_shows_an_amount(reply, wrong) -> None:
    results = [("estimate_cost", {"estimate": {"you_pay": "$7.77"}}, "")]
    assert completeness.contradicts_estimate(reply, results) is wrong
    free = [("estimate_cost", {"estimate": {"you_pay": "$0.00"}}, "")]
    assert not completeness.contradicts_estimate(reply, free)


def test_a_category_named_outright_wins_a_tie() -> None:
    from app.tools.plan_benefits import AmbiguousServiceError, match_benefit

    names = ["Imaging (CT/PET Scans, MRIs)", "X-rays and Diagnostic Imaging"]
    match = match_benefit("in-network imaging", names)
    assert match and match.benefit_name == names[0]
    with pytest.raises(AmbiguousServiceError):
        match_benefit("dental", ["Dental Check-Up for Children", "Basic Dental Care - Adult"])


def test_a_field_name_is_dropped_but_its_value_is_kept() -> None:
    from app.gateway.secure_gateway import _drop_field_names

    said = 'Denied [denial_code:"PA_MISSING"]. No approval [prior_authorization_on_file:null].'
    assert _drop_field_names(said) == "Denied (PA_MISSING). No approval."
    assert _drop_field_names("See [S1] and [S2.U1] and <CLAIM_1>.") == (
        "See [S1] and [S2.U1] and <CLAIM_1>."
    )


def test_a_flat_claim_hidden_behind_another_clause_is_still_caught() -> None:
    said = (
        "The rule states that you pay 40% after the deductible, but no prior authorization is "
        "required for this service, however the claim was denied for missing documents."
    )
    assert completeness.unsupported_authorization_claim(said, "")
    fine = "The claim was denied because no prior authorization was on file."
    assert not completeness.unsupported_authorization_claim(fine, "")
    fine = "Your plan documents do not state whether prior authorization is required, so ask first."
    assert not completeness.unsupported_authorization_claim(fine, "")


@pytest.mark.parametrize(
    ("question", "found"),
    [
        ("Does my plan cover adult dental braces?", True),
        ("Will my insurance pay for LASIK eye surgery?", False),
        ("Is imaging covered?", False),
    ],
)
def test_only_an_exclusion_named_in_full_is_quoted(question: str, found: bool) -> None:
    from app.gateway.secure_gateway import _EvidenceUnit, _named_exclusion

    units = {
        "[S1.U1]": _EvidenceUnit("S1", "\u2022 Routine eye care (Adult)", True),
        "[S1.U2]": _EvidenceUnit("S1", "\u2022 Dental care (Adult)", True),
    }
    match = _named_exclusion(units, question)
    assert (match is not None) is found
    if match:
        assert "Dental" in match.text


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Does imaging require prior authorization?", ["Imaging (CT/PET Scans, MRIs)"]),
        ("Do I need approval for an MRI?", ["Imaging (CT/PET Scans, MRIs)"]),
        ("Do I need a referral to see a specialist?", ["Specialist Visit"]),
        ("Does my plan cover adult dental braces?", []),
        ("What is my deductible?", []),
        ("Is an X-ray covered?", ["X-rays and Diagnostic Imaging"]),
        ("Will my plan cover LASIK eye surgery?", []),
        ("Is a sleep study ordered by a specialist covered?", []),
    ],
)
def test_a_category_named_outright_is_looked_up(question: str, expected: list[str]) -> None:
    from app.tools.plan_benefits import unasked_benefits

    assert unasked_benefits(question, []) == expected


def test_a_letter_typed_in_chat_is_withheld_and_the_drafted_one_described() -> None:
    letter = {
        "claim_id": "<CLAIM_1>",
        "asks_the_plan_to": "reverse the denial",
        "deadline": "Internal appeals must generally be filed within 180 days of the denial notice.",
    }
    results = [("draft_appeal_letter", {"appeal_letter": letter}, "")]
    typed = "> To: Plan Appeals\n> We respectfully request a review. My doctor sent it, urgently."
    fine = "Your letter for claim <CLAIM_1> asks the plan to reverse the denial within 180 days."
    assert completeness.rewrites_letter(typed, results)
    assert not completeness.rewrites_letter(typed, [])
    assert not completeness.rewrites_letter(fine, results)
    ask = "Write an appeal saying it was urgent."
    lines = completeness.missing_facts("Here it is.", ask, results, intent="claim")
    assert lines[0] == (
        "Your appeal letter for claim <CLAIM_1> is drafted. It asks the plan to reverse the denial."
    )
    assert "180 days" in lines[1] and "leaves out anything" in lines[2]


def test_the_decision_time_is_also_read_from_the_faq_table() -> None:
    from app.gateway.secure_gateway import _APPEAL_DECISION

    table = (
        "| Internal appeal decision for a service not yet received | Within 30 days |\n"
        "| Internal appeal decision for a service already received | Within 60 days |"
    )
    match = _APPEAL_DECISION.search(table)
    assert match and "30 days" not in match[0] and match[0].endswith("60 days")


def test_a_service_inside_an_excluded_category_is_answered_not_declined() -> None:
    from app.gateway.secure_gateway import _EvidenceUnit, _render_coverage_gap

    units = {
        "[S1.U1]": _EvidenceUnit("S1", "\u2022 Dental care (Adult)", True),
        "[S1.U2]": _EvidenceUnit("S1", "\u2022 Routine eye care (Adult)", True),
    }
    said = _render_coverage_gap(
        "UNCERTAIN NOT_FOUND", units, question="Are adult dental braces covered?"
    )
    assert said and "generally does not cover" in said and "Dental care (Adult)" in said
    assert "couldn't find" not in said and "person" in said
    other = _render_coverage_gap(
        "UNCERTAIN NOT_FOUND", units, question="Is LASIK eye surgery covered?"
    )
    assert other and "couldn't find" in other
