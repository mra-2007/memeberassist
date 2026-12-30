"""Verified-facts check: what an answer left out of its own tool results.

A rule-based step, not AI. A language model writes the answer, and on some runs
it drops a figure it was given: the denial code, the out-of-network rule, the
second missing document. The tool results are already verified and masked, so
this module compares them with the reply and lists, word for word from those
results, the facts the question called for and the reply does not state.

The gateway appends the list under a plain heading. Nothing here calculates,
interprets or guesses: every line restates one field of one successful tool
result, and the finished reply still passes the output guard.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

#: Added when the reply states the figures correctly but not where they come from.
SOURCE_LINE = "These cost-sharing figures are in your Summary of Benefits and Coverage"
HEADING = "From your plan and claim records:"

_OUT_OF_NETWORK = re.compile(
    r"\b(?:out[- ]of[- ]network|non[- ]network|outside (?:the|your) network)\b", re.I
)
_IN_NETWORK = re.compile(r"\bin[- ]network\b", re.I)
_NOT_COVERED = re.compile(
    r"\b(?:not (?:be )?covered|(?:is|are)n't covered|no coverage|not cover|(?:does|do|will)n't cover|"
    r"won't cover|excluded|plan pays (?:nothing|\$0)|(?:full|entire|whole) (?:cost|bill|amount|price))\b",
    re.I,
)
_STATUS_QUESTION = re.compile(
    r"\b(?:status|details?|processed|information|look(?: ?up)?|check|show)\b", re.I
)
_NEXT_STEP_QUESTION = re.compile(
    r"\b(?:appeals?|next steps?|what (?:can|should|do) i|what now|options)\b", re.I
)
_FIGURE = re.compile(r"\$\s?[\d,]+(?:\.\d+)?|\d+(?:\.\d+)?\s?%")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    {"a", "an", "and", "the", "of", "for", "to", "in", "on", "or", "at", "from", "with", "about",
     "your", "my", "least", "recent", "record", "records", "services", "service", "care", "visit",
     "visits", "outpatient", "professional", "treat", "injury", "illness"}
)  # fmt: skip


@dataclass(frozen=True)
class Fact:
    """One verified fact and whether the reply already states it."""

    text: str
    stated: bool


def _plain(text: str) -> str:
    """Lower-case text without emphasis marks or typographic hyphens and quotes."""
    text = re.sub(r"[*`]", "", text)
    text = re.sub(r"[\u2010-\u2015]", "-", text).replace("\u2019", "'")
    return " ".join(text.lower().split())


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}


def _names(reply: str, text: str) -> bool:
    """Whether the reply mentions the thing ``text`` names, allowing plurals."""
    said = _WORD.findall(reply)
    return any(
        any(s.startswith(w[:6]) or w.startswith(s) for s in said if len(s) > 1)
        for w in _words(text)
    )


def _figures(text: str) -> set[str]:
    values = set()
    for match in _FIGURE.findall(text):
        value = match.replace(" ", "").replace(",", "")
        values.add(re.sub(r"\.0+(?=%|$)", "", value))
    return values


def _describes(reply: str, text: str, share: float = 0.6) -> bool:
    """Whether most of the content words of ``text`` appear in the reply."""
    wanted = _words(text)
    if not wanted:
        return True
    said = {w[:5] for w in _WORD.findall(reply)}
    return sum(1 for w in wanted if w[:5] in said) >= share * len(wanted)


def _segments(reply: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+|\n+", reply) if s.strip()]


def rule_text(rule: dict[str, Any]) -> str:
    """One filed cost-sharing rule in member wording; empty when it has no rate."""
    if rule.get("covered") is False:
        return "not covered"
    if rule.get("cost_sharing_type") == "no_charge":
        return "no charge"
    parts = []
    if rule.get("copay"):
        parts.append(f"{rule['copay']} copay")
    if rule.get("coinsurance"):
        parts.append(f"{rule['coinsurance']} coinsurance")
    if not parts:
        return ""
    return " and ".join(parts) + (" after the deductible" if rule.get("after_deductible") else "")


def _states_rule(reply: str, rule: dict[str, Any], text: str) -> bool:
    outside = rule.get("network") == "out_of_network"
    if text == "not covered":
        if outside:
            # Accept the network in one sentence and the exclusion in the next.
            parts = _segments(reply)
            return any(
                _OUT_OF_NETWORK.search(part) and _NOT_COVERED.search(" ".join(parts[i : i + 2]))
                for i, part in enumerate(parts)
            )
        return bool(_NOT_COVERED.search(reply))
    if text == "no charge":
        return bool(re.search(r"\bno (?:charge|cost)\b|\bfree\b|\$0\b|\b0%", reply))
    if not _figures(text) <= _figures(reply):
        return False
    if outside and not _OUT_OF_NETWORK.search(reply):
        return False
    return "deductible" in reply or not rule.get("after_deductible")


def benefit_facts(
    reply: str, lookups: Iterable[tuple[str, str, list[dict[str, Any]], str]]
) -> list[Fact]:
    """Cost sharing in both networks for each service the question named.

    Args:
        reply: The reply in plain lower-case form.
        lookups: ``(service asked, plan benefit, rules, source label)`` rows.
    """
    rows = list(lookups)
    facts = []
    for service, benefit, rules, label in rows:
        scope = reply
        if len(rows) > 1:
            # Two services compared: each needs its own rule, not the other's.
            named = [s for s in _segments(reply) if _names(s, f"{service} {benefit}")]
            scope = " ".join(named)
        cite = f" [{label}]" if label else ""
        for rule in rules:
            text = rule_text(rule)
            if not text:
                continue
            network = "out of network" if rule.get("network") == "out_of_network" else "in network"
            covered = "" if text == "not covered" else "covered, "
            facts.append(
                Fact(
                    f"{benefit}, {network}: {covered}{text}{cite}.",
                    _states_rule(scope, rule, text),
                )
            )
    return facts


def _pa_facts(reply: str, request: dict[str, Any], *, documents: bool) -> list[Fact]:
    name = str(request.get("pa_id") or "")
    status = str(request.get("status") or "").replace("_", " ").lower()
    if not name or not status:
        return []
    procedure = str(request.get("procedure") or "")
    facts = [
        Fact(
            f"Prior authorization request {name}"
            + (f" ({procedure})" if procedure else "")
            + f": {status}.",
            status in reply
            and (name.lower() in reply or "prior auth" in reply)
            and (not procedure or _names(reply, procedure)),
        )
    ]
    if documents:
        facts += [
            Fact(f"Still missing from {name}: {item}.", _describes(reply, str(item)))
            for item in request.get("missing_items") or []
        ]
    return facts


def claim_facts(
    reply: str,
    claim: dict[str, Any],
    question: str,
    appeal_source: str = "",
    appeal_decision: str = "",
    decision_source: str = "",
) -> list[Fact]:
    """The parts of one claim record that this question asks about."""
    name = str(claim.get("claim_id") or "")
    status = str(claim.get("status") or "").lower()
    if not name or not status:
        return []
    facts = [Fact(f"Claim {name}: {status}.", status in reply)]
    code, reason = claim.get("denial_code"), claim.get("denial_reason")
    if code:
        facts.append(
            Fact(
                f"Denial code: {code}" + (f" ({str(reason).rstrip('.')})." if reason else "."),
                str(code).lower() in reply,
            )
        )
    asks_next = bool(_NEXT_STEP_QUESTION.search(question))
    if _STATUS_QUESTION.search(question) and not asks_next:
        date, procedure = claim.get("service_date"), claim.get("procedure_code")
        if date:
            facts.append(Fact(f"Date of service: {date}.", _states_date(reply, str(date))))
        if procedure:
            facts.append(
                Fact(
                    f"Procedure: {procedure}"
                    + (f", {claim['procedure']}." if claim.get("procedure") else "."),
                    str(procedure) in reply,
                )
            )
        if claim.get("you_owe"):
            facts.append(
                Fact(
                    f"Your responsibility on this claim: {claim['you_owe']}.",
                    _figures(str(claim["you_owe"])) <= _figures(reply),
                )
            )
    if asks_next and status == "denied":
        if claim.get("appeal_deadline"):
            facts.append(
                Fact(
                    str(claim["appeal_deadline"])
                    + (f" [{appeal_source}]" if appeal_source else ""),
                    bool(re.search(r"\b180[- ]days?\b", reply))
                    and (not appeal_source or f"[{appeal_source.lower()}]" in reply),
                )
            )
        if appeal_source and appeal_decision:
            facts.append(
                Fact(
                    f'Once you appeal: "{appeal_decision}" [{decision_source or appeal_source}]',
                    bool(re.search(r"\b60[- ]days?\b", reply)),
                )
            )
        requests = claim.get("pending_authorizations_for_same_procedure") or []
        for request in requests[:1]:
            facts += _pa_facts(reply, request, documents=True)
    return facts


def _states_date(reply: str, iso: str) -> bool:
    if iso in reply:
        return True
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", iso)
    if not match:
        return True
    year, month, day = match.groups()
    name = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")[
        int(month) - 1
    ]
    return bool(
        re.search(rf"\b{name}[a-z]*\.? {int(day)}(?:st|nd|rd|th)?,? {year}\b", reply)
        or re.search(rf"\b{int(month)}/{int(day)}/{year}\b", reply)
    )


def estimate_facts(reply: str, estimate: dict[str, Any], question: str) -> list[Fact]:
    """The price, the member's share and the rule behind one cost estimate."""
    facts = []
    network = "out of network" if estimate.get("network") == "out_of_network" else "in network"
    benefit = str(estimate.get("plan_benefit") or "This service")
    if estimate.get("covered") is False:
        rule = {"network": estimate.get("network"), "covered": False}
        facts.append(
            Fact(
                f"{benefit}, {network}: not covered, so there is no plan estimate.",
                _states_rule(reply, rule, "not covered"),
            )
        )
        note = estimate.get("out_of_network_note")
        if note:
            facts.append(
                Fact(
                    str(note),
                    bool(
                        re.search(
                            r"\b(?:balance[- ]bill|charge above|charge more|bill more|provider'?s bill|full (?:cost|bill))",
                            reply,
                        )
                    ),
                )
            )
        return facts
    settled = estimate.get("estimate")
    if not isinstance(settled, dict):
        return facts
    rule = {
        "network": estimate.get("network"),
        "coinsurance": _percent(estimate.get("coinsurance_fraction")),
        "after_deductible": estimate.get("after_deductible"),
    }
    text = rule_text(rule)
    if text:
        facts.append(Fact(f"{benefit}, {network}: {text}.", _states_rule(reply, rule, text)))
    price, code = settled.get("price_used"), estimate.get("procedure_code")
    if price and code:
        facts.append(
            Fact(
                f"Price used: {price} for procedure {code}, a single benchmark figure"
                f" ({estimate.get('price_basis')}).",
                _figures(str(price)) <= _figures(reply) and str(code) in reply,
            )
        )
    many = estimate.get("multiple_service_estimate")
    if isinstance(many, dict):
        facts.append(
            Fact(
                f"Estimated total for {many['quantity']} at {price} each:"
                f" you pay {many['total_member_pays']}.",
                _figures(str(many["total_member_pays"])) <= _figures(reply),
            )
        )
    elif settled.get("you_pay"):
        left = estimate.get("deductible_left_before")
        if (
            left
            and _figures(str(left)) != {"$0"}
            and not re.search(r"\b(?:have|had|'ve) (?:already )?met\b", question, re.I)
        ):
            facts.append(
                Fact(
                    f"You still have {left} of your deductible to meet, so your estimated share"
                    f" is {settled['you_pay']}.",
                    _figures(str(settled["you_pay"])) <= _figures(reply) and "deductible" in reply,
                )
            )
    return facts


def _percent(fraction: object) -> str | None:
    try:
        value = float(str(fraction)) * 100
    except ValueError:
        return None
    return f"{value:.2f}".rstrip("0").rstrip(".") + "%"


def balance_facts(reply: str, balance: dict[str, Any]) -> list[Fact]:
    """The deductible, how much is used and left, and which record says so."""
    facts = []
    if balance.get("deductible"):
        facts.append(
            Fact(
                f"Individual deductible: {balance['deductible']}.",
                _figures(str(balance["deductible"])) <= _figures(reply),
            )
        )
    used, left = balance.get("deductible_used"), balance.get("deductible_left")
    if used and left:
        facts.append(
            Fact(
                f"Member accumulator record for {balance.get('accumulator_year')}:"
                f" {used} of the deductible used, {left} left.",
                _figures(f"{used} {left}") <= _figures(reply),
            )
        )
    return facts


def _list_facts(reply: str, name: str, payload: dict[str, Any]) -> list[Fact]:
    if name == "list_my_claims":
        return [
            Fact(
                f"{claim['claim_id']}: {str(claim['status']).lower()}, {claim['procedure']},"
                f" {claim['service_date']}.",
                str(claim["claim_id"]).lower() in reply,
            )
            for claim in payload.get("claims") or []
        ]
    if (
        name == "find_provider"
        and payload.get("providers")
        and payload.get("network_membership_simulated")
    ):
        return [Fact(str(payload["notice"]), bool(re.search(r"\bsimulated\b", reply)))]
    if name == "get_my_refills":
        first = next(iter(payload.get("refills") or []), None)
        if first:
            days = first["days_until_due"]
            when = (
                f"due in {days} day{'s' if days != 1 else ''}" if days > 0
                else "due today" if days == 0
                else f"overdue by {-days} day{'s' if days != -1 else ''}"
            )  # fmt: skip
            return [
                Fact(
                    f"{first['drug_name']}: next refill {when} ({first['next_due']}).",
                    _names(reply, str(first["drug_name"]))
                    and (when in reply or _states_date(reply, str(first["next_due"]))),
                )
            ]
    return []


def provider_list(results: Iterable[tuple[str, dict[str, Any], str]]) -> str:
    """The directory's own list, without ranking anyone; empty when it was not searched."""
    for name, payload, _ in results:
        providers = payload.get("providers") or []
        if name != "find_provider":
            continue
        if not providers:
            return (
                "I can't rank doctors or choose one for you, and the provider directory has no"
                " match for that search. Tell me the specialty and the city, and I'll list the"
                " providers it holds."
            )
        lines = [
            f"- {p['name']}, {p['specialty']}, {p['city']}"
            + (" (in network)" if p.get("in_network") else " (out of network)")
            for p in providers
        ]
        return (
            "I can't rank doctors or choose one for you, because the directory holds no quality"
            " ratings and the choice is yours to make with your doctor. These providers match"
            " your search:\n" + "\n".join(lines) + f"\n\n{payload['notice']}"
        )
    return ""


def _cites(reply: str, label: str) -> bool:
    return any(
        label.lower() in re.findall(r"s\d+", group) for group in re.findall(r"\[([^\]]*)\]", reply)
    )


_NEGATED_AUTHORIZATION = re.compile(
    r"\b(?:no|not|n't|never|without)\b[^.?!\n]{0,40}"
    r"\b(?:prior[- ]auth\w*|pre-?auth\w*|pre-?cert\w*|prior approval)\b[^.?!\n]{0,40}"
    r"|\b(?:prior[- ]auth\w*|pre-?auth\w*|pre-?cert\w*|prior approval)\b[^.?!\n]{0,40}"
    r"\b(?:is not|isn't|not|never) (?:\w+ )?(?:required|needed|necessary)\b",
    re.I,
)
_REQUIREMENT = re.compile(r"\b(?:requir\w*|need\w*|necessary)\b", re.I)
_HEDGE = re.compile(
    r"\b(?:say|says|state|states|stated|mention\w*|show|shows|list|lists|listed|note|notes|specif\w*|"
    r"confirm\w*|whether|if|settle\w*|establish\w*|mean|means|indicat\w*|find|found|because|denied|missing)\b",
    re.I,
)


#: A hedge in one clause does not cover a flat claim in the next.
_CLAUSE = re.compile(r",\s|\s-+\s|;|:|\bbut\b|\bhowever\b|\bso\b")


def unsupported_authorization_claim(reply: str, plan_text: str) -> bool:
    """A flat "no prior authorization needed" that the member's plan never says.

    Silence in the plan's summary is not permission: a member who believes it
    can end up with a denied claim. Saying that the document is silent is fine.
    """

    def flat(text: str) -> bool:
        return any(
            _NEGATED_AUTHORIZATION.search(part)
            and _REQUIREMENT.search(part)
            and not _HEDGE.search(part)
            for sentence in _segments(_plain(text))
            for part in _CLAUSE.split(sentence)
        )

    return flat(reply) and not flat(plan_text)


_AUTHORIZATION = re.compile(
    r"\b(?:prior[- ]?auth\w*|pre-?auth\w*|pre-?cert\w*|(?:prior|pre-?) ?approv\w*)\b", re.I
)


def authorization_silence(
    question: str, results: Iterable[tuple[str, dict[str, Any], str]], pages: dict[str, str]
) -> str:
    """What to say when the member asks about prior approval and their plan row has no note.

    Returned only when the passage holding the plan's own row for the service was
    read, can be cited and never mentions prior approval.
    """
    if not _AUTHORIZATION.search(question):
        return ""
    for name, payload, label in results:
        page = pages.get(label, "")
        if _AUTHORIZATION.search(page):
            continue
        if name == "get_plan_benefit" and page and payload.get("plan_benefit"):
            return (
                f"The {payload['plan_benefit']} row in your Summary of Benefits has no prior"
                f" authorization note [{label}]. When a plan states such a rule there, it is in"
                " the Limitations and Exceptions column. A missing note does not prove that"
                " approval isn't needed, so confirm with your plan before you schedule."
            )
    return ""


def contradicts_plan_record(reply: str, results: Iterable[tuple[str, dict[str, Any], str]]) -> bool:
    """The reply says "not covered in network" about a benefit the plan covers there."""
    covered = [
        payload
        for name, payload, _ in results
        if name == "get_plan_benefit"
        and any(
            r.get("network") == "in_network" and r.get("covered")
            for r in payload.get("rules") or []
        )
    ]
    said = _segments(_plain(reply))
    return any(
        _IN_NETWORK.search(part)
        and not _OUT_OF_NETWORK.search(part)
        and re.search(r"\b(?:not covered|(?:is|are)n't covered|excluded)\b", part)
        and _names(part, f"{payload.get('service_asked')} {payload.get('plan_benefit')}")
        for payload in covered
        for part in said
    )


_OWES_NOTHING = re.compile(
    r"(?:\byou\b[^.;]{0,40}\b(?:owe|pay)\b(?: \w+){0,2}"
    r"|\byour (?:share|cost|total|bill|part)\b[^.;]{0,30}\b(?:is|be))"
    r" (?:nothing|zero|\$0(?:\.00)?(?!\d|\.\d))",
    re.I,
)
_OTHER_STAGE = re.compile(
    r"\b(?:after|once|until|before|maximum|coinsurance|copay\w*|preventive|if)\b", re.I
)


def contradicts_estimate(reply: str, results: Iterable[tuple[str, dict[str, Any], str]]) -> bool:
    """The reply says the member owes nothing while the calculator says otherwise."""
    owed = [
        str(payload["estimate"].get("you_pay") or "")
        for name, payload, _ in results
        if name == "estimate_cost" and isinstance(payload.get("estimate"), dict)
    ]
    if not owed or not all(_figures(amount) - {"$0"} for amount in owed):
        return False
    return any(
        (match := _OWES_NOTHING.search(part))
        and not _OTHER_STAGE.search(match[0])
        and not any(_figures(amount) <= _figures(part) for amount in owed)
        for part in _segments(_plain(reply))
    )


_LETTER_FORM = re.compile(
    r"^\W*(?:to|re|subject)\W*:|\bdear\b|\bsincerely\b|\bto whom it may concern\b"
    r"|\brespectfully (?:request|ask|submit)",
    re.I | re.M,
)
_DICTATED = re.compile(r"\b(?:saying|says?|stat(?:e|es|ing)|mention\w*|tell\w*|claiming)\b", re.I)


def rewrites_letter(reply: str, results: Iterable[tuple[str, dict[str, Any], str]]) -> bool:
    """The reply types out its own appeal letter although a checked one was drafted.

    The drafted letter passed the fabrication checks. A copy written in chat did not,
    and could claim things the member's record does not show.
    """
    return any(name == "draft_appeal_letter" for name, _, _ in results) and bool(
        _LETTER_FORM.search(reply)
    )


def _letter_facts(reply: str, letter: dict[str, Any], question: str) -> list[Fact]:
    """Which claim the drafted letter is for, what it asks, and the deadline."""
    claim = str(letter.get("claim_id") or "")
    if not claim:
        return []
    drafted = f"Your appeal letter for claim {claim} is drafted"
    if asks := str(letter.get("asks_the_plan_to") or ""):
        drafted += f". It asks the plan to {asks.rstrip('.')}"
    facts = [Fact(f"{drafted}.", claim.lower() in reply)]
    if letter.get("deadline"):
        facts.append(Fact(str(letter["deadline"]), bool(re.search(r"\b180[- ]days?\b", reply))))
    if _DICTATED.search(question):
        facts.append(
            Fact(
                "The letter is written from your claim record and plan documents, so it leaves"
                " out anything they do not show.",
                "record" in reply,
            )
        )
    return facts


def missing_facts(
    reply: str,
    question: str,
    results: Iterable[tuple[str, dict[str, Any], str]],
    *,
    intent: str,
) -> list[str]:
    """Verified facts the question calls for and the reply does not state.

    Args:
        reply: The masked reply.
        question: The member's masked wording plus the standalone question.
        results: ``(tool name, masked result, source label)`` for each
            successful tool call; the label is the member's own plan page.
        intent: The planner's intent.
    """
    said = _plain(reply)
    facts: list[Fact] = []
    lookups = []
    for name, payload, label in results:
        if name == "get_plan_benefit":
            lookups.append(
                (
                    str(payload.get("service_asked") or ""),
                    str(payload.get("plan_benefit") or ""),
                    list(payload.get("rules") or []),
                    label,
                )
            )
        elif name == "get_claim" and isinstance(payload.get("claim"), dict):
            facts += claim_facts(
                said,
                payload["claim"],
                question,
                str(payload.get("appeal_source") or ""),
                str(payload.get("appeal_decision") or ""),
                str(payload.get("decision_source") or ""),
            )
        elif name == "get_pa_status" and isinstance(payload.get("prior_authorization"), dict):
            facts += _pa_facts(said, payload["prior_authorization"], documents=True)
        elif name == "estimate_cost":
            facts += estimate_facts(said, payload, question)
        elif name == "get_benefits_balance":
            facts += balance_facts(said, payload)
        elif name == "draft_appeal_letter" and isinstance(payload.get("appeal_letter"), dict):
            facts += _letter_facts(said, payload["appeal_letter"], question)
        else:
            facts += _list_facts(said, name, payload)
    if intent in ("coverage", "cost") and lookups:
        rules = benefit_facts(said, lookups)
        if all(fact.stated for fact in rules):
            labels = [label for *_, label in lookups if label and not _cites(said, label)]
            rules = [Fact(f"{SOURCE_LINE} [{label}].", False) for label in dict.fromkeys(labels)]
        facts = rules + facts
    return list(dict.fromkeys(fact.text for fact in facts if not fact.stated))


def append_missing(reply: str, missing: list[str]) -> str:
    """The reply with the missing facts listed under one plain heading."""
    if not missing:
        return reply
    if len(missing) == 1 and missing[0].startswith(SOURCE_LINE):
        return f"{reply.rstrip()}\n\n{missing[0]}"
    return f"{reply.rstrip()}\n\n{HEADING}\n" + "\n".join(f"- {line}" for line in missing)
