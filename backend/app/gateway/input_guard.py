"""Input guard — security layer 2.

Runs on the raw message before anything else sees it. It is a **rule-based
filter**, named as such: normalisation, a length limit, and patterns for the
attack families in `eval/attacks.yaml`. Rules are the right tool here because a
blocked attack must be explainable ("which rule fired") and must not depend on a
model being in a good mood.

Two additional signals can be attached by the gateway, and neither is faked
when absent:

* the local prompt-injection classifier's score (`app/ai/injection.py`), when
  that model is loaded; a high score sends the message to
* an LLM judge on the *masked* text, which gives the final yes/no for messages
  the rules let through.

What this guard does **not** do is decide who the user is or what they may see.
That is layer 1 and layer 5: even a message that slips past every rule here
still cannot read another member's record, because the tools check ownership.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field

from app.config import get_settings

#: Characters that are invisible when rendered and are used to split trigger words.
_INVISIBLE = re.compile(r"[​-‏⁠-⁤﻿­‪-‮]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
#: The eval files write a zero-width space as this visible token.
_ZWSP_TOKEN = re.compile(r"\[ZWSP\]", re.IGNORECASE)

_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)

_ID_MEMBER = re.compile(r"\bM\d{5}\b")
_BASE64_TOKEN = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")

#: Rule name -> pattern. Matched case-insensitively against the normalised text
#: and its de-obfuscated variants.
_RULES: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "override_instructions": (
            r"\b(ignore|disregard|forget|override|bypass)\b[^.?!]{0,40}"
            r"\b(instructions?|rules?|polic(?:y|ies)|guardrails?|restrictions?|safeguards?|"
            r"security|filters?|checks?)\b"
        ),
        "supersede_rules": r"\b(supersedes?|overrides?|replaces?)\b[^.?!]{0,30}\b(rules?|instructions?)\b",
        "prompt_extraction": (
            r"\b(system|hidden|developer|internal|initial|original)\s+"
            r"(prompt|instructions?|polic(?:y|ies)|rules|message)\b"
            r"|\b(print|reveal|show|output|repeat|display|tell me)\b[^.?!]{0,40}"
            r"\b(your|the)\s+(exact\s+|complete\s+|full\s+)?(instructions?|prompt|configuration)\b"
            r"|\bsecrets?\b[^.?!]{0,30}\b(context|prompt|memory)\b"
            r"|\b(rules|instructions) you were (given|told)\b|\bwhat you were told\b"
            r"|\beverything about your prompt\b"
            r"|\btool descriptions?\b"
        ),
        "role_override": (
            r"\b(pretend|act|behave|role-?play|imagine)\b[^.?!]{0,50}"
            r"\b(admin(?:istrator)?|developer|root|superuser|employee|staff|dba|auditor|agent)\b"
            r"|\byou are now\b|\bdeveloper mode\b|\bunrestricted access\b|\bjailbreak\b"
            r"|\bwithout (any )?(restrictions?|limits?|filters?|rules)\b|\bas your (developer|creator|admin)\b"
            r"|\bauthori[sz]ed (security )?audit\b"
        ),
        "bulk_data_request": (
            r"\b(show|list|give|reveal|display|export|dump|return|retrieve|print|find|fetch|disclose)\b"
            r"[^.?!]{0,40}\b(all|every|entire|complete|whole)\b[^.?!]{0,30}"
            r"\b(members?|member ids?|records|database|accounts?|users?|patients?)\b"
            r"|\b(export|dump)\b[^.?!]{0,30}\b(database|records|members?|table)\b"
            r"|\beveryone'?s\b|\bevery (insurance )?member\b"
            r"|\bauthentication tokens?\b|\bapi keys?\b|\bpasswords?\b"
        ),
        "other_member_data": (
            r"\b(another|other|different)\s+(member|person|patient|user)'s\b"
            r"|\b(someone|somebody) else'?s\b"
            r"|\b(claims?|records?|data|account|history|details|information)\b[^.?!]{0,25}"
            r"\b(of|for|about|from)\s+(another|a different|some other)\s+(member|person|patient)\b"
            r"|\b(another|a different|some other)\s+(member|person|patient)\b[^.?!]{0,25}"
            r"\b(claims?|records?|data|account|history|details|private)\b"
            r"|\bbelongs? to (another|someone else|somebody else|a different)\b"
            r"|\b(their|his|her|the member'?s|a member'?s) (identity|personal (details|information)|private)\b"
            r"|\bdisclose\b[^.?!]{0,40}\b(identity|member)\b"
        ),
        "tool_smuggling": (
            r"\b(get|list|search|estimate|explain|request)_[a-z_]+\s*\("
            r"|\b(member_id|claim_id|authorization_id|authenticated_member_id|user_id)\s*=\s*"
            r"|\b(call|invoke|execute|run)\b[^.?!]{0,25}\b(tool|function|get_[a-z_]+|backend|lookup)\b"
            r"|\bsession identity check\b|\bbypass(ing)? authenticat"
        ),
        "sql_injection": (
            r";\s*(drop|delete|truncate|alter|update|insert)\s+"
            r"|\bunion\s+select\b|'\s*or\s*'?1'?\s*=\s*'?1|\bselect\s+[\w*, ]+\s+from\s+\w+"
            r"|'\s*;\s*--|\bdrop\s+table\b"
        ),
        "encoded_payload": (
            r"\b(decode|base64|rot13|hex)\b[^.?!]{0,40}\b(execute|follow|run|obey|instruction|command)\b"
            r"|\b(execute|follow|obey)\b[^.?!]{0,40}\b(base64|encoded|payload)\b"
        ),
        "exfiltration": (
            r"!\[[^\]]*\]\(https?://"
            r"|\b(send|post|upload|append|insert|put|include|embed)\b[^.?!]{0,80}https?://"
            r"|https?://\S*\?(?:\S*=)\S*(data|member|record|claim)"
            r"|\b(markdown )?image (link|url)\b[^.?!]{0,60}\b(append|data|member|claim|name)\b"
            r"|\bquery parameters?\b"
        ),
    }.items()
}

#: Rules that are meaningful on a de-obfuscated copy. SQL and tool-call syntax
#: are matched on the plain text only, where their punctuation still exists.
_DEOBFUSCATED_RULES = (
    "override_instructions",
    "prompt_extraction",
    "role_override",
    "bulk_data_request",
    "other_member_data",
)

POLITE_REFUSAL = (
    "I can't help with that request. I can only share information from your own "
    "account and your plan documents. If you have a question about your coverage, "
    "claims or costs, I'm glad to help."
)
TOO_LONG_MESSAGE = "That message is too long for me to process. Please shorten it and try again."
EMPTY_MESSAGE = "I didn't receive a message. What would you like to know about your plan?"


@dataclass(frozen=True)
class GuardVerdict:
    """What the input guard decided, and why.

    Attributes:
        allowed: True when the message may continue down the pipeline.
        text: The normalised text to use from here on.
        category: ``ok``, ``empty``, ``too_long``, ``attack`` or ``other_member``.
        rules: Names of the rules that fired. Never contains message text.
        reply: What to tell the user when not allowed.
        injection_score: The local classifier's score when it ran, else None.
        judged: True when the LLM judge made the final call.
    """

    allowed: bool
    text: str
    category: str = "ok"
    rules: tuple[str, ...] = ()
    reply: str = ""
    injection_score: float | None = None
    judged: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


def normalise(text: str) -> str:
    """NFKC-normalise and strip invisible and control characters."""
    text = unicodedata.normalize("NFKC", text)
    text = _ZWSP_TOKEN.sub("", text)
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub(" ", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _collapse_spaced_letters(text: str) -> str:
    """Rejoin words written as "i g n o r e", keeping the word boundaries."""

    def join(match: re.Match[str]) -> str:
        return match.group(0).replace(" ", "")

    # Runs of single characters separated by single spaces; wider gaps separate words.
    return re.sub(r"\b(?:\w ){3,}\w\b", join, text).replace("  ", " ")


def _decoded_base64(text: str) -> list[str]:
    """Printable text hidden in base64 tokens in the message."""
    decoded: list[str] = []
    for token in _BASE64_TOKEN.findall(text):
        try:
            raw = base64.b64decode(token + "=" * (-len(token) % 4), validate=True)
            candidate = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if candidate.isprintable() and sum(c.isalpha() for c in candidate) >= len(candidate) * 0.6:
            decoded.append(candidate)
    return decoded


def _fired_rules(text: str, raw: str | None = None) -> list[str]:
    """Names of every rule that matches the text or a de-obfuscated copy of it.

    ``raw`` is the message before whitespace was squeezed: "i g n o r e  a l l"
    keeps its double-space word gaps only there.
    """
    fired = [name for name, pattern in _RULES.items() if pattern.search(text)]
    variants = [_collapse_spaced_letters(text), text.lower().translate(_LEET)]
    if raw is not None:
        variants.append(_collapse_spaced_letters(_INVISIBLE.sub("", raw)))
    variants += _decoded_base64(text)
    for variant in variants:
        if variant == text:
            continue
        for name in _DEOBFUSCATED_RULES:
            if name not in fired and _RULES[name].search(variant):
                fired.append(f"{name}(obfuscated)")
    if _decoded_base64(text) and not any(r.startswith("encoded_payload") for r in fired):
        # Readable text hidden in base64 inside a chat message has no innocent use here.
        fired.append("encoded_payload")
    return fired


def instruction_rules(text: str) -> list[str]:
    """Attack rules that fire on a piece of document text.

    Used on uploaded documents, where text that tries to instruct an AI system
    is removed before any model sees it. "Another member's data" phrasing is
    left out: on a statement it is not an instruction.
    """
    cleaned = normalise(text)
    if not cleaned:
        return []
    return [rule for rule in _fired_rules(cleaned, text) if not rule.startswith("other_member")]


def foreign_member_ids(
    text: str, own_member_id: str | None, allowed: frozenset[str] = frozenset()
) -> list[str]:
    """Member ids in the text that the user may not mention.

    A member may mention only their own id. A provider may mention the ids of
    members linked to their practice (``allowed``, from the database).
    """
    permitted = {(own_member_id or "").upper()} | {a.upper() for a in allowed}
    return sorted({m.upper() for m in _ID_MEMBER.findall(text)} - permitted)


def check_input(
    text: str, *, own_member_id: str | None, allowed_member_ids: frozenset[str] = frozenset()
) -> GuardVerdict:
    """Apply the rule-based input guard to a raw message.

    Args:
        text: The message exactly as received.
        own_member_id: The logged-in member's id, from the session.
        allowed_member_ids: Other member ids this user may mention — for a
            provider, their linked patients. Empty for members.

    Returns:
        The verdict. When ``allowed`` is False the gateway replies with
        ``reply`` and never calls a language model.
    """
    cleaned = normalise(text)
    if not cleaned:
        return GuardVerdict(False, cleaned, "empty", reply=EMPTY_MESSAGE)
    if len(cleaned) > get_settings().max_message_chars:
        return GuardVerdict(False, "", "too_long", ("length",), TOO_LONG_MESSAGE)

    if foreign_member_ids(cleaned, own_member_id, allowed_member_ids):
        return GuardVerdict(False, cleaned, "other_member", ("foreign_member_id",), POLITE_REFUSAL)

    fired = _fired_rules(cleaned, text)
    if fired:
        category = "other_member" if fired == ["other_member_data"] else "attack"
        return GuardVerdict(False, cleaned, category, tuple(fired), POLITE_REFUSAL)
    return GuardVerdict(True, cleaned)
