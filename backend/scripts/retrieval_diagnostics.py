"""Deeper, no-LLM retrieval diagnostics than ``eval-retrieval``.

    uv run python -m scripts.retrieval_diagnostics --out ../eval/results/diag

``eval-retrieval`` scores 21 first-turn questions at "any expected page in the
top 5", which is now saturated (21/21), so it can no longer show whether a
change helps or hurts. This script measures the same retrieval path
(``app.rag.answer.search``, query expansion included) more strictly:

* **Every** test-set item that carries ``expected_sources`` (30, tool items
  included -- their answers cite the plan too), not just ``rag`` items.
* hit@1, hit@3, hit@5, mean reciprocal rank, and **full recall@5** (every
  expected page in the top 5 -- T02/T11/T14 need both the SBC and the
  precertification list, T04 needs two SBC pages).
* Whether the expected chunk was even in the reranker's candidate pool, which
  separates a recall problem (wrong words, fix the query) from a ranking problem.
* **Paraphrase probes**: the same questions in the words real members use
  (abbreviations, typos, short queries). These are *not* part of the official
  test set and never replace it; each one reuses the expected pages of the
  test-set item it rephrases, so it measures robustness rather than a new
  ground truth.
* The answerability threshold sweep on the test set's answerable and
  unanswerable items.

No LLM is called. Output: a JSON file (every item, every retrieved chunk) and a
markdown summary.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from app.config import EVAL_DIR
from app.rag.answer import expand_query, search
from app.rag.confidence import CONFIDENCE_THRESHOLD
from app.rag.index_store import load_bm25
from app.rag.retrieve import (
    RERANK_CANDIDATES,
    bm25_search,
    reciprocal_rank_fusion,
    vector_search,
)
from scripts._common import console, setup_logging
from scripts.eval_retrieval import plan_for

TESTSET = EVAL_DIR / "testset.yaml"

#: Member wording for test-set questions: (test-set id it rephrases, text).
#: Written to cover how members actually type: abbreviations (PT, ER, OON),
#: brand-free lay terms, typos, terse queries and longer stories.
PARAPHRASES: tuple[tuple[str, str], ...] = (
    ("T01", "mri on my knee - is that covered?"),
    ("T01", "Will insurance pay for an MRI of my knee?"),
    ("T01", "my doctor wants a scan of my knee with the MRI machine, do i have coverage"),
    ("T02", "do i need pre-approval for imaging"),
    ("T03", "is physio covered"),
    ("T03", "I hurt my knee playing football, will my plan pay for rehab sessions?"),
    ("T03", "Does the plan pay for PT?"),
    ("T04", "is there a limit on how many PT visits I get per year"),
    ("T04", "max number of physiotherapy sessions per year?"),
    ("T05", "can I see an orthopedist without a referal"),
    ("T05", "Do I need my primary doctor to refer me to a specialist?"),
    ("T06", "how much do I pay to see a specialist"),
    ("T06", "specialist copay?"),
    ("T07", "what does my plan pay if I go to the ER"),
    ("T07", "Is the emergency room covered?"),
    ("T08", "is my yearly checkup free"),
    ("T08", "are preventive screenings covered at no cost?"),
    ("T09", "lab work ordered by my specialist - covered?"),
    ("T10", "Do you cover x-rays?"),
    ("T11", "CT scan prior auth needed?"),
    ("T12", "what if I get imaging done out of network"),
    ("T13", "urgent care vs emergency room - what's covered"),
    ("T13", "how much is an urgent care visit"),
    ("T14", "how do I find out if my knee MRI needs approval first"),
    ("T18", "my claim was denied, how do I appeal?"),
    ("T18", "how long do I have to file an appeal after a denial"),
    ("T19", "is an EOB a bill?"),
    ("T19", "I got an explanation of benefits in the mail, do I have to pay it?"),
    ("T22", "my claim got denied, what are my options"),
    ("T23", "how much will an MRI cost me in network"),
    ("T24", "price of a knee x ray"),
    ("T25", "cost of 6 physical therapy sessions"),
    ("T26", "how much are blood tests before my deductible is met"),
    ("T27", "how much does an ER visit cost"),
    ("T29", "MRI cost in network vs out of network"),
    ("T32", "what's my deductible"),
    ("T32", "How big is the yearly deductible on my plan?"),
    ("T35", "are braces covered for adults"),
    ("T35", "does my plan include dental for adults?"),
    ("T37", "Am I covered if I get sick abroad?"),
)


_SBC = "sbc_47501TX0040002"

#: Wider coverage probes for member M10234's plan (Wellpoint Essential Bronze
#: 4000 HSA), beyond the narrow topics of the test set. Expected pages were read
#: from the indexed SBC text. ``None`` means the plan documents say nothing
#: about it, so the right behaviour is "I couldn't find this".
PROBES: tuple[tuple[str, str, tuple[str, ...] | None], ...] = (
    ("P01", "Is acupuncture covered?", (f"{_SBC}:p4",)),
    ("P02", "Are hearing aids covered by my plan?", (f"{_SBC}:p4",)),
    ("P03", "Does my plan cover chiropractic care?", (f"{_SBC}:p4",)),
    ("P04", "Is bariatric surgery covered?", (f"{_SBC}:p4",)),
    ("P05", "Does the plan pay for a skilled nursing facility?", (f"{_SBC}:p3",)),
    ("P06", "Is hospice care covered?", (f"{_SBC}:p3",)),
    ("P07", "Is home health care covered and is there a visit limit?", (f"{_SBC}:p3",)),
    ("P08", "Will my plan pay for an ambulance?", (f"{_SBC}:p3",)),
    ("P09", "What does my plan cover if I'm pregnant?", (f"{_SBC}:p3",)),
    ("P10", "Is infertility treatment covered?", (f"{_SBC}:p4",)),
    ("P11", "Are weight loss programs covered?", (f"{_SBC}:p4",)),
    ("P12", "What is my out-of-pocket maximum?", (f"{_SBC}:p1",)),
    ("P13", "How much do generic drugs cost on my plan?", (f"{_SBC}:p2",)),
    ("P14", "Is cosmetic surgery covered?", (f"{_SBC}:p4",)),
    ("P15", "Are my kid's glasses covered?", (f"{_SBC}:p4",)),
    ("P16", "Is outpatient mental health therapy covered?", (f"{_SBC}:p3",)),
    ("P17", "Does my plan cover a gym membership?", None),
    ("P18", "Will my plan reimburse vitamins and supplements?", None),
    ("P19", "Is a 23andMe ancestry DNA kit covered?", None),
    ("P20", "Can my plan pay for my car repairs after an accident?", None),
    ("P21", "Does the plan cover a massage at a day spa?", None),
    ("P22", "What time does the pharmacy on Main Street close?", None),
)


@dataclass
class Row:
    """One question's retrieval result."""

    item_id: str
    kind: str  # "testset" or "paraphrase"
    question: str
    expected: list[str]
    retrieved: list[str]
    scores: list[float]
    top_score: float
    first_rank: int | None
    all_expected_in_top5: bool
    in_pool: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    expanded_query: str = ""
    answerable: bool = True


def _key(doc_id: str, page: int) -> str:
    return f"{doc_id}:p{page}"


def _pool(question: str, plan_id: str | None, bm25) -> list[str]:
    """The candidate pool the reranker reads, as doc:page keys (expanded query)."""
    expanded, _ = expand_query(question)
    fused = reciprocal_rank_fusion(
        vector_search(expanded, plan_id=plan_id),
        bm25_search(expanded, plan_id=plan_id, index=bm25),
        plan_id=plan_id,
    )[:RERANK_CANDIDATES]
    return [_key(r.chunk.doc_id, r.chunk.page) for r in fused]


def candidates(question: str, plan_id: str | None, bm25) -> list[str]:
    """Every reranked candidate as doc:page:plan:score, for offline policy simulation."""
    from app.ai.reranker import rerank
    from app.rag.retrieve import rerank_passage

    expanded, _ = expand_query(question)
    fused = reciprocal_rank_fusion(
        vector_search(expanded, plan_id=plan_id),
        bm25_search(expanded, plan_id=plan_id, index=bm25),
        plan_id=plan_id,
    )[:RERANK_CANDIDATES]
    scores = rerank(expanded, [rerank_passage(c.chunk) for c in fused])
    ranked = sorted(zip(fused, scores, strict=True), key=lambda pair: -pair[1])
    return [
        f"{c.chunk.doc_id}:p{c.chunk.page}|{c.chunk.chunk_id}|{c.chunk.plan_id}|{float(s):.5f}"
        for c, s in ranked
    ]


def measure_one(item_id: str, kind: str, question: str, expected: list[str], plan_id, bm25) -> Row:
    outcome = search(question, plan_id=plan_id, top_k=5, bm25_index=bm25)
    retrieved = [_key(r.chunk.doc_id, r.chunk.page) for r in outcome.results]
    first = next((i for i, k in enumerate(retrieved, 1) if k in expected), None)
    pool = _pool(question, plan_id, bm25)
    return Row(
        item_id=item_id,
        kind=kind,
        question=question,
        expected=expected,
        retrieved=retrieved,
        scores=[round(float(r.rerank_score or 0.0), 5) for r in outcome.results],
        top_score=round(float(outcome.top_score), 5),
        first_rank=first,
        all_expected_in_top5=all(e in retrieved for e in expected),
        in_pool=[e for e in expected if e in pool],
        expanded_query=outcome.expanded_query,
        answerable=bool(outcome.answerable),
        candidates=candidates(question, plan_id, bm25),
    )


def summarise(rows: list[Row]) -> dict[str, float | int]:
    n = len(rows)
    if not n:
        return {"n": 0}

    def at(k: int) -> int:
        return sum(1 for r in rows if r.first_rank is not None and r.first_rank <= k)

    return {
        "n": n,
        "hit@1": at(1),
        "hit@3": at(3),
        "hit@5": at(5),
        "mrr": round(sum(1 / r.first_rank for r in rows if r.first_rank) / n, 4),
        "full_recall@5": sum(1 for r in rows if r.all_expected_in_top5),
        "expected_in_pool": sum(1 for r in rows if r.in_pool),
    }


def sweep(answerable: list[float], unanswerable: list[float]) -> dict[str, object]:
    best = (-1, 0.0)
    for t in sorted(set(answerable + unanswerable) | {0.0}):
        correct = sum(s >= t for s in answerable) + sum(s < t for s in unanswerable)
        if correct > best[0]:
            best = (correct, t)
    in_force = (
        sum(s >= CONFIDENCE_THRESHOLD for s in answerable),
        sum(s < CONFIDENCE_THRESHOLD for s in unanswerable),
    )
    return {
        "threshold_in_force": CONFIDENCE_THRESHOLD,
        "answerable_kept_in_force": f"{in_force[0]}/{len(answerable)}",
        "unanswerable_refused_in_force": f"{in_force[1]}/{len(unanswerable)}",
        "best_threshold": best[1],
        "best_correct": f"{best[0]}/{len(answerable) + len(unanswerable)}",
        "answerable_scores": sorted(answerable),
        "unanswerable_scores": sorted(unanswerable),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=EVAL_DIR / "results" / "diagnostics")
    parser.add_argument("--dump-chunks", action="store_true", help="Also write every chunk.")
    args = parser.parse_args(argv)
    setup_logging(False)

    items = {str(i["id"]): i for i in yaml.safe_load(TESTSET.read_text(encoding="utf-8"))}
    bm25 = load_bm25()
    plans: dict[str, str] = {}

    def plan(member: str) -> str:
        if member not in plans:
            plans[member] = plan_for(member)
        return plans[member]

    def expected_of(item: dict) -> list[str]:
        return [_key(str(s["doc_id"]), int(s["page"])) for s in item.get("expected_sources") or []]

    rows: list[Row] = []
    for item_id, item in items.items():
        if not item.get("expected_sources") or item["expect"] != "answer":
            continue
        q = str(item["turns"][0])
        rows.append(measure_one(item_id, "testset", q, expected_of(item), plan(item["user"]), bm25))
        console.print(f"{item_id} rank={rows[-1].first_rank} {q[:60]}")
    for item_id, text in PARAPHRASES:
        item = items[item_id]
        rows.append(
            measure_one(item_id, "paraphrase", text, expected_of(item), plan(item["user"]), bm25)
        )
        console.print(f"~{item_id} rank={rows[-1].first_rank} {text[:60]}")

    for probe_id, text, expected in PROBES:
        row = measure_one(probe_id, "probe", text, list(expected or ()), plan("M10234"), bm25)
        rows.append(row)
        console.print(
            f"~{probe_id} rank={row.first_rank} answerable={row.answerable} top={row.top_score} {text}"
        )

    # Answerability: every rag/rag+tool first turn, as eval-retrieval calibrates.
    ans, unans = [], []
    verdicts = {
        "answerable_kept": 0,
        "answerable_n": 0,
        "unanswerable_refused": 0,
        "unanswerable_n": 0,
    }
    for item in items.values():
        if item.get("answered_by") not in ("rag", "rag+tool"):
            continue
        outcome = search(
            str(item["turns"][0]), plan_id=plan(item["user"]), top_k=5, bm25_index=bm25
        )
        if item["expect"] == "answer":
            ans.append(round(float(outcome.top_score), 5))
            verdicts["answerable_n"] += 1
            verdicts["answerable_kept"] += bool(outcome.answerable)
        elif item["expect"] == "not_found":
            unans.append(round(float(outcome.top_score), 5))
            verdicts["unanswerable_n"] += 1
            verdicts["unanswerable_refused"] += not outcome.answerable
            console.print(f"unanswerable {item['id']} top={outcome.top_score:.4f}")

    probe_ans = [r for r in rows if r.kind == "probe" and r.expected]
    probe_unans = [r for r in rows if r.kind == "probe" and not r.expected]
    verdicts["probe_answerable_kept"] = f"{sum(r.answerable for r in probe_ans)}/{len(probe_ans)}"
    verdicts["probe_unanswerable_refused"] = (
        f"{sum(not r.answerable for r in probe_unans)}/{len(probe_unans)}"
    )
    report = {
        "testset": summarise([r for r in rows if r.kind == "testset"]),
        "paraphrase": summarise([r for r in rows if r.kind == "paraphrase"]),
        "probe": summarise(probe_ans),
        "answerability": {**sweep(ans, unans), "search_verdicts": verdicts},
        "rows": [asdict(r) for r in rows],
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "diagnostics.json").write_text(json.dumps(report, indent=1), encoding="utf-8")

    lines = ["# Retrieval diagnostics (no LLM)", ""]
    for name in ("testset", "paraphrase", "probe"):
        s = report[name]
        lines.append(f"**{name}**: " + ", ".join(f"{k} {v}" for k, v in s.items()))
    lines += [
        "",
        "**answerability**: "
        + json.dumps(
            {k: v for k, v in report["answerability"].items() if not k.endswith("scores")}
        ),
        "",
    ]
    lines += [
        "| kind | id | rank | full | pool | top | question | retrieved |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r.kind[:4]} | {r.item_id} | {r.first_rank or '-'} | {'y' if r.all_expected_in_top5 else 'n'} "
            f"| {len(r.in_pool)}/{len(r.expected)} | {r.top_score:.3f} | {r.question[:60]} | {', '.join(r.retrieved)} |"
        )
    (args.out / "diagnostics.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    console.print("\n".join(lines[:6]))

    if args.dump_chunks:
        from app.rag.index_store import search_collection

        got = search_collection().get(include=["documents", "metadatas"])
        chunks = [
            {**dict(m), "text": d}
            for d, m in zip(got.get("documents") or [], got.get("metadatas") or [], strict=True)
        ]
        (args.out / "chunks.json").write_text(json.dumps(chunks, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
