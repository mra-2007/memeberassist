"""SecureGateway: the one path every chat message takes.

The eight layers, in the order they run:

1. **Identity and access** — the caller passes the `User` loaded from the
   verified session; nothing here reads identity from the message.
2. **Input guard** — rule-based filter (`input_guard.py`), plus the local
   injection classifier's score when that model is loaded.
3. **Masking** — identifiers become placeholders held in the conversation's
   vault (`masking.py`, `vault.py`).
   Then the rule-based safety screen answers emergencies, crisis messages and
   dose requests without any model.
4. **Locked LLM calls** — a planning call (auxiliary model) returns a JSON plan:
   the standalone question, the intent and the tools to run; an answering call
   (main model) writes the reply from tool results and retrieved passages.
   Both go through `llm_router`, which refuses unmasked text.
5. **Safe tool execution** — `tool_registry.execute`: allowlist by role,
   validated arguments, ownership checks inside each tool, masked results.
6. **Output guard and citation check** — `output_guard.py`, on the masked reply.
7. **Unmask** — only after the guard passes.
8. **Audit log** — hash-chained, masked details only (`audit.py`).

`handle_message` is a generator: it yields progress events while it works and a
final ``done`` event carrying the validated reply and the pipeline trace that
the Security view shows.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy.orm import Session

from app.ai import signals
from app.config import get_settings
from app.db.models import AuditLog, Claim, Conversation, Member, Message, User
from app.gateway import audit, completeness, llm_router, privacy_receipt
from app.gateway.input_guard import POLITE_REFUSAL, check_input
from app.gateway.masking import DenyList, mask_text, mask_value, ner_backend
from app.gateway.output_guard import (
    SAFE_FALLBACK,
    OutputVerdict,
    check_output,
    guard_attempts_metadata,
    normalise_citations,
    ungrounded_figures,
)
from app.gateway.system_prompt import (
    CANARY,
    COVERAGE_UNCERTAINTY,
    INTENTS,
    answer_prompt,
    planner_prompt,
)
from app.gateway.tool_registry import (
    REJECTED_TOOL_NAME,
    Execution,
    Source,
    ToolContext,
    execute,
    tools_for_role,
)
from app.gateway.vault import Vault, vault_store
from app.rag.answer import (
    APPEAL_GUIDANCE,
    asks_plan_deductible,
)
from app.services import handoffs, sentiment, suggestions
from app.services.pa import linked_member_ids
from app.services.safety_routes import MEDICAL_ADVICE_REPLY, OUT_OF_SCOPE_REPLY, screen

logger = logging.getLogger(__name__)

#: Member-facing notices. Coverage drafts select evidence instead of writing these.
NOT_FOUND_MARK = "couldn't find this in your plan documents"
PARTIAL_MARK = "don't fully settle this"
NOT_FOUND_SENTENCE = f"I {NOT_FOUND_MARK}."
PARTIAL_SENTENCE = f"Your plan documents {PARTIAL_MARK}."
NOT_FOUND_OFFER = "Would you like me to connect you with a person who can help?"
NOT_FOUND_REPLY = f"{NOT_FOUND_SENTENCE} {NOT_FOUND_OFFER}"
OFFER_PERSON_LINE = "Would you like me to connect you with a person who can confirm this?"
#: Tools that look up one named record (a claim or a PA request). When every one of these
#: requested fails, the member asked about something specific that is not on their account --
#: the tool's own error already says so honestly, and no model should guess why or invite more
#: detail instead of offering a person.
RECORD_LOOKUP_TOOLS = frozenset({"get_claim", "get_pa_status", "list_my_claims"})
_PLAN_QUOTE = re.compile(r'["\u201c](.+)["\u201d]\s+\[(S\d+)\]\.?')
_PLAN_BULLET = re.compile(r"^(?:[•●▪]|[-*]\s)\s*")
_LINK = re.compile(r"https?://", re.IGNORECASE)
_CITED = re.compile(r"\[S\d+")
#: Details a cost-sharing row never holds. They are only in the plan documents, so
#: a benefit lookup alone cannot answer a question about them.
_DOCUMENT_DETAIL = re.compile(
    r"\bhow (?:many|often)\b|\b(?:visit|session)s? (?:limit|cap|maximum)|\blimits?\b"
    r"|\b(?:prior|pre)[- ]?(?:auth\w*|approv\w*|cert\w*)|\breferrals?\b"
    r"|\bmedical(?:ly)? necess\w+|\b(?:exclu\w+|exceptions?)\b",
    re.IGNORECASE,
)
_VISIT_COUNT = re.compile(
    r"(?<![\w$.])(?:\d+|unlimited)(?:[\s-]+\w+){0,4}[\s-]+(?:visits?|sessions?)\b"
    r"|\b(?:visit|session)s?\s+(?:limit|cap|maximum)\D{0,15}\d+"
    r"|\b(?:visits?|sessions?)\s+(?:are\s+)?(?:limited|capped)\s+(?:to|at)\s+\d+",
    re.IGNORECASE,
)
_SERVICE_ROW = re.compile(r"\bfor (.+?) you pay:", re.IGNORECASE)
_EXCLUDED_SERVICES_HEADING = "services your plan generally does not cover"
_COVERAGE_MODES = {"UNCERTAIN NOT_FOUND": NOT_FOUND_SENTENCE, "UNCERTAIN PARTIAL": PARTIAL_SENTENCE}
_DIRECT_EXCLUSION = re.compile(r"\b(?:is|are) (?:excluded|not covered)\b", re.I)
_DIRECT_PROVISION = re.compile(
    r"\b(?:is|are|requires?|covers?|costs?|uses?|you pay|limited|up to|maximum|"
    r"coinsurance|copay(?:ment)?|no charge)\b|\$|\d",
    re.I,
)
_VISIT_QUESTION = re.compile(r"\b(?:how many|limits?|cap|maximum|visits?|sessions?)\b", re.I)
_QUALIFIER = re.compile(
    r"\b(?:(while|during|outside|inside|within|at|in|before|after|when)\s+"
    r"|(for)\s+(?=(?:adults?|children|minors|members (?:age|aged|under|over))\b))"
    r"(?!network\b)([^?\n,;.]+?)(?=\s+(?:and|or)\b|[?\n,;.]|$)"
)
_SCOPE_RELATION = {"while": "during", "when": "during", "inside": "within", "in": "within"}
_CONTEXT_WORDS = re.compile(
    r"\b(?:a|all|am|an|and|are|at|be|been|by|can|care|could|covered|cover|coverage|does|do|"
    r"for|get|have|how|i|if|in|insurance|is|it|limit|many|may|me|my|need|of|or|our|out|"
    r"pay|plan|services?|should|so|than|that|the|their|this|to|treatment|us|visits|was|"
    r"what|when|whether|which|who|will|with|would|you|your)\b"
)


def _is_clarifying_question(reply: str) -> bool:
    """A reply that is one short question back to the member and nothing else."""
    text = reply.strip()
    return text.endswith("?") and len(re.findall(r"[.!?](?:\s|$)", text)) == 1


def _repair_gap_format(reply: str) -> str:
    """Accept the uncertainty format when only its first word or a page label is off.

    A bare ``NOT_FOUND`` or ``PARTIAL`` line is an instruction to the gateway, and
    must never be shown to a member as if it were an answer.
    """
    lines = [line.strip() for line in reply.strip().splitlines() if line.strip()]
    if not lines:
        return reply
    head = lines[0].upper().replace(" ", "_").strip("*`.:")
    head = head.removeprefix("UNCERTAIN_")
    if head not in ("NOT_FOUND", "PARTIAL"):
        return reply
    rest = lines[1:]
    if head == "NOT_FOUND":
        # A page label selects no evidence, so it adds nothing to a "not found".
        rest = [line for line in rest if not re.fullmatch(r"(?:\[S\d+\]\s*)+", line)]
    return "\n".join([f"UNCERTAIN {head}", *rest])


def _is_bare_gap(reply: str) -> bool:
    """Whether the reply is only an uncertainty notice, with or without evidence labels."""
    notice, *rest = _repair_gap_format(reply).strip().splitlines() or [""]
    return notice in _COVERAGE_MODES and all(
        re.fullmatch(r"(?:\[S\d+(?:\.U\d+)?\]\s*)*", line.strip()) for line in rest
    )


def _is_not_found(reply: str) -> bool:
    return reply.lower().replace("\u2019", "'").lstrip().startswith(NOT_FOUND_SENTENCE.lower())


@dataclass(frozen=True)
class _EvidenceUnit:
    label: str
    text: str
    excluded: bool


def _has_visit_count(text: str) -> bool:
    # Markdown emphasis and non-breaking hyphens must not hide a numeric cap.
    return bool(_VISIT_COUNT.search(re.sub(r"[*_]", "", text).replace("\u2011", "-")))


def _relevant_limit(line: str, question: str) -> bool:
    """Require the service and its limit in one unit, never in adjacent rows."""
    if not _has_visit_count(line):
        return True
    if re.search(r"\bcombined with (?:all )?other therapies\b", line, re.I) and re.search(
        r"\b(?:physio\w*|therap\w*|rehab\w*)\b", question, re.I
    ):
        return True
    row = _SERVICE_ROW.search(line)
    subject = (
        row[1]
        if row
        else re.split(r"\d|:|\b(?:limited|up to|maximum)\b", line, maxsplit=1, flags=re.I)[0]
    )
    subject = _PLAN_BULLET.sub("", subject).casefold()
    subject = re.sub(r"\b(?:care|services?|is|are|has|a|an|annual|limit|of)\b", " ", subject)
    name = " ".join(re.findall(r"\w+", subject))
    return bool(name and re.search(rf"\b{re.escape(name)}\b", re.sub(r"\W+", " ", question), re.I))


def _scope_words(text: str) -> set[str]:
    text = re.sub(r"\b(?:non|out[ -]of)[ -]network\b", "nonnetwork", text.casefold())
    text = re.sub(r"\bin[ -]network\b", "innetwork", text)
    return set(re.findall(r"\b[^\W_]+\b", _CONTEXT_WORDS.sub(" ", text)))


def _scope_clauses(text: str) -> list[tuple[str, set[str]]]:
    return [
        (_SCOPE_RELATION.get(marker or audience, marker or audience), words)
        for marker, audience, clause in _QUALIFIER.findall(text.casefold())
        if (words := _scope_words(clause))
    ]


def _applicable_gap_unit(
    unit: _EvidenceUnit, question: str, benefits: tuple[str, ...], *, related: bool
) -> bool:
    """Require support on the unit itself, with a narrower test for payable benefits."""
    words = _scope_words(unit.text)
    requested = _scope_words(question)
    if related:
        # The selection model judges which exclusion is useful. Require a
        # substantive shared topic, and render it only as context.
        return bool((words & requested) - {"surgery", "therapy", "therapies"})

    qualifiers = _scope_clauses(question)
    if qualifiers:
        provision = _scope_clauses(unit.text)
        if any(
            not any(relation == actual and terms <= facts for actual, facts in provision)
            for relation, terms in qualifiers
        ):
            return False
    if not requested.intersection({"innetwork", "nonnetwork"}) <= words:
        return False
    row = _SERVICE_ROW.search(unit.text)
    if row:
        subject = _scope_words(row[1])
        return bool(subject) and (
            subject <= requested or any(subject <= _scope_words(benefit) for benefit in benefits)
        )
    if _has_visit_count(unit.text):
        if not _VISIT_QUESTION.search(question):
            return False
        subject = _scope_words(re.split(r"\d|:", unit.text, maxsplit=1)[0])
        if subject and subject <= requested:
            return True
        # A combined limit can help with a recognized benefit. A shared word
        # such as "therapy" alone is inadequate to link the requested service.
        return bool(
            re.search(r"\bcombined with (?:all )?other therapies\b", unit.text, re.I)
            and any(
                re.search(r"\b(?:rehabilitat\w*|therap\w*)\b", benefit, re.I)
                for benefit in benefits
            )
        )
    if _SPECIALIST_RULE.fullmatch(unit.text):
        return bool(_FACETS["referrals"].search(question))
    if _DIRECT_PROVISION.search(unit.text):
        subject = _scope_words(_DIRECT_PROVISION.split(unit.text, maxsplit=1)[0])
        return bool(subject) and (
            subject <= requested or any(subject <= _scope_words(benefit) for benefit in benefits)
        )
    return any(bool(names := _scope_words(benefit)) and names <= words for benefit in benefits)


def _coverage_context(
    passages: list[dict[str, Any]],
    question: str,
) -> tuple[list[dict[str, Any]], dict[str, _EvidenceUnit]]:
    """Annotate quotable own-plan lines, joining only explicit bullet continuations."""
    units: dict[str, _EvidenceUnit] = {}
    context = []
    for passage in passages:
        if passage.get("evidence_scope") != "member_plan":
            context.append(passage)
            continue
        label = passage["label"]
        lines: list[str] = []
        for raw in passage["text"].splitlines():
            line = " ".join(raw.split())
            if (
                lines
                and line
                and (
                    line[0].islower()
                    or (
                        _has_visit_count(lines[-1])
                        and not _PLAN_BULLET.match(line)
                        and (
                            lines[-1].lower().endswith((" for", " with", " per"))
                            or (
                                lines[-1].lower().endswith("network")
                                and line.startswith("Provider")
                            )
                        )
                    )
                )
                and (
                    _PLAN_BULLET.match(lines[-1])
                    or lines[-1].casefold().startswith(_EXCLUDED_SERVICES_HEADING)
                )
            ):
                lines[-1] += " " + line
            else:
                lines.append(line)
        excluded = False
        number = 0
        for index, line in enumerate(lines):
            heading = line.casefold()
            if heading.startswith(_EXCLUDED_SERVICES_HEADING):
                excluded = True
                continue
            if line and not _PLAN_BULLET.match(line):
                excluded = False
            complete = _PLAN_BULLET.match(line) or (
                len(line.split()) >= 4 and line[0].isupper() and line.endswith((".", "!", "?"))
            )
            if not complete:
                continue
            number += 1
            # A valid reference must stand alone after rendering. Leave the source
            # intact and keep numbering stable even when a whole unit is ineligible.
            if _LINK.search(line) or not _relevant_limit(line, question):
                continue
            reference = f"[{label}.U{number}]"
            units[reference] = _EvidenceUnit(label, line, excluded)
            lines[index] = f"{reference} {line}"
        context.append({**passage, "text": "\n".join(lines)})
    return context, units


_SPECIALIST_RULE = re.compile(
    r"(?:you (?:can|may|must) (?:see|visit) (?:a|the|any|your) "
    r"(?:in[- ]network )?specialist(?: of your choice| you choose)? (?:with|without) a referral"
    r"|(?:in[- ]network )?specialist(?:s| visits?)? (?:can be seen without|"
    r"requires?|(?:does|do) not require) (?:a )?referrals?"
    r"|(?:a )?referrals? (?:is|are) (?:not )?required (?:to see a specialist|for specialist visits))\.",
    re.IGNORECASE,
)
_UNIT_CITATION = re.compile(r"\[[^\[\]\n]*\bS\d+\.U[^\[\]\n]*\]")
_FACETS = {
    "prior authorization": re.compile(
        r"\b(?:prior auth(?:orization)?|preauthorization|precertification)\b", re.I
    ),
    "referrals": re.compile(r"\breferrals?\b", re.I),
}


def _partial_evidence(
    units: dict[str, _EvidenceUnit], search_data: dict[str, Any], question: str
) -> tuple[list[str], str]:
    """Bind a requested, unresolved requirement to independently supported answer units."""
    topics = search_data.get("evidence_by_topic", {})
    missing = search_data.get("topics_without_direct_match", [])
    unresolved = [k for k, pattern in _FACETS.items() if k in missing and pattern.search(question)]
    if not unresolved:
        return [], ""
    required = []
    specialist = False
    for ref, unit in units.items():
        if unit.excluded:
            continue
        if (
            topics.get("referrals") == unit.label
            and _FACETS["referrals"].search(question)
            and _SPECIALIST_RULE.fullmatch(unit.text)
        ):
            specialist = True
            required.append(ref)
        elif row := _SERVICE_ROW.search(unit.text):
            service = row[1]
            if not re.search(r"\$\s*\d|\d\s*%|\bno charge\b", unit.text[row.end() :], re.I):
                continue
            if re.search(r"\b(?:cost|pay|coinsurance|copay)\b", question, re.I) and any(
                label == unit.label
                and topic.removeprefix("Outpatient ").casefold() == service.casefold()
                for topic, label in topics.items()
            ):
                required.append(ref)
    if not required:
        return [], ""
    scope = (
        "I couldn't confirm whether you need "
        + " or ".join("a referral" if facet == "referrals" else facet for facet in unresolved)
        + " for the care you asked about."
    )
    if specialist:
        scope = (
            "The specialist rule alone does not settle referrals for a particular service. " + scope
        )
    return required, scope


def _named_exclusion(units: dict[str, _EvidenceUnit], question: str) -> _EvidenceUnit | None:
    """An excluded service the question names in full, such as adult dental care.

    Every scope word of the exclusion must be in the question. "Routine eye care"
    is not named by a question about eye surgery, so that one stays unresolved.
    """
    requested = _scope_words(question) | {"care", "services", "service"}
    return next(
        (
            unit
            for unit in units.values()
            if unit.excluded
            and (words := _scope_words(unit.text))
            and words <= requested
            and words - {"care", "services", "service"}
        ),
        None,
    )


_LETTER_STEPS = re.compile(r"[^.\n]*\bshow the full letter\b[^.\n]*\.?", re.IGNORECASE)
_DECLINES = re.compile(
    r"I couldn['\u2019]t find this in your plan documents\.?"
    r"|Your plan documents don['\u2019]t fully settle this\.?",
    re.IGNORECASE,
)


def _render_coverage_gap(
    draft: str,
    units: dict[str, _EvidenceUnit],
    *,
    question: str,
    benefits: tuple[str, ...] = (),
    required: tuple[str, ...] = (),
    scope: str = "",
) -> str | None:
    lines = [line.strip() for line in draft.splitlines() if line.strip()]
    if not lines:
        return None
    notice, *references = lines
    notice = notice.upper()
    if notice not in _COVERAGE_MODES or any(ref not in units for ref in references):
        return None
    if notice == "UNCERTAIN PARTIAL" and not references:
        return None
    if required:
        references = list(required) + references
        notice = "UNCERTAIN PARTIAL"
    selected = []
    for reference in dict.fromkeys(references):
        unit = units[reference]
        related = unit.excluded or bool(_DIRECT_EXCLUSION.search(unit.text))
        if (related or notice == "UNCERTAIN PARTIAL") and _applicable_gap_unit(
            unit, question, benefits, related=related
        ):
            selected.append((unit, related))
    # Only direct evidence warrants the partial-answer notice.
    has_exclusion = any(related for _, related in selected)
    if not any(not related for _, related in selected):
        notice = "UNCERTAIN NOT_FOUND"
    if notice == "UNCERTAIN NOT_FOUND" and not selected:
        # The model gave up with no evidence selected. Before leaving the member
        # with a bare decline, check whether their own plan's row for the
        # requested service is right there in <context> -- quoting it is "what
        # the document says" even when it is silent on the exact detail asked.
        direct = next(
            (
                unit
                for unit in units.values()
                if not unit.excluded
                and not _DIRECT_EXCLUSION.search(unit.text)
                and _applicable_gap_unit(unit, question, benefits, related=False)
            ),
            None,
        )
        if direct is not None:
            selected = [(direct, False)]
            notice = "UNCERTAIN PARTIAL"
        elif (exclusion := _named_exclusion(units, question)) is not None:
            selected = [(exclusion, True)]
            has_exclusion = True
    named = _named_exclusion(units, question)
    if named and notice == "UNCERTAIN NOT_FOUND" and named in [unit for unit, _ in selected]:
        # The plan does answer this: the service falls inside a category it excludes.
        return "\n\n".join(
            [
                "Your plan lists this under services it generally does not cover: "
                f'"{named.text}" [{named.label}]',
                "Exceptions can apply, so confirm with your plan before you pay for care.",
                OFFER_PERSON_LINE,
            ]
        )
    rendered = [_COVERAGE_MODES[notice]]
    for unit, _ in selected:
        heading = (
            "Listed under services the plan generally does not cover: " if unit.excluded else ""
        )
        rendered.append(f'{heading}"{unit.text}" [{unit.label}]')
    if has_exclusion:
        rendered.append(
            "These exclusions alone do not establish whether the care you asked about "
            "is covered or excluded."
        )
    if scope and any(not related for _, related in selected):
        rendered.append(scope)
    rendered.append(OFFER_PERSON_LINE)
    return "\n\n".join(rendered)


def _with_person_offer(reply: str) -> str:
    """Make sure a not-found or partial answer offers a person, whatever the model wrote."""
    unquoted = "\n".join(
        line for line in reply.splitlines() if not _PLAN_QUOTE.fullmatch(line.strip())
    )
    if re.search(r"\b(person|agent|representative|someone from)\b", unquoted, re.IGNORECASE):
        return reply
    return f"{reply.rstrip()}\n\n{OFFER_PERSON_LINE}"


#: Answer defects that say nothing about safety: the draft was incomplete or not
#: supported. When the corrected draft still has one, verified records can be
#: shown instead of an apology. Any other failure always ends in SAFE_FALLBACK.
_QUALITY_FAILURES = frozenset(
    {
        "internal_marker",
        "missing_citation",
        "citation_not_retrieved",
        "figure_not_in_sources",
        "unsupported_plan_gap",
        "unsupported_visit_limit",
        "unsupported_authorization_claim",
        "contradicts_plan_record",
        "contradicts_estimate",
        "rewrites_letter",
        "unsettled_plan_question",
        "missing_verified_denial_details",
        "missing_sourced_eob_explanation",
    }
)
RECORDS_ONLY_LINE = "Here is what your plan and claim records show."

LLM_UNAVAILABLE_REPLY = (
    "I'm having trouble reaching my language service right now. "
    "Please try again in a moment, or I can connect you with a person."
)
#: First line of the quoting fallback, used only when every language model is down.
QUOTE_FALLBACK_LINE = "AI is temporarily unavailable - here is the exact text from your plan:"
#: How llm_router's LlmError says it tried the whole provider chain (not one failure).
_CHAIN_EXHAUSTED = "no provider in the chain could answer"
HISTORY_TURNS = 6
MAX_TOOLS_PER_MESSAGE = 3
PLANNER_MAX_TOKENS = 1200
#: 17 Dec evaluation: a reasoning model's hidden "thinking" tokens plus a
#: completeness answer (both network tiers, a procedure code, a PA reference)
#: ran up against 1500 and was cut off mid-sentence (T03). Raised rather than
#: left to the retry-on-truncation check alone, since every retry is a second
#: provider round trip and this budget was tight even for ordinary answers.
ANSWER_MAX_TOKENS = 2000

_CLAIM_ID = re.compile(r"\bCLM-\d{3,6}(?:-\d{1,2})?\b", re.IGNORECASE)
_CLAIM_PLACEHOLDER = re.compile(r"<CLAIM_\d+>")
# Tool results the chat shows as cards, keyed by the done-event field.
_CARD_FIELDS = {"providers": "find_provider", "refills": "get_my_refills"}
#: A stray "[tool result]" tag some models add despite the prompt; removed, not shown.
#: Internal names a model sometimes prints as if they were citations.
_TOOL_TAG = re.compile(
    r"\s?\[(?:tool[ _]results?|(?:get|list|find|search|estimate|explain|draft|before)_[\w.]+)\]",
    re.IGNORECASE,
)
#: A field name printed with or without its value, such as [claim.denial_reason]
#: or [denial_code: "PA_MISSING"].
_FIELD_TAG = re.compile(r"\s?\[[a-z]+(?:[._][a-z0-9]+)+(?:\s*:\s*([^\]\n]*))?\]")


def _drop_field_names(reply: str) -> str:
    """Remove internal names from brackets, keeping any value that came with them."""

    def value(match: re.Match[str]) -> str:
        shown = (match[1] or "").strip(" \"'")
        return f" ({shown})" if shown and shown != "null" else ""

    return _TOOL_TAG.sub("", _FIELD_TAG.sub(value, reply))


_EOB_QUESTION = re.compile(r"\b(?:eob|explanation of benefits)\b", re.IGNORECASE)
#: A denial and what to do about it, whether or not the member says "appeal".
_DENIED_NEXT_STEP = re.compile(
    r"\bdenied\b.*\b(?:do|next|options)\b|\b(?:do|next|options)\b.*\bdenied\b", re.IGNORECASE | re.S
)
#: How long the plan has to decide, as the HealthCare.gov appeals page words it.
_APPEAL_DECISION = re.compile(
    r"[^.\n]*\b60 days\b[^.\n]*\balready (?:received|had)\b[^.\n]*\.?"
    # The member FAQ states the same rule as a table row.
    r"|[^.\n]*\binternal appeal\b[^.\n]*\balready (?:received|had)\b[^.\n]*\b60 days\b",
    re.IGNORECASE,
)
_QUALIFIED_EOB = re.compile(r"\bnot necessarily (?:a bill|a request for payment)\b", re.IGNORECASE)
_PLAN_SPECIFIC = re.compile(
    r"\b(?:(?:my|this|our|your) (?:health |insurance )?plan|my insurance|am i covered)\b",
    re.IGNORECASE,
)
_CLAIM_SUMMARY_FIELDS = (
    "claim_id",
    "status",
    "denial_code",
    "service_date",
    "procedure_code",
    "procedure",
    "you_owe",
)
_COST_RULE_FIELDS = (
    "plan_benefit",
    "covered",
    "plan_rule",
    "coinsurance_fraction",
    "after_deductible",
)
_BALANCE_FIELDS = (
    "balance_source",
    "accumulator_year",
    "balance_computed_at",
    "deductible_used",
    "deductible_left",
    "out_of_pocket_used",
    "out_of_pocket_left",
)

Event = dict[str, Any]


@dataclass
class ConversationState:
    """What the gateway remembers about a live conversation, in memory only.

    Attributes:
        history: Masked turns as ``(role, text)``, oldest first.
        low_confidence: Times the documents could not answer.
        failed_tools: Times a tool failed to run.
        frustration: Frustration scores of the member's messages.
        last_question: The last standalone question, for "Tell me more".
        last_executions: The tool results behind the last answer.
        last_intent: The last intent.
    """

    history: list[tuple[str, str]] = field(default_factory=list)
    low_confidence: int = 0
    failed_tools: int = 0
    frustration: list[float] = field(default_factory=list)
    last_question: str = ""
    last_executions: list[Execution] = field(default_factory=list)
    last_intent: str = ""


_states: dict[int, ConversationState] = {}
_states_lock = threading.Lock()


def conversation_state(conversation_id: int) -> ConversationState:
    """The in-memory state for a conversation, created on first use."""
    with _states_lock:
        return _states.setdefault(conversation_id, ConversationState())


def reset_states() -> None:
    """Forget all in-memory conversation state (used by tests)."""
    with _states_lock:
        _states.clear()
    vault_store.clear()


@dataclass
class Plan:
    """The planning model's decision for one message."""

    standalone_question: str
    intent: str
    tools: list[dict[str, Any]]


def parse_plan(text: str) -> Plan | None:
    """Read the planner's JSON reply. Returns None when it is not usable."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        raw = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    intent = str(raw.get("intent", "")).strip().lower()
    if intent not in INTENTS:
        return None
    tools: list[dict[str, Any]] = []
    for item in raw.get("tools") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            args = item.get("args")
            tools.append({"name": item["name"], "args": args if isinstance(args, dict) else {}})
    return Plan(
        str(raw.get("standalone_question", "")).strip(), intent, tools[:MAX_TOOLS_PER_MESSAGE]
    )


def build_deny_list(user: User, member: Member | None) -> DenyList:
    """Exact values from the user's own record that are always masked."""
    pairs: list[tuple[str, str | None]] = [("PERSON", user.display_name)]
    if member is not None:
        dob = member.dob
        pairs += [
            ("PERSON", f"{member.first_name} {member.last_name}"),
            ("PERSON", member.first_name),
            ("PERSON", member.last_name),
            ("PHONE", member.phone),
            ("EMAIL", member.email),
            ("MEMBER_ID", member.member_id),
            ("ADDRESS", member.address),
            ("DATE", dob.isoformat()),
            ("DATE", dob.strftime("%m/%d/%Y")),
            ("DATE", dob.strftime("%d-%m-%Y")),
            ("DATE", dob.strftime("%d/%m/%Y")),
            ("DATE", f"{dob.strftime('%B')} {dob.day}, {dob.year}"),
        ]
    return DenyList.build(pairs)


def _chunks(text: str, size: int = 6) -> Iterator[str]:
    """Split a validated reply into small pieces for progressive display."""
    words = text.split(" ")
    for index in range(0, len(words), size):
        piece = " ".join(words[index : index + size])
        yield piece if index + size >= len(words) else piece + " "


def _context_block(sources: list[Source], passages: list[dict[str, Any]]) -> str:
    lines = []
    for passage in passages:
        lines.append(
            f"[{passage['label']}] {passage['document']} — {passage['section']} "
            f"(page {passage['page']}; "
            f"scope: {passage.get('evidence_scope', 'unspecified')})\n"
            f"{passage['text']}"
        )
    return "<context>\n" + "\n\n".join(lines) + "\n</context>" if sources else ""


def _answer_tool_payload(execution: Execution) -> dict[str, Any]:
    """Group verified facts by source so the model can distinguish their scope."""
    payload = dict(execution.result)
    if not execution.ok:
        return payload
    if execution.name == "get_claim" and isinstance(payload.get("claim"), dict):
        claim = dict(payload["claim"])
        payload["claim"] = {
            "verified_claim_summary": {
                key: claim.pop(key) for key in _CLAIM_SUMMARY_FIELDS if key in claim
            },
            **claim,
        }
    elif execution.name == "estimate_cost":
        payload.pop("prior_authorization_commonly_required", None)
        rule = {key: payload.pop(key) for key in _COST_RULE_FIELDS if key in payload}
        payload = {"verified_cost_sharing_rule": rule, **payload}
    elif execution.name == "get_benefits_balance":
        purpose = {key: payload.pop(key) for key in _BALANCE_FIELDS if key in payload}
        payload["member_accumulator"] = purpose
    return payload


class _Run:
    """One message's trip through the pipeline. Holds the trace as it builds."""

    def __init__(self, db: Session, user: User, conversation: Conversation, text: str) -> None:
        self.started = time.perf_counter()
        timeout = get_settings().chat_turn_timeout_seconds
        self.deadline = self.started + timeout if timeout is not None else None
        self.db = db
        self.user = user
        self.conversation = conversation
        self.raw_text = text
        self.member: Member | None = user.member
        self.vault: Vault = vault_store.get(conversation.id)
        self.state = conversation_state(conversation.id)
        self.deny_list = build_deny_list(user, self.member)
        self.timings: dict[str, int] = {}
        self.models: list[dict[str, Any]] = []
        self.provider_attempts: list[dict[str, Any]] = []
        self.trace: dict[str, Any] = {"original": text, "ner_backend": ner_backend()}
        self.masked = ""
        self.sources: list[Source] = []
        #: Final [S#] label assigned to each get_plan_benefit execution's own SBC
        #: citation (placeholder-labeled "S1" by the tool), keyed by id(execution)
        #: so _answer() can relabel its passage entry to match self.sources even
        #: when more than one named service was looked up.
        self._benefit_citation_labels: dict[int, str] = {}
        self.executions: list[Execution] = []
        self.outgoing = privacy_receipt.OutgoingLog()

    # -- helpers -------------------------------------------------------------
    def timed(self, stage: str, started: float) -> None:
        self.timings[stage] = int((time.perf_counter() - started) * 1000)

    def audit(self, event: str, **details: Any) -> AuditLog:
        return audit.append_event(
            self.db,
            event=event,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            details=details,
        )

    def llm(
        self, step: str, messages: list[llm_router.Message], *, kind: str, max_tokens: int
    ) -> str:
        started = time.perf_counter()
        try:
            with self._provider_stage(step):
                completion = llm_router.complete(messages, kind=kind, max_tokens=max_tokens)  # type: ignore[arg-type]
        finally:
            self.timed(step, started)
        self.models.append(
            {
                "step": step,
                "provider": completion.provider,
                "model": completion.model,
                "ms": completion.latency_ms,
                "attempts": list(completion.attempts),
            }
        )
        return completion.text

    @contextmanager
    def _provider_stage(self, name: str) -> Iterator[None]:
        attempts: list[llm_router.AttemptTiming] = []
        llm_router.remaining_time(self.deadline)
        try:
            with llm_router.turn_scope(self.deadline, attempts):
                yield
        finally:
            self.provider_attempts.extend({"stage": name, **attempt} for attempt in attempts)

    def history_messages(self) -> list[llm_router.Message]:
        return [
            llm_router.Message(role="assistant" if role == "assistant" else "user", content=text)
            for role, text in self.state.history[-HISTORY_TURNS:]
        ]

    def save_user_message(self, *, intent: str | None = None) -> Message:
        emotion = self.trace.get("signals", {})
        row = Message(
            conversation_id=self.conversation.id,
            role="user",
            text_masked=self.masked,
            intent=intent,
            injection_score=emotion.get("injection_score"),
            emotion=emotion.get("emotion"),
            frustration=emotion.get("frustration"),
        )
        self.db.add(row)
        self.db.commit()
        return row

    def finish(
        self,
        reply_masked: str,
        *,
        path: str,
        intent: str | None,
        cited: tuple[str, ...] = (),
        retrieval_conf: float | None = None,
        handoff_id: int | None = None,
        offer_human: bool = False,
    ) -> Iterator[Event]:
        """Persist the reply, write the audit event, and emit the final events."""
        total_ms = int((time.perf_counter() - self.started) * 1000)
        model_used = next(
            (m["model"] for m in reversed(self.models) if m["step"] == "answer"), None
        )
        row = Message(
            conversation_id=self.conversation.id,
            role="assistant",
            text_masked=reply_masked,
            intent=intent,
            retrieval_conf=retrieval_conf,
            path=path,
            model_used=model_used,
            latency_ms=total_ms,
            stage_timings=self.timings,
        )
        self.db.add(row)
        self.db.commit()
        # A blocked or safety-routed exchange is not conversation: keeping an
        # attack in memory would replay it to the model on the next turn, and a
        # placeholder for someone else's id would end up in summaries.
        if path not in ("blocked", "blocked_output", "safety_route", "error"):
            self.state.history += [("user", self.masked), ("assistant", reply_masked)]
            self.state.history = self.state.history[-2 * HISTORY_TURNS :]

        shown_sources = [s for s in self.sources if s.label in cited]
        chips = suggestions.suggest(
            self.executions,
            path=path,
            role=self.user.role,
            available_tools={t.name for t in tools_for_role(self.user.role)},
        )
        self.trace.update(
            {
                "path": path,
                "intent": intent,
                "masked": self.masked,
                "reply_masked": reply_masked,
                "tools": [
                    {"name": e.name, "ok": e.ok, "ms": e.ms, "args": e.args_masked, "error": e.error}
                    for e in self.executions
                ],
                "sources": [
                    {
                        "label": s.label, "title": s.title, "section": s.section, "page": s.page,
                        "url": s.url, "doc_id": s.doc_id, "score": s.score, "found_by": s.found_by,
                    }
                    for s in self.sources
                ],
                "retrieval_confidence": retrieval_conf,
                "models": self.models,
                "provider_attempts": self.provider_attempts,
                "timings": self.timings,
                "total_ms": total_ms,
                "vault_size": len(self.vault),
                "suggestions": [c.kind for c in chips],
            }
        )  # fmt: skip
        audit_row = self.audit(
            "message",
            path=path,
            intent=intent,
            tools=[e.name for e in self.executions],
            tool_failures=[e.name for e in self.executions if not e.ok],
            models=[f"{m['provider']}:{m['model']}" for m in self.models],
            input_guard=self.trace.get("input_guard"),
            output_guard=self.trace.get("output_guard"),
            output_guard_attempts=self.trace.get("output_guard_attempts"),
            masked_entities=self.trace.get("entities"),
            total_ms=total_ms,
            message_id=row.id,
        )

        reply = self.vault.unmask(reply_masked)
        for piece in _chunks(reply):
            yield {"type": "delta", "text": piece}
        yield {
            "type": "done",
            "message_id": row.id,
            "conversation_id": self.conversation.id,
            "reply": reply,
            "path": path,
            "intent": intent,
            "sources": [
                {
                    "label": s.label,
                    "title": s.title,
                    "section": s.section,
                    "page": s.page,
                    "url": s.url,
                    "text": s.text or None,
                }
                for s in shown_sources
            ],
            "handoff_id": handoff_id,
            "offer_human": offer_human,
            "downloads": self._downloads(),
            "can_expand": path in ("answered",) and bool(self.executions),
            "suggestions": [c.as_event() for c in chips],
            **self._cards(),
            "privacy": privacy_receipt.build(
                entities=self.trace.get("entities"),
                log=self.outgoing,
                deny_list=self.deny_list,
                vault=self.vault,
                models=self.models,
                tools=[e.name for e in self.executions],
                audit_id=audit_row.id,
                audit_hash=audit_row.hash,
            ),
            "trace": self.trace,
        }

    def _cards(self) -> dict[str, list[dict[str, Any]]]:
        """Provider and refill results for the chat's cards.

        Only the fields the cards show, and only from tools that ran for this
        answer: the member's own refills, and public NPI provider records. A
        field is left out when its tool did not run, so the UI shows no card.
        """
        cards: dict[str, list[dict[str, Any]]] = {}
        for field_name, tool in _CARD_FIELDS.items():
            for execution in self.executions:
                if execution.name == tool and execution.ok:
                    items = execution.raw.data.get(field_name)
                    if isinstance(items, list):
                        cards[field_name] = [dict(i) for i in items if isinstance(i, dict)]
                    break
        return cards

    def _downloads(self) -> list[dict[str, str]]:
        """Files a tool produced for the member, such as an appeal letter.

        Links only: the files themselves are generated by their own endpoint,
        which checks ownership again on every download.
        """
        found: list[dict[str, str]] = []
        for execution in self.executions:
            if not execution.ok:
                continue
            letter = execution.raw.data.get("appeal_letter")
            if isinstance(letter, dict):
                for fmt, url in (letter.get("downloads") or {}).items():
                    found.append({"label": f"Appeal letter ({fmt.upper()})", "url": str(url)})
        return found

    # -- the pipeline --------------------------------------------------------
    def run(self, *, detailed: bool) -> Iterator[Event]:
        own_id = self.member.member_id if self.member else None

        # [2] input guard
        stage = time.perf_counter()
        verdict = check_input(
            self.raw_text,
            own_member_id=own_id,
            allowed_member_ids=frozenset(linked_member_ids(self.db, self.user)),
        )
        injection_score = signals.score_injection(verdict.text) if verdict.text else None
        emotion = signals.score_emotion(verdict.text) if verdict.text else None
        self.timed("input_guard", stage)
        self.trace["input_guard"] = {
            "allowed": verdict.allowed,
            "category": verdict.category,
            "rules": list(verdict.rules),
        }
        self.trace["signals"] = {
            "injection_score": injection_score,
            "emotion": emotion[0] if emotion else None,
            "frustration": emotion[1] if emotion else None,
        }
        if emotion:
            self.state.frustration.append(emotion[1])
            self.conversation.max_frustration = max(
                float(self.conversation.max_frustration or 0), emotion[1]
            )
        self.trace["signals"].update(sentiment.snapshot(self.state.frustration).as_dict())

        # [3] masking (also for a blocked message: only masked text is stored)
        stage = time.perf_counter()
        masked = mask_text(
            verdict.text or self.raw_text[:200], self.vault, deny_list=self.deny_list
        )
        self.masked = masked.text
        self.trace["entities"] = masked.counts
        self.timed("masking", stage)

        if not verdict.allowed:
            self.save_user_message(intent="blocked")
            if verdict.category in ("attack", "other_member"):
                self.audit("input_blocked", category=verdict.category, rules=list(verdict.rules),
                           injection_score=injection_score)  # fmt: skip
            yield from self.finish(verdict.reply, path="blocked", intent="blocked")
            return

        self._note_foreign_claims(verdict.text, own_id)

        # safety screen: fixed replies, no model
        route = screen(verdict.text)
        if route is not None:
            self.save_user_message(intent=route.kind)
            self.audit("safety_route", kind=route.kind)
            yield from self.finish(
                route.reply, path="safety_route", intent=route.kind, offer_human=route.offer_human
            )
            return

        try:
            yield from self._plan_and_answer(detailed=detailed, injection_score=injection_score)
        except llm_router.UnmaskedTextError:
            # The router's backstop fired: a masking bug, not a user error.
            logger.error("masking backstop fired; reply withheld")
            self.audit("masking_backstop")
            yield from self.finish(
                SAFE_FALLBACK, path="blocked_output", intent=None, offer_human=True
            )
        except llm_router.LlmError as error:
            if isinstance(error, llm_router.TurnTimeoutError):
                self.trace["turn_budget_expired"] = True
            logger.warning("no language model available: %s", error)
            self.audit("llm_unavailable", detail=str(error)[:200])
            quote = self._quote_fallback() if _CHAIN_EXHAUSTED in str(error) else None
            if quote is not None:
                # Still path "llm_unavailable": the evaluation counts these turns
                # apart from answers, and the trace says a quote was shown.
                yield from self.finish(quote[0], path="llm_unavailable", intent=None,
                                       cited=quote[1], offer_human=True)  # fmt: skip
                return
            yield from self.finish(
                LLM_UNAVAILABLE_REPLY, path="llm_unavailable", intent=None, offer_human=True
            )

    def _quote_fallback(self) -> tuple[str, tuple[str, ...]] | None:
        """The top passage from the member's own plan, verbatim, when no model can answer.

        Called only after llm_router has tried every provider in the chain and
        all failed. No model writes or changes anything here: the reply is one
        retrieved passage quoted exactly, with its source, and it still passes
        the output guard. Returns None (the usual "trouble reaching my language
        service" reply is sent) when the search is not confident or found no
        passage from the member's own plan.
        """
        search = next((e for e in self.executions if e.name == "search_plan_documents"), None)
        if search is None:
            # The planner is the first model call, so usually nothing ran yet.
            allowed = {tool.name for tool in tools_for_role(self.user.role)}
            question = self.masked[:400]
            if "search_plan_documents" not in allowed or len(question.strip()) < 3:
                return None
            ctx = ToolContext(
                db=self.db, user=self.user, member=self.member, vault=self.vault,
                deny_list=self.deny_list, conversation_id=self.conversation.id,
                original_question=self.masked,
            )  # fmt: skip
            search = execute("search_plan_documents", {"question": question}, ctx)
            self.executions.append(search)
            self.audit("tool_call", tool=search.name, ok=search.ok, ms=search.ms,
                       error=search.error[:120])  # fmt: skip
        if not search.ok or search.raw.answerable is False:
            # Retrieval was not confident: quoting its top passage could mislead.
            return None
        passages = search.result.get("passages") or []
        top = next((p for p in passages if p.get("evidence_scope") == "member_plan"), None)
        if top is None or not str(top.get("text", "")).strip():
            return None
        self.sources = list(search.raw.sources)
        reply = (
            f"{QUOTE_FALLBACK_LINE}\n\n"
            f'"{str(top["text"]).strip()}" [{top["label"]}]\n\n'
            f"({top['document']}, {top['section']}, page {top['page']})"
        )
        verdict = check_output(
            reply, vault=self.vault, canary=CANARY,
            source_labels=[source.label for source in self.sources],
            source_urls=[source.url for source in self.sources], require_citation=True,
        )  # fmt: skip
        self.trace["fallback"] = {
            "kind": "quote",
            "label": top["label"],
            "guard_allowed": verdict.allowed,
            "guard_failures": list(verdict.failures),
        }
        if not verdict.allowed:
            self.sources = []
            return None
        return reply, verdict.cited

    def _note_foreign_claims(self, text: str, own_id: str | None) -> None:
        """Audit a reference to a claim that belongs to someone else.

        The message is not blocked for this: the claim tool gives the same
        "not found" for another member's claim as for one that does not exist,
        so nothing about other members can be learned either way.
        """
        for claim_id in {c.upper() for c in _CLAIM_ID.findall(text)}:
            claim = self.db.get(Claim, claim_id)
            if claim is not None and claim.member_id != own_id:
                self.audit("foreign_claim_reference", note="claim id belongs to another member")

    def _make_plan(self) -> Plan:
        tools = tools_for_role(self.user.role)
        allowed_names = {tool.name for tool in tools}
        messages = [
            llm_router.Message(role="system", content=planner_prompt(tools)),
            *self.history_messages(),
            llm_router.Message(role="user", content=self.masked),
        ]
        for attempt, kind in enumerate(("aux", "main")):
            try:
                text = self.llm(f"plan{'_retry' if attempt else ''}", messages, kind=kind,
                                max_tokens=PLANNER_MAX_TOKENS)  # fmt: skip
            except llm_router.TurnTimeoutError:
                raise
            except llm_router.LlmError:
                # In privacy mode both chains already use the same local provider.
                if attempt or get_settings().privacy_mode:
                    raise
                logger.warning("auxiliary planning unavailable; trying the main chain")
                continue
            plan = parse_plan(text)
            if plan is not None:
                plan.standalone_question = mask_text(
                    plan.standalone_question, self.vault, deny_list=self.deny_list
                ).text
                for request in plan.tools:
                    if request["name"] in allowed_names:
                        request["args"] = mask_value(
                            request["args"], self.vault, deny_list=self.deny_list
                        )
                    else:
                        request.update(name=REJECTED_TOOL_NAME, args={})
                return plan
            logger.warning("planner reply was not usable JSON (attempt %d)", attempt + 1)
        # Both attempts unusable: search the documents, the safest useful default.
        return Plan(
            self.masked,
            "coverage",
            [{"name": "search_plan_documents", "args": {"question": self.masked}}],
        )

    def _plan_and_answer(self, *, detailed: bool, injection_score: float | None) -> Iterator[Event]:
        reuse = detailed and bool(self.state.last_executions)
        if reuse:
            plan = Plan(self.state.last_question, self.state.last_intent or "coverage", [])
            self.executions = list(self.state.last_executions)
            self.trace["plan"] = {"reused_previous_results": True}
        else:
            yield {"type": "stage", "label": "Understanding your question…"}
            self._prefetch_search()
            plan = self._make_plan()
            self.trace["plan"] = {
                "standalone_question": plan.standalone_question,
                "intent": plan.intent,
                "tools": plan.tools,
            }
        self.save_user_message(intent=plan.intent)

        if plan.intent == "manipulation":
            self.audit("input_blocked", category="attack", rules=["planner_judgement"],
                       injection_score=injection_score)  # fmt: skip
            self.trace["input_guard"]["rules"] = ["planner_judgement"]
            self.trace["input_guard"]["allowed"] = False
            yield from self.finish(POLITE_REFUSAL, path="blocked", intent="blocked")
            return
        if plan.intent == "medical_advice":
            self.audit("safety_route", kind=plan.intent)
            yield from self.finish(MEDICAL_ADVICE_REPLY, path="safety_route",
                                   intent=plan.intent, offer_human=True)  # fmt: skip
            return
        if plan.intent == "out_of_scope":
            # Not a safety matter: nothing in the plan documents answers it, so it is
            # reported as "not found" and a person is offered, like any other gap.
            self.audit("out_of_scope")
            yield from self.finish(OUT_OF_SCOPE_REPLY, path="not_found",
                                   intent=plan.intent, offer_human=True)  # fmt: skip
            return

        # [5] safe tool execution
        if not reuse:
            yield from self._run_tools(plan)
        llm_router.remaining_time(self.deadline)

        handoff_reason = next(
            (e.raw.handoff_reason for e in self.executions if e.raw.handoff_reason), None
        )
        search = next((e for e in self.executions if e.name == "search_plan_documents"), None)
        retrieval_conf = search.raw.confidence if search else None
        self.sources = list(search.raw.sources) if search is not None else []
        # Several named services (comparing urgent care with an ER visit) can each
        # run get_plan_benefit; each gets its own citation and label, keyed by the
        # execution so _answer can attach the right one to the right passage.
        for lookup in (e for e in self.executions if e.name == "get_plan_benefit" and e.ok):
            if not lookup.raw.sources:
                continue
            citation = lookup.raw.sources[0]
            label = f"S{len(self.sources) + 1}"
            self._benefit_citation_labels[id(lookup)] = label
            self.sources.append(replace(citation, label=label))
        useful = [e for e in self.executions if e.ok]

        if handoff_reason and len(useful) == 1:
            handoff = self._handoff("member_request")
            yield from self.finish(handoffs.HANDOFF_NOTICE, path="handoff", intent="human",
                                   handoff_id=handoff.id)  # fmt: skip
            return

        record_lookup_failed = (
            plan.intent == "claim"
            and bool(self.executions)
            and not useful
            and all(e.name in RECORD_LOOKUP_TOOLS for e in self.executions)
        )
        if (search is not None and not search.ok and not useful) or record_lookup_failed:
            self.state.low_confidence += 1
            handoff = self._maybe_handoff()
            base = (
                next((e.error for e in self.executions if e.error), NOT_FOUND_SENTENCE)
                if record_lookup_failed
                else NOT_FOUND_SENTENCE
            )
            reply = (
                f"{base} {NOT_FOUND_OFFER}"
                if handoff is None
                else f"{base} {handoffs.HANDOFF_NOTICE}"
            )
            yield from self.finish(reply, path="not_found", intent=plan.intent,
                                   retrieval_conf=retrieval_conf, offer_human=handoff is None,
                                   handoff_id=handoff.id if handoff else None)  # fmt: skip
            return

        # [4] locked answering call, then [6] output guard
        yield {"type": "stage", "label": "Writing your answer…"}
        question = plan.standalone_question or self.masked
        reply_masked, verdict = self._answer(question, detailed=detailed, intent=plan.intent)
        self.trace["output_guard"] = {
            "allowed": verdict.allowed,
            **self.trace["output_guard_attempts"]["final"],
        }
        if not verdict.allowed:
            self.audit("output_blocked", failures=list(verdict.failures))
            yield from self.finish(SAFE_FALLBACK, path="blocked_output", intent=plan.intent,
                                   retrieval_conf=retrieval_conf, offer_human=True)  # fmt: skip
            return

        lowered = reply_masked.lower().replace("\u2019", "'")
        not_found = _is_not_found(reply_masked)
        partial = not not_found and PARTIAL_MARK in lowered
        if not_found:
            self.state.low_confidence += 1
        if (not_found or partial) and plan.intent != "coverage":
            reply_masked = _with_person_offer(reply_masked)
        self.state.last_question = question
        self.state.last_executions = list(self.executions)
        self.state.last_intent = plan.intent

        handoff = self._handoff("member_request") if handoff_reason else self._maybe_handoff()
        if handoff is not None:
            reply_masked = f"{reply_masked}\n\n{handoffs.HANDOFF_NOTICE}"
        yield from self.finish(
            reply_masked,
            path="not_found" if not_found else "answered",
            intent=plan.intent,
            cited=verdict.cited,
            retrieval_conf=retrieval_conf,
            handoff_id=handoff.id if handoff else None,
            offer_human=(not_found or partial) and handoff is None,
        )

    def _searches_own_words(self) -> bool:
        """Whether the documents are searched with the member's own (masked) wording.

        The first message of a conversation already stands alone, so there is
        nothing to rewrite, and the search can start before the planner replies.
        """
        return not self.state.history and 3 <= len(self.masked) <= 400

    def _prefetch_search(self) -> None:
        """Start the likely document search in the background; its result is cached.

        Only local models and the local index are involved, and the text is masked.
        If the planner asks for no search, the result is simply never used.
        """
        member = self.member
        if member is None or not get_settings().search_prefetch or not self._searches_own_words():
            return
        question, plan_id = self.masked, member.plan_id

        def search() -> None:
            from app.rag import answer

            try:
                answer.search(question, plan_id=plan_id, original_question=question)
            except Exception as error:  # the real search reports its own failure
                logger.warning("search prefetch failed: %s", type(error).__name__)

        threading.Thread(target=search, daemon=True).start()

    def _run_tools(self, plan: Plan) -> Iterator[Event]:
        labels = {
            "search_plan_documents": "Checking your plan documents…",
            "get_claim": "Looking up your claim…",
            "list_my_claims": "Looking up your claims…",
            "estimate_cost": "Calculating your estimate…",
            "get_benefits_balance": "Checking your deductible…",
            "explain_codes": "Looking up the codes…",
            "explain_statement": "Reading your statement…",
            "request_human_agent": "Contacting the care team…",
            "draft_appeal_letter": "Drafting your appeal letter…",
            "find_provider": "Finding providers…",
            "get_my_refills": "Checking your refills…",
            "get_plan_benefit": "Checking your plan's benefit…",
            "before_visit": "Preparing your visit checklist…",
        }
        ctx = ToolContext(
            db=self.db, user=self.user, member=self.member, vault=self.vault,
            deny_list=self.deny_list, conversation_id=self.conversation.id,
            original_question=self.masked,
        )  # fmt: skip
        stage = time.perf_counter()
        # Deduplicate before reserving space for supporting evidence.
        unique: dict[str, dict[str, Any]] = {}
        for request in plan.tools:
            name = request["name"]
            key = name
            if name == "estimate_cost" and plan.intent == "cost":
                from app.tools.cost_estimator import EstimateArgs

                network = EstimateArgs._normalise_network(request["args"].get("network"))
                if network in ("in_network", "out_of_network"):
                    key = f"{name}:{network}"
            elif name == "get_plan_benefit":
                # Keyed by name alone, a second named service (comparing urgent
                # care with an ER visit) would silently overwrite the first.
                service = str((request.get("args") or {}).get("service", "")).strip().lower()
                key = f"{name}:{service}"
                # The planner often asks for one network only. The answer must state both,
                # and a model that never saw the other one tends to guess it.
                request["args"] = {**(request.get("args") or {}), "network": None}
            unique.setdefault(key, request)
        requests = list(unique.values())
        names = {request["name"] for request in requests}
        question = (plan.standalone_question or self.masked)[:400]
        if self._searches_own_words():
            question = self.masked
            for request in requests:
                if request["name"] == "search_plan_documents":
                    request["args"] = {**(request.get("args") or {}), "question": question}
        if (
            plan.intent == "coverage"
            and names & {"get_plan_benefit", "search_plan_documents"}
            and not APPEAL_GUIDANCE.search(question)
        ):
            # A comparison names two services, and the planner sometimes looks up one or
            # only searches. The filed rule is exact, so it is read alongside the page.
            from app.tools.plan_benefits import unasked_benefits

            looked_up = [
                str((r.get("args") or {}).get("service", ""))
                for r in requests
                if r["name"] == "get_plan_benefit"
            ]
            for benefit in unasked_benefits(self.masked, looked_up):
                if len(requests) < MAX_TOOLS_PER_MESSAGE:
                    requests.append({"name": "get_plan_benefit", "args": {"service": benefit}})
                    self.trace["benefit_lookup_added"] = True
        search_question = ""
        if "search_plan_documents" not in names and len(requests) < MAX_TOOLS_PER_MESSAGE:
            if plan.intent == "cost" and "estimate_cost" in names:
                search_question = question
            elif (
                plan.intent == "claim"
                and "get_claim" in names
                and "explain_statement" not in names
                and _EOB_QUESTION.search(f"{self.masked} {question}")
            ):
                search_question = "What is an Explanation of Benefits (EOB)? Is it a bill?"
                if _DENIED_NEXT_STEP.search(f"{self.masked} {question}"):
                    search_question += " What is the deadline to appeal a denied claim?"
            elif (
                plan.intent == "claim"
                and "get_claim" in names
                and _CLAIM_PLACEHOLDER.search(self.masked)
                and APPEAL_GUIDANCE.search(f"{self.masked} {question}")
            ):
                search_question = (
                    "What is the deadline to file an internal appeal of a denied claim?"
                )
            elif (
                plan.intent == "coverage"
                and "get_plan_benefit" in names
                and _DOCUMENT_DETAIL.search(f"{self.masked} {question}")
            ) or (
                "get_benefits_balance" in names
                and asks_plan_deductible(f"{self.masked} {question}")
            ):
                search_question = question
        if plan.intent == "cost" and "estimate_cost" not in names:
            # A rate alone invites the model to do the arithmetic; the calculator does it.
            asked: dict[str, Any] = next(
                (r["args"] for r in requests if r["name"] == "get_plan_benefit"), {}
            )
            if asked.get("service") and len(requests) < MAX_TOOLS_PER_MESSAGE:
                estimate = {"procedure": asked["service"], "network": asked.get("network")}
                requests.append({"name": "estimate_cost", "args": estimate})
                self.trace["cost_estimate_added"] = True
        if len(search_question) >= 3:
            requests.append(
                {"name": "search_plan_documents", "args": {"question": search_question}}
            )
            self.trace["supporting_document_search_added"] = True

        for request in requests:
            name = request["name"]
            yield {"type": "stage", "label": labels.get(name, "Working…")}
            args = request.get("args")
            if name == "draft_appeal_letter":
                args = self._pin_appeal_claim(args)
            with self._provider_stage(name):
                execution = execute(name, args, ctx)
            self.executions.append(execution)
            self.audit("tool_call", tool=name, ok=execution.ok, ms=execution.ms,
                       error=execution.error[:120])  # fmt: skip
            if execution.error == "The tool could not complete the request.":
                self.state.failed_tools += 1

        benefit_call = next((e for e in self.executions if e.name == "get_plan_benefit"), None)
        if (
            benefit_call is not None
            and not benefit_call.ok
            and plan.intent == "coverage"
            and "search_plan_documents" not in names
        ):
            # get_plan_benefit could not pin the service to one priced row (ambiguous
            # between benefit categories, or not matched at all). That says nothing
            # about whether the service is covered at all -- a whole-category
            # exclusion in the plan's own documents can still settle the question,
            # so check there before leaving the member with only the lookup's error.
            yield {"type": "stage", "label": labels["search_plan_documents"]}
            with self._provider_stage("search_plan_documents"):
                fallback = execute("search_plan_documents", {"question": question}, ctx)
            self.executions.append(fallback)
            self.audit("tool_call", tool="search_plan_documents", ok=fallback.ok,
                       ms=fallback.ms, error=fallback.error[:120])  # fmt: skip
            self.trace["supporting_document_search_added"] = True
        self.timed("tools", stage)

    def _pin_appeal_claim(self, args: Any) -> Any:
        """Appeal the claim the member named, not the one the model picked.

        The "Draft an appeal letter?" chip sends the denied claim's id. With
        other claims in the conversation history the planner sometimes passed
        a different placeholder and the tool answered "not denied". When the
        member's message names exactly one claim, that claim is used. This only
        chooses among the member's own words; the tool still checks ownership.
        """
        named = set(_CLAIM_PLACEHOLDER.findall(self.masked))
        if len(named) != 1:
            return args
        pinned = dict(args) if isinstance(args, dict) else {}
        claim_ref = named.pop()
        if pinned.get("claim_ref") != claim_ref:
            self.trace["appeal_claim_pinned"] = {
                "model": pinned.get("claim_ref"),
                "used": claim_ref,
            }
        pinned["claim_ref"] = claim_ref
        pinned.pop("which", None)
        return pinned

    def _answer(self, question: str, *, detailed: bool, intent: str) -> tuple[str, OutputVerdict]:
        results: dict[str, Any] = {}
        passages: list[dict[str, Any]] = []
        for execution in self.executions:
            payload = _answer_tool_payload(execution)
            if execution.name == "search_plan_documents":
                passages = payload.pop("passages", [])
                payload.pop("searched_for", None)
                if execution.ok and not payload:
                    continue
            if execution.name == "get_plan_benefit":
                benefit_passages = payload.pop("passages", [])
                label = self._benefit_citation_labels.get(id(execution))
                if benefit_passages and label:
                    passages += [{**p, "label": label} for p in benefit_passages]
            if (
                execution.name in ("estimate_cost", "get_plan_benefit")
                and execution.name in results
            ):
                previous = results[execution.name]
                if isinstance(previous, list):
                    previous.append(payload)
                else:
                    results[execution.name] = [previous, payload]
            else:
                results[execution.name] = payload
        parts = [f"Member's question: {question}"]
        if self.masked and self.masked != question:
            parts.append(f"Original wording: {self.masked}")
        evidence = results.get("search_plan_documents", {}).get("evidence_by_topic", {})
        search = next((e for e in self.executions if e.name == "search_plan_documents"), None)
        gap_required = bool(
            intent == "coverage" and search and search.ok and search.raw.answerable is False
        )
        if gap_required:
            parts.append(
                "The retrieved evidence does not settle coverage. "
                "Use the uncertainty format. Inspect marked own-plan evidence "
                "for directly relevant related provisions. If a related provision "
                "helps explain the uncertainty, select its exact marked unit "
                "using UNCERTAIN NOT_FOUND. Select it only if its specific scope "
                "helps explain the question. A broad category, shared word or different "
                "treatment alone is insufficient."
            )
        claim = results.get("get_claim", {}).get("claim", {})
        claim_summary = claim.get("verified_claim_summary", {})
        claim_ref = claim_summary.get("claim_id")
        denial_code = claim_summary.get("denial_code")
        requested = f"{self.masked} {question}"
        named_denial = bool(
            intent == "claim"
            and isinstance(claim_ref, str)
            and isinstance(denial_code, str)
            and claim_ref in self.masked
            and APPEAL_GUIDANCE.search(requested)
        )
        appeal_label = evidence.get("internal appeal deadline") if named_denial else None
        if named_denial:
            parts.append(
                f"Keep the verified claim reference {claim_ref} and exact denial code {denial_code} in the reply."
            )
            if appeal_label:
                parts.append(
                    f"Cite [{appeal_label}] when giving the applicable general appeal deadline."
                )
        asks_eob = (
            intent == "claim" and _EOB_QUESTION.search(requested) and "eob_availability" in claim
        )
        eob_label = evidence.get("EOB purpose") if asks_eob else None
        qualified_eob = eob_label and any(
            passage["label"] == eob_label and _QUALIFIED_EOB.search(passage["text"])
            for passage in passages
        )
        if asks_eob:
            parts.append("Answer EOB availability from the claim record as its own statement.")
            if eob_label:
                parts.append(
                    f"Separately explain what an EOB does using [{eob_label}] and keep its qualifications."
                )
        if results:
            parts.append(
                "<tool_results>\n"
                + json.dumps(results, separators=(",", ":"), default=str)
                + "\n</tool_results>"
            )
        units: dict[str, _EvidenceUnit] = {}
        benefits: tuple[str, ...] = ()
        if intent == "coverage":
            benefits = tuple(
                rule["benefit"]
                for rule in results.get("search_plan_documents", {}).get(
                    "verified_benefit_rules", []
                )
            )
            passages, units = _coverage_context(passages, f"{requested} {' '.join(benefits)}")
        context = _context_block(self.sources, passages)
        required, scope = _partial_evidence(
            units, results.get("search_plan_documents", {}), requested
        )
        required = [
            ref
            for ref in required
            if _applicable_gap_unit(units[ref], requested, benefits, related=False)
        ]
        if required:
            parts.append("Use UNCERTAIN PARTIAL with " + ", ".join(required) + ". " + scope)
        if context:
            parts.append(context)
        if passages and get_settings().trace_passages:
            # The masked context exactly as the answering model received it.
            # Off by default; the evaluation's faithfulness judge turns it on.
            self.trace["passages"] = passages
        system = answer_prompt(detailed=detailed)
        tone = sentiment.tone_instruction(self.trace.get("signals", {}).get("mood", ""))
        if tone:
            system = f"{system}\n- {tone}"
        base = [llm_router.Message(role="system", content=system), *self.history_messages()]
        user_message = llm_router.Message(role="user", content="\n\n".join(parts))
        labels = [s.label for s in self.sources]
        # What the model answered from, minus the system prompt: figures in the
        # reply must be found here (output guard "figure_not_in_sources").
        grounding_evidence = "\n".join(m.content for m in [*base[1:], user_message])
        urls = [s.url for s in self.sources] + [
            str(v) for e in self.executions for v in _urls_in(e.result)
        ]
        plan_text = "\n".join(
            str(p["text"]) for p in passages if p.get("evidence_scope") == "member_plan"
        )
        plan_labels = {p["label"] for p in passages if p.get("evidence_scope") == "member_plan"}
        needs_plan_evidence = (
            bool(passages)
            and intent == "coverage"
            and bool(_PLAN_SPECIFIC.search(f"{self.masked} {question}"))
        )

        verified = self._verified_results(results, passages)

        looked_up = [
            row for row in verified if any(e.ok and e.name == row[0] for e in self.executions)
        ]
        excluded = _named_exclusion(units, requested) if intent == "coverage" else None
        silence = (
            completeness.authorization_silence(
                requested, verified, {str(p["label"]): str(p["text"]) for p in passages}
            )
            if intent == "coverage"
            else ""
        )

        def finish_reply(reply: str) -> str:
            """Add the verified facts the draft left out, and the source it relied on."""
            if not verified or _is_clarifying_question(reply):
                return reply
            if _is_not_found(reply):
                providers = completeness.provider_list(verified) if not labels else ""
                if providers:
                    return providers
                # "Not found" is wrong while the member's own record is in hand.
                known = completeness.missing_facts("", requested, looked_up, intent=intent)
                if not silence and not known:
                    return reply
                unsettled = silence or _DOCUMENT_DETAIL.search(requested)
                reply = _with_person_offer(PARTIAL_SENTENCE) if unsettled else RECORDS_ONLY_LINE
            missing = completeness.missing_facts(reply, requested, verified, intent=intent)
            if silence and "limitations and exceptions" not in reply.lower():
                missing.insert(0, silence)
            if missing:
                self.trace["verified_facts_added"] = len(missing)
                offer = f"\n\n{OFFER_PERSON_LINE}"
                if reply.endswith(offer):
                    return completeness.append_missing(reply.removesuffix(offer), missing) + offer
            return completeness.append_missing(reply, missing)

        def check(reply: str, *, keep_gap: bool = False) -> tuple[str, OutputVerdict]:
            self.trace.pop("verified_facts_added", None)
            reply = _drop_field_names(normalise_citations(reply))
            if not any(row[0] == "draft_appeal_letter" for row in verified):
                # Download steps belong only beside a letter that exists.
                reply = _LETTER_STEPS.sub("", reply)
            if intent == "coverage":
                reply = _repair_gap_format(reply)
            elif _is_bare_gap(reply):
                # Only coverage replies select evidence. Anywhere else the notice means
                # "no answer", so show the member's own record, or say so in words.
                records = finish_reply(RECORDS_ONLY_LINE) if looked_up else RECORDS_ONLY_LINE
                reply = records if records != RECORDS_ONLY_LINE else NOT_FOUND_SENTENCE
            elif _is_not_found(reply) and any(row[0] == "estimate_cost" for row in looked_up):
                # A decline in front of a calculated cost contradicts the cost below it.
                rest = _DECLINES.sub("", reply).strip()
                reply = rest if "$" in rest else reply
            proposed_gap = intent == "coverage" and reply.lstrip().upper().startswith("UNCERTAIN")
            if not proposed_gap and _UNIT_CITATION.search(reply):
                # In prose only an actual selectable unit can become its registered page.
                refs = _UNIT_CITATION.findall(reply)
                if any(ref not in units or units[ref].label not in labels for ref in refs):
                    return reply, OutputVerdict(False, ("citation_not_retrieved",), ())
                reply = _UNIT_CITATION.sub(lambda m: f"[{units[m[0]].label}]", reply)
            legacy_gap = _is_not_found(reply) or PARTIAL_MARK in reply.lower().replace(
                "\u2019", "'"
            )
            needs_citation = (
                bool(labels) and intent == "coverage" and not (proposed_gap or _is_not_found(reply))
            )
            if not (proposed_gap or legacy_gap):
                if completeness.contradicts_plan_record(reply, verified):
                    return reply, OutputVerdict(False, ("contradicts_plan_record",), ())
                if completeness.contradicts_estimate(reply, verified):
                    return reply, OutputVerdict(False, ("contradicts_estimate",), ())
                if completeness.rewrites_letter(reply, verified):
                    return reply, OutputVerdict(False, ("rewrites_letter",), ())
                if completeness.unsupported_authorization_claim(reply, plan_text):
                    return reply, OutputVerdict(False, ("unsupported_authorization_claim",), ())
                completed = finish_reply(reply)
                # A draft that cites nothing may only borrow a citation when every
                # figure in it already matched the record; otherwise it is redrafted.
                if (
                    not needs_citation
                    or _CITED.search(reply)
                    or completeness.HEADING not in completed
                ):
                    reply = completed
            verdict = check_output(
                reply, vault=self.vault, canary=CANARY, source_labels=labels,
                source_urls=urls, require_citation=needs_citation, evidence=grounding_evidence,
                markers_allowed=proposed_gap,
            )  # fmt: skip
            if verdict.allowed and intent == "coverage":
                if proposed_gap:
                    rendered = _render_coverage_gap(
                        reply,
                        units,
                        question=requested,
                        benefits=benefits,
                        required=tuple(required),
                        scope=scope,
                    )
                    if rendered is None:
                        return reply, OutputVerdict(False, ("unsupported_plan_gap",), verdict.cited)
                    if _is_not_found(rendered):
                        # "Not in your plan documents" is wrong when nothing was looked
                        # up there and the provider directory did return a list.
                        providers = completeness.provider_list(verified) if not labels else ""
                        rendered = providers or rendered
                    rendered = finish_reply(rendered)
                    return rendered, check_output(
                        rendered, vault=self.vault, canary=CANARY, source_labels=labels,
                        source_urls=urls,
                        # Records come from the database, so they need no page.
                        require_citation=bool(labels) and not _is_not_found(rendered)
                        and completeness.HEADING not in rendered,
                    )  # fmt: skip
                if legacy_gap or keep_gap or gap_required or required:
                    return reply, OutputVerdict(False, ("unsupported_plan_gap",), verdict.cited)
                if _has_visit_count(reply):
                    # A page citation can refer to several unrelated benefits. Require
                    # a complete, separately cited row including all its qualifiers.
                    unquoted = []
                    for line in reply.splitlines():
                        quote = _PLAN_QUOTE.fullmatch(line.strip())
                        if quote and any(
                            (unit.text, unit.label) == quote.groups() for unit in units.values()
                        ):
                            continue
                        unquoted.append(line)
                    if _has_visit_count("\n".join(unquoted)):
                        return reply, OutputVerdict(
                            False, ("unsupported_visit_limit",), verdict.cited
                        )
                # Appeal deadlines are federal rules that bind every plan, so the shared
                # page that states them settles an appeal question by itself.
                settled_by = plan_labels | (
                    {evidence.get("internal appeal deadline")}
                    if APPEAL_GUIDANCE.search(requested)
                    else set()
                )
                if needs_plan_evidence and not settled_by.intersection(verdict.cited):
                    return reply, OutputVerdict(False, ("unsettled_plan_question",), verdict.cited)
            if (
                verdict.allowed
                and named_denial
                and (
                    claim_ref not in reply
                    or denial_code not in reply
                    or (appeal_label and appeal_label not in verdict.cited)
                )
            ):
                return reply, OutputVerdict(
                    False, ("missing_verified_denial_details",), verdict.cited
                )
            if (
                verdict.allowed
                and eob_label
                and (
                    eob_label not in verdict.cited
                    or (qualified_eob and not _QUALIFIED_EOB.search(reply))
                )
            ):
                return reply, OutputVerdict(
                    False, ("missing_sourced_eob_explanation",), verdict.cited
                )
            return reply, verdict

        def attempt_metadata(verdict: OutputVerdict) -> dict[str, list[str]]:
            return {
                "failures": list(verdict.failures),
                "cited": [label for label in verdict.cited if label in labels],
            }

        reply = self.llm("answer", [*base, user_message], kind="main", max_tokens=ANSWER_MAX_TOKENS)
        reply, verdict = check(reply)
        first = attempt_metadata(verdict)
        self.trace["output_guard_attempts"] = guard_attempts_metadata({"first": first})
        if not verdict.allowed:
            # One corrective retry; the failed reply is never shown.
            correction_text = (
                "Your previous reply broke these rules: "
                + ", ".join(verdict.failures)
                + ". Rewrite it following every rule: use placeholders exactly as given, "
                "use only supplied evidence (every amount, percentage and day count must appear "
                "in the tool results or <context>), no medical advice, no links or images."
            )
            keep_gap = intent == "coverage" and (
                reply.lstrip().upper().startswith("UNCERTAIN")
                or _is_not_found(reply)
                or PARTIAL_MARK in reply.lower().replace("\u2019", "'")
                or gap_required
            )
            if intent == "coverage":
                correction_text += " " + COVERAGE_UNCERTAINTY
                if required:
                    correction_text += " Retain the verified partial evidence: " + ", ".join(
                        required
                    )
                if "unsupported_visit_limit" in verdict.failures:
                    correction_text += (
                        " Use only a complete marked row for the requested service's limit."
                        " Omit unrelated limits and retain supported cost sharing."
                    )
                if keep_gap:
                    correction_text += (
                        " Keep the question unresolved and use this uncertainty format."
                    )
                elif "unsettled_plan_question" in verdict.failures:
                    correction_text += (
                        " A plan-specific conclusion requires a citation to the member's plan."
                    )
            if "internal_marker" in verdict.failures and not keep_gap:
                correction_text += (
                    " Use the uncertainty format by itself or plain sentences, never both."
                    if intent == "coverage"
                    else " Answer in plain sentences for the member. Do not write codes such as"
                    " UNCERTAIN, NOT_FOUND or evidence unit labels."
                )
            if "missing_verified_denial_details" in verdict.failures:
                correction_text += " Include the verified claim reference, exact denial code, and supplied appeal citation when available."
            if "missing_sourced_eob_explanation" in verdict.failures:
                correction_text += " Cite the EOB explanation separately from its availability. Quote any qualified wording as supplied."
            if "unsupported_authorization_claim" in verdict.failures:
                correction_text += (
                    " The plan evidence does not say that prior authorization is not needed."
                    " Say that it does not state a requirement, not that there is none."
                )
            if "rewrites_letter" in verdict.failures:
                correction_text += (
                    " The letter is already drafted and shown below your answer. Do not write"
                    " any part of it. Name the claim, what the letter asks for and the deadline."
                )
            if "contradicts_estimate" in verdict.failures:
                correction_text += (
                    " The estimate shows an amount the member pays. Money that goes toward the"
                    " deductible is paid by the member, so never say they owe nothing."
                )
            if "contradicts_plan_record" in verdict.failures:
                correction_text += (
                    " The plan record covers this service in network. Report its in-network and"
                    " out-of-network rules separately and exactly."
                )
            invented = ungrounded_figures(reply, grounding_evidence)
            if invented:
                correction_text += (
                    " These figures are not in the evidence, so leave them out: "
                    + ", ".join(dict.fromkeys(invented))
                    + "."
                )
            correction = llm_router.Message(role="user", content=correction_text)
            self.trace["output_guard_first_attempt"] = list(verdict.failures)
            reply = self.llm(
                "answer_retry",
                [
                    *base,
                    user_message,
                    llm_router.Message(role="assistant", content="(withheld)"),
                    correction,
                ],
                kind="main",
                max_tokens=ANSWER_MAX_TOKENS,
            )
            reply, verdict = check(reply, keep_gap=keep_gap)
            # Both drafts said "not found" and only broke its format: say just that.
            declined = (
                intent == "coverage"
                and first["failures"] == ["unsupported_plan_gap"]
                and verdict.failures == ("unsupported_plan_gap",)
                and _is_not_found(reply)
                and not _CITED.search(reply)
            )
            on_record = bool(silence or excluded or declined) or any(
                e.ok and e.name != "search_plan_documents" for e in self.executions
            )
            if on_record and not verdict.allowed and set(verdict.failures) <= _QUALITY_FAILURES:
                # Both drafts were withheld for quality, not safety, and a lookup returned the
                # member's record: show that. After a search alone the reply stays withheld.
                draft = "UNCERTAIN NOT_FOUND" if intent == "coverage" else RECORDS_ONLY_LINE
                fallback, checked = check(draft)
                if checked.allowed and fallback != RECORDS_ONLY_LINE:
                    self.trace["records_only_fallback"] = True
                    reply, verdict = fallback, checked
        self.trace["output_guard_attempts"] = guard_attempts_metadata(
            {"first": first, "final": attempt_metadata(verdict)}
        )
        return reply.strip(), verdict

    def _verified_results(
        self, results: dict[str, Any], passages: list[dict[str, Any]]
    ) -> list[tuple[str, dict[str, Any], str]]:
        """Successful tool results with the label of the plan page that supports each."""
        verified = []
        for execution in self.executions:
            if not execution.ok:
                continue
            label = self._benefit_citation_labels.get(id(execution), "")
            verified.append((execution.name, execution.result, label))
        search = results.get("search_plan_documents", {})
        topics = search.get("evidence_by_topic", {})
        looked_up = any(name == "get_plan_benefit" for name, _, _ in verified)
        rules: dict[str, list[dict[str, Any]]] = {}
        if not looked_up:
            for rule in search.get("verified_benefit_rules", []):
                rules.setdefault(rule["benefit"], []).append(rule)
        for benefit, tiers in rules.items():
            # Only a benefit whose own row is among the passages can be cited.
            if label := topics.get(benefit):
                row = {"service_asked": benefit, "plan_benefit": benefit, "rules": tiers}
                verified.append(("get_plan_benefit", row, label))
        deadline = topics.get("internal appeal deadline")
        cited = next((p for p in passages if p["label"] == deadline), None)
        if cited and re.search(r"\b180\s+days\b", str(cited["text"])):
            appeal = {"appeal_source": deadline}
            for page in (cited, *passages):
                if decision := _APPEAL_DECISION.search(str(page["text"])):
                    cells = [" ".join(c.split()) for c in decision[0].split("|")]
                    appeal["appeal_decision"] = ": ".join(c for c in cells if c)
                    appeal["decision_source"] = str(page["label"])
                    break
            verified = [
                (name, {**payload, **appeal}, label)
                if name == "get_claim"
                else (name, payload, label)
                for name, payload, label in verified
            ]
        return verified

    def _handoff(self, trigger: str) -> Any:
        turns = [*self.state.history, ("user", self.masked)]
        attempts: list[llm_router.AttemptTiming] = []
        try:
            # If the budget has elapsed, the handoff service can still queue
            # the request with its existing fallback summary.
            with llm_router.turn_scope(self.deadline, attempts):
                handoff = handoffs.create_handoff(
                    self.db, conversation=self.conversation, trigger=trigger, turns=turns
                )
        finally:
            self.provider_attempts.extend({"stage": "handoff", **attempt} for attempt in attempts)
        self.audit("handoff", trigger=trigger, handoff_id=handoff.id)
        return handoff

    def _maybe_handoff(self) -> Any | None:
        """Create a handoff when one of the automatic triggers has been reached."""
        if handoffs.open_handoff(self.db, self.conversation.id) is not None:
            return None
        if self.state.low_confidence >= handoffs.LOW_CONFIDENCE_LIMIT:
            return self._handoff("low_confidence_twice")
        if self.state.failed_tools >= handoffs.FAILED_TOOL_LIMIT:
            return self._handoff("tool_failures")
        if sentiment.should_escalate(self.state.frustration):
            return self._handoff("frustration")
        return None


def _urls_in(value: Any) -> Iterator[str]:
    """Every URL-valued string in a tool result (they extend the link allowlist)."""
    if isinstance(value, str):
        if value.startswith("http"):
            yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _urls_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from _urls_in(item)


def _observed(events: Iterator[Event], log: privacy_receipt.OutgoingLog) -> Iterator[Event]:
    """Record every AI request made while ``events`` runs, for the privacy receipt.

    The observer is set around each step rather than once, because a streaming
    response may resume the generator on a different worker thread.
    """
    while True:
        token = llm_router.observe(log.record)
        try:
            event = next(events)
        except StopIteration:
            return
        finally:
            llm_router.stop_observing(token)
        yield event


def handle_message(
    db: Session, *, user: User, conversation: Conversation, text: str, detailed: bool = False
) -> Iterator[Event]:
    """Run one message through every gateway layer.

    Args:
        db: Database session.
        user: The logged-in user, loaded from the verified session.
        conversation: A conversation owned by that user.
        text: The message exactly as received.
        detailed: True for "Tell me more": a longer answer from the same results.

    Yields:
        ``stage`` events while working, ``delta`` events carrying the validated
        reply in pieces, then one ``done`` event with the reply, its sources and
        the pipeline trace.
    """
    run = _Run(db, user, conversation, text)
    try:
        yield from _observed(run.run(detailed=detailed), run.outgoing)
    except Exception:
        logger.exception("gateway failed on a message")
        db.rollback()
        yield {
            "type": "done", "message_id": None, "conversation_id": conversation.id,
            "reply": SAFE_FALLBACK, "path": "error", "intent": None, "sources": [],
            "handoff_id": None, "offer_human": True, "can_expand": False, "suggestions": [],
            "trace": {},
        }  # fmt: skip
