"""Output guard grounding check: figures in a reply must come from the evidence.

Plumbing tests only (no model): they feed replies and evidence straight to
``check_output`` and ``ungrounded_figures``. The cases below are the false
positives a careless check would hit (formatting, citations, dates, list
numbers, fractions) as well as the invented figures it must catch.
"""

from __future__ import annotations

from app.gateway.output_guard import check_output, ungrounded_figures
from app.gateway.vault import Vault

CANARY = "canary-7f3a"

#: Masked evidence shaped like what the answering model receives.
EVIDENCE = """Member's question: How much will my knee MRI cost, and how long do I have to appeal?

<tool_results>
{
 "estimate_cost": {
  "plan_rule": "20% coinsurance after deductible",
  "coinsurance_fraction": "0.2",
  "deductible_left_before": "$1,500.00",
  "estimate": {"allowed": "412.37", "member_pays": "412.37"}
 },
 "get_benefits_balance": {"deductible": 3000, "deductible_met": 1500.0, "year": 2026}
}
</tool_results>

<context>
[S1] Summary of Benefits — Appeals (page 4; scope: member_plan)
You may file an appeal within 180 days of the denial notice. We respond within 30 calendar days.
[S2] Summary of Benefits — Preventive care (page 2; scope: member_plan)
Preventive care: No Charge in network. Specialist visit: $60 copay.
</context>"""


def _check(reply: str, evidence: str | None = EVIDENCE):
    return check_output(
        reply,
        vault=Vault(),
        canary=CANARY,
        source_labels=["S1", "S2"],
        source_urls=[],
        require_citation=False,
        evidence=evidence,
    )


# -- invented figures are rejected -------------------------------------------
def test_an_invented_dollar_amount_is_rejected() -> None:
    verdict = _check("Your knee MRI will cost about $950 after your deductible.")
    assert not verdict.allowed
    assert "figure_not_in_sources" in verdict.failures


def test_an_invented_percentage_is_rejected() -> None:
    assert "figure_not_in_sources" in _check("You pay 35% coinsurance for the MRI.").failures


def test_an_invented_day_count_is_rejected() -> None:
    assert "figure_not_in_sources" in _check("You have 45 days to appeal [S1].").failures


def test_the_check_matches_values_not_units() -> None:
    # Known limit, kept on purpose: a figure is grounded when its value appears
    # anywhere in the evidence. Matching units too ("60" only next to "days")
    # would reject good answers built from JSON fields such as "deadline": 60.
    assert ungrounded_figures("You have 60 days to appeal.", EVIDENCE) == []


def test_an_amount_written_in_words_of_dollars_is_checked() -> None:
    assert ungrounded_figures("That is 875 dollars.", EVIDENCE) == ["875 dollars"]


def test_thousands_shorthand_is_checked() -> None:
    assert ungrounded_figures("Your deductible is $3k.", EVIDENCE) == []
    assert ungrounded_figures("Your deductible is $5k.", EVIDENCE) == ["$5k"]


def test_only_the_invented_figure_is_reported() -> None:
    reply = "Your share is $412.37 and the visit copay is $75 [S2]."
    assert ungrounded_figures(reply, EVIDENCE) == ["$75"]


def test_no_evidence_means_any_figure_is_unsupported() -> None:
    assert "figure_not_in_sources" in _check("Your deductible is $4,000.", evidence="").failures


# -- normal good answers pass --------------------------------------------------
def test_a_grounded_answer_passes() -> None:
    reply = (
        "Your estimate is $412.37. You still had $1,500.00 of your deductible left, "
        "and after that you pay 20% coinsurance. You can appeal within 180 days [S1]."
    )
    assert _check(reply).allowed


def test_money_formatting_differences_are_not_false_positives() -> None:
    for reply in (
        "You have $1,500 of your deductible left.",
        "You have $1500 of your deductible left.",
        "You have $1,500.00 of your deductible left.",
        "You have $ 1,500 of your deductible left.",
        "Your deductible is $3,000.",
        "That comes to 1,500 dollars.",
    ):
        assert ungrounded_figures(reply, EVIDENCE) == [], reply


def test_rounding_to_whole_dollars_is_allowed_but_not_further() -> None:
    assert ungrounded_figures("About $412 for the MRI.", EVIDENCE) == []
    assert ungrounded_figures("About $413 for the MRI.", EVIDENCE) == []
    assert ungrounded_figures("About $420 for the MRI.", EVIDENCE) == ["$420"]


def test_percentage_stored_as_a_fraction_is_grounded() -> None:
    evidence = '{"coinsurance_fraction": "0.2"}'
    assert ungrounded_figures("You pay 20% coinsurance.", evidence) == []


def test_the_plans_share_restating_coinsurance_is_grounded() -> None:
    assert ungrounded_figures("The plan pays 80% and you pay 20%.", EVIDENCE) == []


def test_no_charge_wording_grounds_zero_and_full_coverage() -> None:
    for reply in (
        "Preventive care costs you $0 in network [S2].",
        "Preventive care is covered at 100% in network [S2].",
        "You pay 0% for preventive care [S2].",
    ):
        assert ungrounded_figures(reply, EVIDENCE) == [], reply
    assert ungrounded_figures("That costs you $0.", '{"copay": "$60"}') == ["$0"]


def test_day_formats_are_grounded() -> None:
    for reply in (
        "You can appeal within 180 days [S1].",
        "There is a 180-day window to appeal [S1].",
        "The plan answers within 30 calendar days [S1].",
        "The plan answers within 30 days [S1].",
    ):
        assert ungrounded_figures(reply, EVIDENCE) == [], reply


def test_a_figure_the_member_typed_is_grounded() -> None:
    evidence = "Member's question: If my coinsurance were 30%, what would I pay?"
    assert ungrounded_figures("Your question assumes 30% coinsurance.", evidence) == []


# -- numbers the check must leave alone -----------------------------------------
def test_citations_dates_years_and_list_numbers_are_not_checked() -> None:
    reply = (
        "Here is what your plan says [S1][S2]:\n"
        "1. File by March 3, 2026 using form 2.\n"
        "2. Your claim <CLAIM_1> from 12/01/2026 was denied with code CO-197.\n"
        "3. Call between 8 and 5, Monday to Friday, for plan year 2026."
    )
    assert ungrounded_figures(reply, EVIDENCE) == []


def test_a_reply_with_no_figures_passes() -> None:
    assert _check("An EOB is not a bill [S1].").allowed


# -- the existing rules are unchanged ----------------------------------------------
def test_without_evidence_the_check_is_skipped_and_other_rules_still_run() -> None:
    assert _check("Your deductible is $4,000.", evidence=None).allowed
    verdict = _check("Email me at someone@example.com about the $950.", evidence=None)
    assert "raw_email" in verdict.failures
    assert "figure_not_in_sources" not in verdict.failures


def test_grounding_adds_to_other_failures_rather_than_replacing_them() -> None:
    verdict = _check("Take 500 mg daily; it costs $999 [S9].")
    assert {"dosage_advice", "citation_not_retrieved", "figure_not_in_sources"} <= set(
        verdict.failures
    )


def test_the_security_view_keeps_the_grounding_failure_code() -> None:
    from app.gateway.output_guard import guard_attempts_metadata

    kept = guard_attempts_metadata({"first": {"failures": ["figure_not_in_sources"], "cited": []}})
    assert kept["first"]["failures"] == ["figure_not_in_sources"]
