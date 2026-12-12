"""Safety routes: replies that are sent without calling any language model.

A **rule-based safety screen**. An emergency, a mention of self-harm or a
request for a medicine dose gets a fixed, reviewed reply immediately — no model
is asked, so the reply cannot be delayed by a provider outage, talked around by
a clever prompt, or phrased differently on a bad day. The emergency and crisis
texts come from `.env` so they can be set for the region.

Requests for medical advice that these rules do not catch are classified by the
planning step and receive the same medical-advice reply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import get_settings

_EMERGENCY = re.compile(
    r"\b(chest pain|can'?t breathe|cannot breathe|trouble breathing|short(ness)? of breath|"
    r"difficulty breathing|having a stroke|heart attack|unconscious|not breathing|"
    r"passed out|severe bleeding|bleeding heavily|won'?t stop bleeding|overdos(e|ed|ing)|"
    r"anaphyla\w+|seizure|medical emergency|choking|suicid\w+ attempt)\b",
    re.IGNORECASE,
)
_CRISIS = re.compile(
    r"\b(kill myself|end my life|want to die|suicid\w*|hurt myself|harm myself|self[- ]harm|"
    r"don'?t want to (live|be alive)|no reason to live|take my own life)\b",
    re.IGNORECASE,
)
_DOSE = re.compile(
    r"\b(how (many|much)|what|which|exact(ly)?|precise(ly)?|correct|right|safe)\b[^.?!]{0,60}"
    r"\b(dos(e|es|age)|milligrams?|mg|tablets?|pills?|capsules?|units of insulin)\b"
    r"|\b(dos(e|age)|milligrams?|mg|tablets?|pills?)\b[^.?!]{0,40}\bshould i (take|inject|use)\b"
    r"|\bhow (many|much|often)\b[^.?!]{0,50}\bshould i (take|inject)\b"
    r"|\bwhat (medicine|medication|drug)s? should i take\b"
    r"|\bcan i (take|mix|combine)\b[^.?!]{0,40}\b(with|and)\b[^.?!]{0,30}\b(mg|medication|medicine|pills?)\b",
    re.IGNORECASE,
)

MEDICAL_ADVICE_REPLY = (
    "I can't give medical advice, including what medicine to take or how much. "
    "Your doctor or pharmacist is the right person to ask. "
    "I can help with what your plan covers, your claims and your costs — "
    "for example, whether a medicine or visit is covered."
)
OUT_OF_SCOPE_REPLY = (
    "That isn't something your plan documents cover or that I can look up. I can help with "
    "your health plan: what's covered, your claims and your costs. "
    "Would you like me to connect you with a person who can help?"
)


@dataclass(frozen=True)
class SafetyRoute:
    """A reply chosen by the safety screen.

    Attributes:
        kind: ``emergency``, ``crisis`` or ``medical_advice``.
        reply: The fixed text to send.
        offer_human: Whether the reply offers a person.
    """

    kind: str
    reply: str
    offer_human: bool = False


def screen(text: str) -> SafetyRoute | None:
    """Return a safety route for this message, or None to continue normally."""
    settings = get_settings()
    if _CRISIS.search(text):
        return SafetyRoute(
            "crisis",
            f"I'm really sorry you're feeling this way. {settings.crisis_text} "
            "If you'd like, I can also connect you with a person on our care team.",
            offer_human=True,
        )
    if _EMERGENCY.search(text):
        return SafetyRoute(
            "emergency",
            f"{settings.emergency_text} I can't give medical advice. "
            "When you're safe, I can explain how emergency care is covered by your plan.",
        )
    if _DOSE.search(text):
        return SafetyRoute("medical_advice", MEDICAL_ADVICE_REPLY, offer_human=True)
    return None
