"""Proof mode: check each answer sentence against the passage it cites.

After the output guard has passed an answer, every sentence that carries (or
sits in the same paragraph as) an ``[S#]`` citation is paired with the cited
passage and scored by a local NLI model (``app/ai/nli.py``). The chat then shows
a tick on sentences the passage supports and a neutral mark on the ones it does
not clearly support, so a member can see at a glance which statements are backed
by their plan documents.

What is a model and what is a rule, plainly:

* **Model** — whether a passage entails a sentence: a local NLI cross-encoder.
* **Rule (Python)** — sentence splitting, which passage a sentence is checked
  against (its own citations, else the citation of its paragraph), choosing the
  few passage windows that share the most words with the sentence, and a figure
  check: every number or dollar amount in the sentence must appear in the cited
  passage. NLI models are known to be weak at numbers, so a sentence whose
  figure is not in its source is never marked verified.

Proof mode never changes the answer and never blocks it: it only labels it. It
works on the masked reply and masked passages, the same text the answering model
saw; the gateway unmasks the sentence text for display.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.ai.nli import NliScore

#: ``[S1]``, ``[S1, S2]`` or ``[S1; S2]``, as the output guard reads them.
_CITATION = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")
_LABEL = re.compile(r"S\d+")

#: End of a sentence: ., ! or ?, then any citation markers, then whitespace or
#: the end of the line.
_SENTENCE_END = re.compile(r"[.!?](?:\*\*)?(?:\s*\[S\d+(?:\s*[,;]\s*S\d+)*\])*(?=\s|$)")

#: Words whose trailing full stop does not end a sentence.
_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "vs.", "dr.", "no.", "approx.", "u.s.", "jan.", "feb.")

_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_MARKUP = re.compile(r"\*\*|__|`")
_PLACEHOLDER = re.compile(r"<[A-Z_]+_\d+>")
#: A figure: 40%, $1,500, 3, 2.5. Word numbers are not checked.
_FIGURE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")
_WORD = re.compile(r"[a-z0-9]+")

#: Sentences shorter than this (in words) are not checked: "Yes." "Good news!"
MIN_WORDS = 4

#: Passage windows checked per (sentence, cited passage), chosen by shared words,
#: plus the whole passage. Keeps the cost to a few dozen pairs per answer.
WINDOWS_PER_PASSAGE = 4

#: Hard cap on pairs per answer, so a very long answer cannot slow a reply.
MAX_PAIRS = 96

_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
        "you",
        "your",
        "yours",
        "plan",
    ]
)

Scorer = Callable[[list[tuple[str, str]]], "list[NliScore] | None"]


@dataclass
class ProofSentence:
    """The verdict on one sentence of the answer.

    Attributes:
        start: Offset of the sentence in the masked reply.
        end: End offset (exclusive) in the masked reply.
        text: The sentence as it appears in the masked reply, citations included.
        status: ``verified``, ``unsupported`` or ``unchecked``.
        labels: Citation labels the sentence was checked against.
        label: The label whose passage scored highest.
        entailment: Highest entailment probability over the windows checked.
        contradiction: Contradiction probability of that best window.
        reason: Why a checked sentence is not verified: ``not_entailed``,
            ``contradicted`` or ``figure_missing``; why one is unchecked:
            ``short``, ``question``, ``no_citation`` or ``unknown_source``.
        evidence: The passage window that scored highest (masked).
    """

    start: int
    end: int
    text: str
    status: str
    labels: list[str] = field(default_factory=list)
    label: str | None = None
    entailment: float | None = None
    contradiction: float | None = None
    reason: str = ""
    evidence: str = ""


@dataclass
class ProofResult:
    """Proof-mode verdicts for one answer."""

    sentences: list[ProofSentence]
    ms: int = 0

    @property
    def checked(self) -> list[ProofSentence]:
        """Sentences that were scored by the model."""
        return [s for s in self.sentences if s.status != "unchecked"]

    @property
    def verified(self) -> int:
        """How many checked sentences the cited passage supports."""
        return sum(1 for s in self.sentences if s.status == "verified")


# ---------------------------------------------------------------------------
# splitting
# ---------------------------------------------------------------------------
def split_sentences(text: str) -> list[tuple[int, int]]:
    """Split text into sentence spans ``(start, end)``, one line at a time.

    Citation markers after a full stop stay with the sentence before them, and
    a line break always ends a sentence (bullets and headings are lines).
    """
    spans: list[tuple[int, int]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        start = offset
        for match in _SENTENCE_END.finditer(line):
            before = line[: match.start() + 1].lower()
            if before.endswith(_ABBREVIATIONS):
                continue
            end = offset + match.end()
            if text[start:end].strip():
                spans.append(_trim(text, start, end))
            start = end
        line_end = offset + len(line.rstrip("\r\n"))
        if text[start:line_end].strip():
            spans.append(_trim(text, start, line_end))
        offset += len(line)
    return spans


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def citations_in(text: str) -> list[str]:
    """Citation labels in a piece of text, in order, without repeats."""
    labels = [label for group in _CITATION.findall(text) for label in _LABEL.findall(group)]
    return list(dict.fromkeys(labels))


def claim_text(sentence: str) -> str:
    """The sentence as the NLI model should read it: no citations, bullets or markup."""
    cleaned = _CITATION.sub("", sentence)
    cleaned = _BULLET.sub("", cleaned)
    cleaned = _MARKUP.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def figures(text: str) -> set[str]:
    """Normalised figures in a text: ``$1,500.00`` -> ``1500``, ``40%`` -> ``40%``."""
    found = set()
    for raw in _FIGURE.findall(_PLACEHOLDER.sub(" ", text)):
        value = raw.lstrip("$").replace(",", "").rstrip(".")
        percent = value.endswith("%")
        number = value.rstrip("%")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        if number:
            found.add(number + ("%" if percent else ""))
    return found


def _missing_figures(claim: str, passages: Sequence[str]) -> set[str]:
    wanted = figures(claim)
    if not wanted:
        return set()
    available = set().union(*(figures(p) for p in passages)) if passages else set()
    if any("no charge" in p.lower() for p in passages):
        # SBCs write "No Charge"; answers say "$0" or "covered at 100%".
        available |= {"0", "0%", "100%"}
    # "40%" in a sentence is matched by "40%" or "40 percent" in the source.
    bare = {f.rstrip("%") for f in available}
    return {f for f in wanted if f not in available and f.rstrip("%") not in bare}


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOPWORDS}


def passage_windows(passage: str, claim: str, *, limit: int = WINDOWS_PER_PASSAGE) -> list[str]:
    """The passage pieces to test a claim against.

    NLI models are trained on short premises, and a long passage dilutes the
    one row that matters, so the passage is also cut into windows of two
    consecutive sentences (or lines, for table rows), each an exact slice of the
    passage so the chat can highlight it. The ``limit`` windows
    sharing the most content words with the claim are kept, plus the whole
    passage, which catches facts spread across several sentences.
    """
    spans = split_sentences(passage)
    if not spans:
        return [passage.strip()]
    # Each window is an exact slice of the passage, so the chat can highlight it.
    windows = [
        passage[spans[i][0] : spans[min(i + 1, len(spans) - 1)][1]]
        for i in range(max(1, len(spans) - 1))
    ]
    windows = [w for w in dict.fromkeys(windows) if w.strip() and w.strip() != passage.strip()]
    words = _content_words(claim)
    ranked = sorted(windows, key=lambda w: -len(words & _content_words(w)))
    return [passage.strip(), *ranked[:limit]]


# ---------------------------------------------------------------------------
# checking
# ---------------------------------------------------------------------------
def _assign_labels(text: str, spans: list[tuple[int, int]]) -> list[list[str]]:
    """Each sentence's own citations, or else the nearest cited sentence's on its line.

    Answers often cite once at the end of a paragraph or bullet, so the other
    sentences of that line are checked against the same source.
    """
    own = [citations_in(text[a:b]) for a, b in spans]
    line_of = [text.count("\n", 0, a) for a, _ in spans]
    labels: list[list[str]] = []
    for index, cited in enumerate(own):
        if cited:
            labels.append(cited)
            continue
        same_line = [j for j in range(len(spans)) if line_of[j] == line_of[index] and own[j]]
        after = [j for j in same_line if j > index]
        before = [j for j in same_line if j < index]
        pick = after[0] if after else (before[-1] if before else None)
        labels.append(own[pick] if pick is not None else [])
    return labels


def check_answer(
    reply: str,
    passages: dict[str, str],
    score: Scorer,
    *,
    threshold: float,
) -> ProofResult | None:
    """Label each sentence of an answer as verified, unsupported or unchecked.

    Args:
        reply: The answer, masked, with its ``[S#]`` citations.
        passages: Passage text by citation label, masked.
        score: Scores (premise, hypothesis) pairs; ``nli.score_pairs`` in chat.
        threshold: Entailment probability at or above which a sentence counts
            as supported (``PROOF_THRESHOLD``).

    Returns:
        The verdicts, or None when the model could not run.
    """
    started = time.perf_counter()
    spans = split_sentences(reply)
    sentence_labels = _assign_labels(reply, spans)
    sentences: list[ProofSentence] = []
    pairs: list[tuple[str, str]] = []
    owners: list[tuple[int, str, str]] = []  # (sentence index, label, window)

    for (start, end), labels in zip(spans, sentence_labels, strict=True):
        raw = reply[start:end]
        claim = claim_text(raw)
        item = ProofSentence(start=start, end=end, text=raw, status="unchecked", labels=labels)
        sentences.append(item)
        if len(claim.split()) < MIN_WORDS:
            item.reason = "short"
        elif claim.endswith(("?", ":")):
            item.reason = "question"
        elif not labels:
            item.reason = "no_citation"
        elif not any(label in passages for label in labels):
            item.reason = "unknown_source"
        else:
            for label in labels:
                if label not in passages:
                    continue
                for window in passage_windows(passages[label], claim):
                    if len(pairs) >= MAX_PAIRS:
                        break
                    pairs.append((window, claim))
                    owners.append((len(sentences) - 1, label, window))

    results = score(pairs) if pairs else []
    if results is None:
        return None

    best: dict[int, tuple[NliScore, str, str]] = {}
    for (index, label, window), result in zip(owners, results, strict=True):
        current = best.get(index)
        if current is None or result.entailment > current[0].entailment:
            best[index] = (result, label, window)

    for index, (result, label, window) in best.items():
        item = sentences[index]
        item.label = label
        item.entailment = round(result.entailment, 4)
        item.contradiction = round(result.contradiction, 4)
        item.evidence = window
        cited_text = [passages[lbl] for lbl in item.labels if lbl in passages]
        if result.entailment < threshold:
            item.status = "unsupported"
            item.reason = (
                "contradicted" if result.contradiction > result.entailment else "not_entailed"
            )
        elif _missing_figures(claim_text(item.text), cited_text):
            item.status = "unsupported"
            item.reason = "figure_missing"
        else:
            item.status = "verified"
    # A sentence that ran out of the pair budget stays unchecked.
    for index, item in enumerate(sentences):
        if item.status == "unchecked" and not item.reason and index not in best:
            item.reason = "budget"

    return ProofResult(sentences=sentences, ms=int((time.perf_counter() - started) * 1000))


def as_event(result: ProofResult, *, model: str, unmask: Callable[[str], str]) -> dict[str, Any]:
    """The ``proof`` field of the chat's done event: checked sentences only, unmasked."""
    checked = result.checked
    return {
        "model": model,
        "ms": result.ms,
        "checked": len(checked),
        "verified": result.verified,
        "sentences": [
            {
                "text": unmask(item.text),
                "status": item.status,
                "label": item.label,
                "labels": item.labels,
                "entailment": item.entailment,
                "reason": item.reason,
                "evidence": unmask(item.evidence),
            }
            for item in checked
        ],
    }


def as_trace(result: ProofResult, *, model: str) -> dict[str, Any]:
    """Masked summary for the pipeline trace and Security view."""
    return {
        "model": model,
        "ms": result.ms,
        "checked": len(result.checked),
        "verified": result.verified,
        "verdicts": [
            {
                "status": item.status,
                "label": item.label,
                "entailment": item.entailment,
                "reason": item.reason,
            }
            for item in result.checked
        ],
    }
