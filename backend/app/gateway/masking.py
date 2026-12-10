"""PII/PHI masking — security layer 3.

Everything that goes to a language model passes through here first: the
member's message, earlier turns, tool results and retrieved document text.
Identifiers are replaced with placeholders held in the conversation's vault.

How detection works, named plainly:

* **Pattern recognizers (regular expressions)** for identifiers with a fixed
  shape: member, claim and prior-authorization ids, SSN-style and Aadhaar-style
  numbers, phone numbers (US and Indian), e-mail addresses and full dates.
* **A per-session deny-list** built from the logged-in user's own database
  record (name, phone, e-mail, date of birth, ids). These are masked by exact
  match, so they are caught even where a pattern or a model would miss them.
* **Name recognition.** When Microsoft Presidio with a spaCy model is installed
  (`uv sync --extra security`) it is used for person names. It is an optional
  dependency: without it, names are found by the deny-list and by a small
  rule for self-introductions ("I'm …", "my name is …"). `ner_backend()` reports
  which one is active, and the AI-stack status page shows it. The rule is a
  rule, not a model, and its recall on names is lower — see docs/evaluation.md.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.gateway.vault import PLACEHOLDER_PATTERN, Vault

logger = logging.getLogger(__name__)

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)

#: (entity type, pattern). Order matters only for readability; overlapping
#: matches are resolved by position and length in ``_resolve_overlaps``.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("MEMBER_ID", re.compile(r"\bM\d{5}\b")),
    ("CLAIM", re.compile(r"\bCLM-\d{3,6}(?:-\d{1,2})?\b", re.IGNORECASE)),
    ("PA", re.compile(r"\bPA-\d{3,6}\b", re.IGNORECASE)),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b|\b\d{12}\b")),
    (
        "PHONE",
        re.compile(
            r"(?<![\w-])(?:\+?91[ -]?\d{5}[ -]?\d{5}"  # Indian mobile with country code
            r"|(?:\+?1[ .-]?)?\(\d{3}\)[ .-]?\d{3}[ .-]\d{4}"  # (214) 555-0147
            r"|(?:\+?1[ .-]?)?\d{3}[ .-]\d{3}[ .-]\d{4}"  # 214-555-0147
            r"|\b[6-9]\d{4}[ -]?\d{5})(?!\d)"  # bare Indian mobile
        ),
    ),
)

#: Full calendar dates. Relative dates ("last week") are deliberately left alone.
_DATE_PATTERN = re.compile(
    r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{4}"  # 03/14/1988, 14-03-1988
    r"|\d{4}[/.-]\d{1,2}[/.-]\d{1,2}"  # 1988-03-14
    rf"|{_MONTH}\.? \d{{1,2}},? \d{{4}}"  # March 14, 1988
    rf"|\d{{1,2}} {_MONTH}\.?,? \d{{4}})\b",  # 14 March 1988
    re.IGNORECASE,
)

#: Self-introductions. Captures one to three capitalised words after the cue.
_NAME_WORD = "[A-Z][a-zA-Z'\u2019-]+"
_INTRO_PATTERN = re.compile(
    r"(?:\b[Ii](?:'m| am)|\b[Mm]y name is|\b[Tt]his is|\b[Nn]ame:)\s+"
    rf"({_NAME_WORD}(?: {_NAME_WORD}){{0,2}})"
)

#: Capitalised words that follow "I'm …" without being a name.
_NOT_A_NAME = frozenset(
    {
        "Sorry", "Confused", "Looking", "Trying", "Calling", "Asking", "Wondering", "Not",
        "Having", "Worried", "Logged", "Still", "Just", "Here", "Sure", "Unsure", "Also",
        "Member", "The", "A", "An", "On", "In", "Getting", "Going", "Being", "Very",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Entity:
    """One identifier found in a text.

    Attributes:
        entity_type: Placeholder family, e.g. ``PERSON`` or ``CLAIM``.
        start: Offset of the first character.
        end: Offset one past the last character.
        source: What found it: ``pattern``, ``deny_list``, ``intro_rule`` or ``ner``.
    """

    entity_type: str
    start: int
    end: int
    source: str


@dataclass(frozen=True)
class MaskResult:
    """A masked text and what was replaced in it.

    Attributes:
        text: The masked text, safe to send to a language model.
        counts: Number of replacements per entity type. Holds no values.
    """

    text: str
    counts: dict[str, int]


@dataclass(frozen=True)
class DenyList:
    """Exact values from the user's own record that must always be masked."""

    items: tuple[tuple[str, str], ...] = ()

    @classmethod
    def build(cls, pairs: Iterable[tuple[str, str | None]]) -> DenyList:
        """Build from ``(entity_type, value)`` pairs, dropping blanks and short values."""
        cleaned = {(t, v.strip()) for t, v in pairs if v and len(v.strip()) >= 3}
        # Longest first so "Tomás Correa" is replaced before "Tomás".
        return cls(tuple(sorted(cleaned, key=lambda item: -len(item[1]))))


# ---------------------------------------------------------------------------
# optional named-entity recognition
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _presidio() -> Any | None:
    """The Presidio analyzer, or None when the optional extra is not installed."""
    try:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        for model in ("en_core_web_lg", "en_core_web_md", "en_core_web_sm"):
            try:
                provider = NlpEngineProvider(
                    nlp_configuration={
                        "nlp_engine_name": "spacy",
                        "models": [{"lang_code": "en", "model_name": model}],
                    }
                )
                engine = AnalyzerEngine(
                    nlp_engine=provider.create_engine(), supported_languages=["en"]
                )
                engine.analyze(text="warm up", language="en", entities=["PERSON"])
                logger.info("Presidio name recognition active with spaCy model %s", model)
                return engine
            except OSError:
                continue
        logger.warning("Presidio is installed but no spaCy English model was found")
    except ImportError:
        logger.info("Presidio not installed; names use the deny-list and the intro rule")
    except Exception:  # a broken optional dependency must not take the gateway down
        logger.exception("Presidio failed to start; names use the deny-list and the intro rule")
    return None


def ner_backend() -> str:
    """Which name recognizer is active: ``presidio+spacy`` or ``rules``."""
    return "presidio+spacy" if _presidio() is not None else "rules"


def _ner_entities(text: str) -> list[Entity]:
    engine = _presidio()
    if engine is None:
        return []
    found = engine.analyze(text=text, language="en", entities=["PERSON"], score_threshold=0.6)
    return [Entity("PERSON", r.start, r.end, "ner") for r in found]


# ---------------------------------------------------------------------------
# detection
# ---------------------------------------------------------------------------
def _deny_list_entities(text: str, deny_list: DenyList) -> list[Entity]:
    entities: list[Entity] = []
    for entity_type, value in deny_list.items:
        pattern = re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.IGNORECASE)
        entities.extend(
            Entity(entity_type, m.start(), m.end(), "deny_list") for m in pattern.finditer(text)
        )
    return entities


def _intro_entities(text: str) -> list[Entity]:
    entities: list[Entity] = []
    for match in _INTRO_PATTERN.finditer(text):
        words = match.group(1).split(" ")
        # Stop at the first word that is clearly not part of a name.
        kept: list[str] = []
        for word in words:
            if word in _NOT_A_NAME:
                break
            kept.append(word)
        if not kept:
            continue
        start = match.start(1)
        entities.append(Entity("PERSON", start, start + len(" ".join(kept)), "intro_rule"))
    return entities


def _protected_spans(text: str) -> list[tuple[int, int]]:
    """Spans already holding a placeholder; nothing inside them is re-masked."""
    return [(m.start(), m.end()) for m in PLACEHOLDER_PATTERN.finditer(text)]


def _resolve_overlaps(entities: list[Entity], protected: list[tuple[int, int]]) -> list[Entity]:
    """Keep the longest match at each position and drop anything inside a placeholder."""
    ordered = sorted(entities, key=lambda e: (e.start, -(e.end - e.start)))
    kept: list[Entity] = []
    last_end = -1
    for entity in ordered:
        if any(entity.start < end and entity.end > start for start, end in protected):
            continue
        if entity.start >= last_end:
            kept.append(entity)
            last_end = entity.end
    return kept


def find_entities(
    text: str,
    *,
    deny_list: DenyList | None = None,
    include_dates: bool = True,
    include_names: bool = True,
) -> list[Entity]:
    """Find every identifier in a text.

    Args:
        text: The text to scan.
        deny_list: Exact values from the user's own record.
        include_dates: Mask full calendar dates. On for what a person typed
            (a date there is usually a date of birth); off for tool results and
            documents, where service dates and deadlines are needed to answer.
        include_names: Run name recognition. Off for document text, where
            capitalised product and organisation names are not personal data.

    Returns:
        Non-overlapping entities in text order.
    """
    entities: list[Entity] = []
    for entity_type, pattern in _PATTERNS:
        entities.extend(
            Entity(entity_type, m.start(), m.end(), "pattern") for m in pattern.finditer(text)
        )
    if include_dates:
        entities.extend(
            Entity("DATE", m.start(), m.end(), "pattern") for m in _DATE_PATTERN.finditer(text)
        )
    if deny_list is not None:
        entities.extend(_deny_list_entities(text, deny_list))
    if include_names:
        entities.extend(_intro_entities(text))
        entities.extend(_ner_entities(text))
    return _resolve_overlaps(entities, _protected_spans(text))


def mask_text(
    text: str,
    vault: Vault,
    *,
    deny_list: DenyList | None = None,
    include_dates: bool = True,
    include_names: bool = True,
) -> MaskResult:
    """Replace every identifier in a text with its placeholder from the vault.

    Idempotent: masking an already-masked text changes nothing, because
    placeholders are never re-masked.
    """
    entities = find_entities(
        text, deny_list=deny_list, include_dates=include_dates, include_names=include_names
    )
    counts: dict[str, int] = {}
    pieces: list[str] = []
    cursor = 0
    for entity in entities:
        pieces.append(text[cursor : entity.start])
        pieces.append(vault.placeholder_for(entity.entity_type, text[entity.start : entity.end]))
        counts[entity.entity_type] = counts.get(entity.entity_type, 0) + 1
        cursor = entity.end
    pieces.append(text[cursor:])
    return MaskResult("".join(pieces), counts)


def mask_value(value: object, vault: Vault, *, deny_list: DenyList | None = None) -> Any:
    """Mask every string inside a JSON-like structure (tool results).

    Dates and free-text names are left alone here: a tool returns only the
    fields an answer needs, service dates among them, and names in a tool
    result are caught by the deny-list.
    """
    if isinstance(value, str):
        return mask_text(
            value, vault, deny_list=deny_list, include_dates=False, include_names=False
        ).text
    if isinstance(value, dict):
        return {k: mask_value(v, vault, deny_list=deny_list) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [mask_value(v, vault, deny_list=deny_list) for v in value]
    return value
