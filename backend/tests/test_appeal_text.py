"""The copy-and-paste appeal letter: complete or refused, never half-filled (no database)."""

from __future__ import annotations

import pytest

from app.services.appeals import AppealError, FilledLetter, ensure_complete, render_text


def _letter() -> FilledLetter:
    return FilledLetter(
        sender_lines=["Jane Doe", "1 Main St", "Austin, TX 78701", "Member ID: M10234"],
        date="11 December 2026",
        recipient_lines=["Appeals Department", "Example Health", "Plan: Example Silver", ""],
        subject="Request for internal appeal — claim CLM-4521, date of service 2026-10-02",
        paragraphs=["I am writing to appeal [S1].", "Please reprocess the claim."],
        sign_off=["Sincerely,", "", "Jane Doe"],
        references=["[S1] Member FAQ, Appeals, page 3. https://example.org/faq.pdf"],
    )


def test_text_letter_has_every_part_in_order() -> None:
    text = render_text(_letter())
    order = ["Jane Doe", "11 December 2026", "Example Health", "Request for internal appeal",
             "To the Appeals Department,", "I am writing", "Sincerely,", "Plan documents cited:"]  # fmt: skip
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert "\n\n\n" not in text  # the empty recipient line leaves no gap


@pytest.mark.parametrize("body", ["About <CLAIM_1>.", "To <PLAN_NAME>.", "Dear <MEMBER>."])
def test_letters_with_any_placeholder_left_are_refused(body: str) -> None:
    with pytest.raises(AppealError):
        ensure_complete(body)


def test_complete_letters_pass() -> None:
    ensure_complete("I ask the plan to reprocess claim CLM-4521 [S1].")
