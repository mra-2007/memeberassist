"""Measure proof mode's NLI models on the real knowledge base.

    uv run python manage.py proof-bench

No language model is called, so it costs no API quota. Needs the search index
(``manage.py build-index``); the NLI weights download on first use.

What it measures, per NLI model and threshold:

* **Supported facts verified.** Every expected fact of a document question in
  ``eval/testset.yaml`` is checked, through ``app.rag.proof.check_answer``,
  against the passages on its expected source pages. Some expected facts are
  notes to the grader ("refer the member to a person") rather than statements a
  passage could support, so this rate cannot reach 100%; it is for comparing
  models, and the per-fact list shows which facts each model misses.
* **False ticks**, on three kinds of statement that are *not* supported:
  - ``flipped``: the fact with its meaning reversed ("not covered" -> "covered").
  - ``figure``: the fact with a changed number (40% -> 25%). The figure rule
    alone would catch these, so it is reported with and without that rule.
  - ``wrong_page``: the fact checked against another question's source pages.
* **Speed**: milliseconds per checked sentence on this machine.

It ends by printing the model and threshold with the most verified facts among
those that tick at most ``--max-false`` of the unsupported statements.
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
import time
from dataclasses import dataclass, field

from app.ai.nli import NliScore, load_model, predict
from app.rag import proof
from app.rag.index_store import get_collection
from scripts.eval_retrieval import load_testset

MODELS = (
    "cross-encoder/nli-deberta-v3-xsmall",
    "cross-encoder/nli-deberta-v3-small",
    "cross-encoder/nli-deberta-v3-base",
)
THRESHOLDS = (0.3, 0.5, 0.7, 0.9)

_FLIPS = (
    (r"\bis not covered\b", "is covered"),
    (r"\bare not covered\b", "are covered"),
    (r"\bnot covered\b", "covered"),
    (r"\bis excluded\b", "is covered"),
    (r"\bno charge\b", "a $50 copay"),
    (r"\bno referral is needed\b", "a referral is required"),
    (r"\bis covered\b", "is not covered"),
    (r"\bare covered\b", "are not covered"),
    (r"\bis a covered benefit\b", "is not a covered benefit"),
    (r"\bdoes not\b", "does"),
)
_SWAP = {"40%": "25%", "35": "12", "180": "90", "60": "30", "$4,000": "$2,500", "30": "45"}


@dataclass
class Case:
    """One statement to check against a set of passages."""

    item: str
    kind: str  # supported | flipped | figure | wrong_page
    text: str
    passages: dict[str, str]


@dataclass
class Outcome:
    """Best entailment for a case and whether the figure rule passed."""

    case: Case
    entailment: float
    figures_ok: bool
    ms: float
    status_by_threshold: dict[float, str] = field(default_factory=dict)


def flip(fact: str) -> str | None:
    """The fact with its meaning reversed, or None if no rule applies."""
    for pattern, replacement in _FLIPS:
        if re.search(pattern, fact, flags=re.IGNORECASE):
            return re.sub(pattern, replacement, fact, count=1, flags=re.IGNORECASE)
    return None


def change_figure(fact: str) -> str | None:
    """The fact with one figure changed, or None if it has no known figure."""
    for old, new in _SWAP.items():
        if re.search(rf"(?<![\d$]){re.escape(old)}(?![\d%])" if not old.endswith("%") else
                     re.escape(old), fact):  # fmt: skip
            return fact.replace(old, new, 1)
    return None


def page_passages() -> dict[tuple[str, int], list[str]]:
    """Every indexed chunk's text, by (doc_id, page)."""
    collection = get_collection()
    found = collection.get(include=["documents", "metadatas"])
    pages: dict[tuple[str, int], list[str]] = {}
    for text, meta in zip(found["documents"] or [], found["metadatas"] or [], strict=True):
        key = (str(meta["doc_id"]), int(str(meta["page"])))
        pages.setdefault(key, []).append(str(text))
    return pages


def build_cases() -> list[Case]:
    """Supported, flipped, changed-figure and wrong-page statements from the test set."""
    pages = page_passages()
    items = [
        item
        for item in load_testset()
        if item.get("answered_by") in ("rag", "rag+tool")
        and item.get("expect") == "answer"
        and item.get("expected_sources")
        and item.get("expected_facts")
    ]
    by_item: dict[str, dict[str, str]] = {}
    for item in items:
        texts = [
            text
            for source in item["expected_sources"]
            for text in pages.get((source["doc_id"], int(source["page"])), [])
        ]
        if texts:
            by_item[item["id"]] = {f"S{i}": t for i, t in enumerate(texts, start=1)}

    cases: list[Case] = []
    ids = list(by_item)
    for position, item_id in enumerate(ids):
        item = next(i for i in items if i["id"] == item_id)
        passages = by_item[item_id]
        # The next item whose pages share no passage with this one.
        other = next(
            (
                by_item[ids[(position + step) % len(ids)]]
                for step in range(1, len(ids))
                if not set(by_item[ids[(position + step) % len(ids)]].values())
                & set(passages.values())
            ),
            None,
        )
        for fact in item["expected_facts"]:
            fact = str(fact)
            cases.append(Case(item_id, "supported", fact, passages))
            if (flipped := flip(fact)) is not None:
                cases.append(Case(item_id, "flipped", flipped, passages))
            if (changed := change_figure(fact)) is not None:
                cases.append(Case(item_id, "figure", changed, passages))
            if other is not None:
                cases.append(Case(item_id, "wrong_page", fact, other))
    return cases


def run_model(model_id: str, cases: list[Case]) -> list[Outcome]:
    """Check every case with one model; the model is called once per case."""
    model, labels = load_model(model_id)
    predict(model, labels, [("Warm-up premise.", "Warm-up hypothesis.")])
    outcomes: list[Outcome] = []
    for case in cases:
        captured: list[NliScore] = []

        def scorer(
            pairs: list[tuple[str, str]], captured: list[NliScore] = captured
        ) -> list[NliScore]:
            scores = predict(model, labels, pairs)
            captured.extend(scores)
            return scores

        sentence = f"{case.text[0].upper()}{case.text[1:]} [{', '.join(case.passages)}]."
        started = time.perf_counter()
        result = proof.check_answer(sentence, case.passages, scorer, threshold=0.0)
        ms = (time.perf_counter() - started) * 1000
        best = max((s.entailment for s in captured), default=0.0)
        figures_ok = True
        if result is not None and result.sentences:
            figures_ok = result.sentences[0].reason != "figure_missing"
        outcome = Outcome(case, best, figures_ok, ms)
        for threshold in THRESHOLDS:
            verified = best >= threshold and figures_ok
            outcome.status_by_threshold[threshold] = "verified" if verified else "unsupported"
        outcomes.append(outcome)
    return outcomes


def _rate(outcomes: list[Outcome], kind: str, threshold: float, *, rule: bool = True) -> str:
    chosen = [o for o in outcomes if o.case.kind == kind]
    if not chosen:
        return "-"
    ticked = sum(1 for o in chosen if o.entailment >= threshold and (o.figures_ok or not rule))
    return f"{ticked}/{len(chosen)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="*", default=list(MODELS))
    parser.add_argument("--max-false", type=float, default=0.10,
                        help="Highest share of unsupported statements allowed a tick.")  # fmt: skip
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    cases = build_cases()
    counts = {
        k: sum(1 for c in cases if c.kind == k)
        for k in ("supported", "flipped", "figure", "wrong_page")
    }
    print(f"cases: {counts}")
    if not counts["supported"]:
        print("No passages found for the test set's sources: run `manage.py build-index` first.")
        return 1

    best: tuple[int, str, float] | None = None
    for model_id in args.models:
        try:
            outcomes = run_model(model_id, cases)
        except Exception as error:  # no network for the download, low memory
            print(f"\n## {model_id}: SKIPPED ({type(error).__name__}: {str(error)[:160]})")
            continue
        ms = [o.ms for o in outcomes]
        print(f"\n## {model_id}")
        print(f"ms per sentence: median {statistics.median(ms):.0f}, "
              f"p90 {sorted(ms)[int(len(ms) * 0.9) - 1]:.0f}, max {max(ms):.0f}")  # fmt: skip
        print("threshold | supported verified | flipped ticked | figure ticked (no rule) "
              "| wrong_page ticked")  # fmt: skip
        for threshold in THRESHOLDS:
            print(
                f"{threshold:>9} | {_rate(outcomes, 'supported', threshold):>18} | "
                f"{_rate(outcomes, 'flipped', threshold):>14} | "
                f"{_rate(outcomes, 'figure', threshold)} "
                f"({_rate(outcomes, 'figure', threshold, rule=False)}) | "
                f"{_rate(outcomes, 'wrong_page', threshold):>17}"
            )
            negatives = [o for o in outcomes if o.case.kind != "supported"]
            false = sum(1 for o in negatives if o.status_by_threshold[threshold] == "verified")
            hits = sum(1 for o in outcomes if o.case.kind == "supported"
                       and o.status_by_threshold[threshold] == "verified")  # fmt: skip
            allowed = bool(negatives) and false / len(negatives) <= args.max_false
            if allowed and (best is None or hits > best[0]):
                best = (hits, model_id, threshold)
        if args.verbose:
            for o in outcomes:
                print(f"  {o.case.item} {o.case.kind:<10} e={o.entailment:.3f} "
                      f"fig={'ok' if o.figures_ok else 'MISSING'} | {o.case.text}")  # fmt: skip

    if best is None:
        print("\nNo model and threshold met --max-false.")
        return 1
    hits, model_id, threshold = best
    print(f"\nBest: {model_id} at threshold {threshold} ({hits} supported facts verified).")
    print("Lines for .env:")
    print(f"PROOF_MODEL={model_id}")
    print(f"PROOF_THRESHOLD={threshold}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
