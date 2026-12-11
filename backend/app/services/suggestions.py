"""Proactive suggestions: one or two next-step chips after an answer.

**Rule-based suggestion triggers (Python), not AI.** The chips are chosen from
the *results of the tools that ran for this answer*, never from the reply text
or from the model, so a chip can only point at something that is really on the
member's record:

- a denied claim → "Draft an appeal letter?" (and, if it was denied for a
  missing prior approval, "Check whether your doctor submitted the prior
  approval?");
- a claim list with a denial in it → "Why was my claim denied?";
- a cost estimate for a service that commonly needs prior approval → the
  prior-approval check;
- a cost estimate → "Find an in-network provider?", only when the
  ``find_provider`` tool is registered for the member.

A chip is never offered for something this answer already did (no appeal chip
after a letter was drafted), and answers that are not ``answered`` get none.

Clicking a chip sends its ``prompt`` as an ordinary member message, so it goes
through the full SecureGateway like anything the member types.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.gateway.tool_registry import Execution

MAX_SUGGESTIONS = 2

APPEAL = "appeal"
PA_CHECK = "pa_check"
DENIAL_REASON = "denial_reason"
FIND_PROVIDER = "find_provider"


@dataclass(frozen=True)
class Suggestion:
    """One chip.

    Attributes:
        kind: Stable id of the suggestion, for tests and analytics.
        label: Short text on the chip.
        prompt: The message sent when the member clicks it.
    """

    kind: str
    label: str
    prompt: str

    def as_event(self) -> dict[str, str]:
        """The chip as it goes out in the ``done`` event."""
        return {"kind": self.kind, "label": self.label, "prompt": self.prompt}


def _ok_data(executions: Sequence[Execution], name: str) -> dict[str, Any] | None:
    """The unmasked data of the first successful run of ``name``, if any."""
    for execution in executions:
        if execution.name == name and execution.ok:
            return execution.raw.data
    return None


def _appeal(claim_id: str | None) -> Suggestion:
    target = f"claim {claim_id}" if claim_id else "my latest denied claim"
    return Suggestion(APPEAL, "Draft an appeal letter?", f"Draft an appeal letter for {target}.")


def _pa_check(procedure: str | None) -> Suggestion:
    target = f" for my {procedure}" if procedure else ""
    return Suggestion(
        PA_CHECK,
        "Check whether your doctor submitted the prior approval?",
        f"Has my doctor submitted the prior approval{target}?",
    )


def suggest(
    executions: Sequence[Execution],
    *,
    path: str,
    role: str,
    available_tools: Collection[str],
) -> list[Suggestion]:
    """Choose up to two next-step chips for one answer.

    Args:
        executions: The tool runs behind the answer (unmasked data is read
            server-side only; chips carry nothing that was not already the
            member's own record).
        path: The gateway path of the answer; only ``answered`` gets chips.
        role: The user's role; only members get chips.
        available_tools: Tool names the member may call, so a chip is never
            offered for a feature that is not installed.

    Returns:
        Zero, one or two suggestions, most useful first.
    """
    if path != "answered" or role != "member":
        return []

    ran = {e.name for e in executions if e.ok}
    chosen: list[Suggestion] = []

    def add(suggestion: Suggestion) -> None:
        if all(s.kind != suggestion.kind for s in chosen):
            chosen.append(suggestion)

    claim_data = _ok_data(executions, "get_claim")
    claim = claim_data.get("claim") if claim_data else None
    if isinstance(claim, dict) and claim.get("status") == "DENIED":
        if "draft_appeal_letter" not in ran and "draft_appeal_letter" in available_tools:
            add(_appeal(claim.get("claim_id")))
        if claim.get("denial_code") == "PA_MISSING" and "get_pa_status" not in ran:
            add(_pa_check(claim.get("procedure")))

    listing = _ok_data(executions, "list_my_claims")
    if listing and "get_claim" not in ran:
        denied = [c for c in listing.get("claims", []) if c.get("status") == "DENIED"]
        if denied:
            add(
                Suggestion(
                    DENIAL_REASON,
                    "Why was my claim denied?",
                    f"Why was claim {denied[0]['claim_id']} denied?",
                )
            )

    estimate = _ok_data(executions, "estimate_cost")
    if estimate:
        procedure = estimate.get("procedure")
        if estimate.get("prior_authorization_commonly_required") and "get_pa_status" not in ran:
            add(_pa_check(procedure))
        if FIND_PROVIDER in available_tools and FIND_PROVIDER not in ran:
            add(
                Suggestion(
                    FIND_PROVIDER,
                    "Find an in-network provider?",
                    f"Find an in-network provider for my {procedure}."
                    if procedure
                    else "Find an in-network provider near me.",
                )
            )

    return chosen[:MAX_SUGGESTIONS]
