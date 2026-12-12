"""Find the fastest reranker set-up on this machine that keeps retrieval accuracy.

    uv run python manage.py rerank-bench

Uses the real index, the real test set and the real reranker weights; no
language model is called, so it costs no API quota. Takes about 15-20 minutes.

1. **Accuracy, per engine.** For each engine (PyTorch, ONNX, ONNX int8) every
   test question's candidates are reranked exactly as in chat (same candidates,
   same per-document cap, same top 5), and the hit rate is counted the same way
   as ``manage.py eval-retrieval``. Candidates are fetched once and shared, so
   engines are compared on identical input.
2. **Speed, per thread count.** For each engine, the first few questions are
   timed with several CPU thread counts. On laptops with fast and slow cores,
   fewer threads is often faster.

Engines that are not installed (``--extra rerank-onnx``, ``--extra
rerank-openvino``) or need hardware this machine lacks are skipped and say so.

It ends by printing the fastest set-up whose hit rate is at least PyTorch's,
as the lines to put in ``.env``.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from dataclasses import dataclass

from rich.table import Table

from app.ai.reranker import BACKENDS, BATCH_SIZE, Scorer, load_scorer
from app.rag.answer import expand_query
from app.rag.index_store import load_bm25
from app.rag.retrieve import (
    FINAL_TOP_K,
    RERANK_CANDIDATES,
    Retrieved,
    _cap_per_document,
    bm25_search,
    reciprocal_rank_fusion,
    rerank_passage,
    vector_search,
)
from scripts._common import console, setup_logging
from scripts.eval_retrieval import RAG_ANSWERED, _source_key, load_testset, plan_for


@dataclass
class Case:
    """One test question with its fused candidates, ready to rerank."""

    question: str
    plan_id: str | None
    candidates: list[Retrieved]
    expected: list[str]


@dataclass
class Run:
    """How one engine and thread count did."""

    backend: str
    threads: int
    seconds: list[float]
    hits: int | None = None
    scored: int | None = None

    @property
    def median(self) -> float:
        return statistics.median(self.seconds) if self.seconds else 0.0


def load_cases() -> list[Case]:
    """Every document-answerable test question with expected sources, as eval-retrieval reads them."""
    bm25 = load_bm25()
    plans: dict[str, str] = {}
    cases: list[Case] = []
    for item in load_testset():
        if item.get("answered_by") not in RAG_ANSWERED or not item.get("expected_sources"):
            continue
        member = str(item.get("user") or "")
        if member and member not in plans:
            plans[member] = plan_for(member)
        plan_id = plans.get(member)
        question, _ = expand_query(str(item["turns"][0]))
        fused = reciprocal_rank_fusion(
            vector_search(question, plan_id=plan_id),
            bm25_search(question, plan_id=plan_id, index=bm25),
            plan_id=plan_id,
        )[:RERANK_CANDIDATES]
        expected = [_source_key(str(s["doc_id"]), int(s["page"])) for s in item["expected_sources"]]
        cases.append(Case(question, plan_id, fused, expected))
    return cases


def top_keys(case: Case, scores: list[float]) -> list[str]:
    """The top 5 sources chat would show, given these rerank scores."""
    scored = sorted(
        (
            Retrieved(
                chunk=c.chunk, vector_score=c.vector_score, vector_rank=c.vector_rank,
                bm25_score=c.bm25_score, bm25_rank=c.bm25_rank, rrf_score=c.rrf_score,
                rerank_score=s,
            )
            for c, s in zip(case.candidates, scores, strict=True)
        ),
        key=lambda r: -(r.rerank_score or 0.0),
    )  # fmt: skip
    kept = _cap_per_document(scored, top_k=FINAL_TOP_K, plan_id=case.plan_id)
    return [_source_key(r.chunk.doc_id, r.chunk.page) for r in kept]


def score(model: Scorer, case: Case) -> tuple[list[float], float]:
    """Rerank one case; returns the scores and the seconds it took."""
    pairs = [(case.question, rerank_passage(c.chunk)) for c in case.candidates]
    started = time.perf_counter()
    raw = model.predict(pairs, batch_size=BATCH_SIZE, show_progress_bar=False)
    return [float(x) for x in raw], time.perf_counter() - started


def run_accuracy(backend: str, cases: list[Case]) -> Run:
    """Hit rate and timing over every case, at the default thread count."""
    model = load_scorer(backend)
    score(model, cases[0])  # first call pays one-off set-up; not timed
    run = Run(backend, 0, [], hits=0, scored=len(cases))
    for case in cases:
        scores, seconds = score(model, case)
        run.seconds.append(seconds)
        if any(key in case.expected for key in top_keys(case, scores)):
            run.hits = (run.hits or 0) + 1
    return run


def run_speed(backend: str, threads: int, cases: list[Case]) -> Run:
    """Timing only, at one thread count."""
    model = load_scorer(backend, threads=threads)
    score(model, cases[0])
    return Run(backend, threads, [score(model, case)[1] for case in cases])


def thread_counts() -> list[int]:
    """Thread counts worth trying on this machine."""
    cores = os.cpu_count() or 4
    return sorted({n for n in (4, 6, 8, 12, cores // 2, cores) if 2 <= n <= cores})


def main(argv: list[str] | None = None) -> int:
    """Measure every engine and thread count, then recommend one."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speed-questions", type=int, default=4)
    parser.add_argument("--engines", default=",".join(BACKENDS))
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    setup_logging(args.verbose)
    engines = [e.strip() for e in args.engines.split(",") if e.strip()]

    console.print("Fetching candidates for every test question...")
    cases = load_cases()
    if not cases:
        console.print("[red]No test questions with expected sources.[/red]")
        return 1

    console.print(f"{len(cases)} questions. Step 1 of 2: accuracy per engine.")
    accuracy: dict[str, Run] = {}
    for backend in engines:
        console.print(f"  {backend}...")
        try:
            accuracy[backend] = run_accuracy(backend, cases)
        except Exception as error:  # engine not installed, or no such device here
            console.print(f"  [yellow]{backend} skipped: {str(error)[:160]}[/yellow]")

    table = Table(title="Step 1: accuracy and speed per engine (default threads)")
    for column in ("Engine", "Hit rate", "Median s/question", "Max s/question"):
        table.add_column(column)
    for run in accuracy.values():
        table.add_row(
            run.backend, f"{run.hits}/{run.scored}", f"{run.median:.2f}", f"{max(run.seconds):.2f}"
        )
    console.print(table)

    reference = accuracy.get("torch")
    bar = reference.hits if reference and reference.hits is not None else 0
    good = [b for b, run in accuracy.items() if (run.hits or 0) >= bar]

    speed_cases = cases[: args.speed_questions]
    counts = thread_counts()
    console.print(
        f"Step 2 of 2: speed with {counts} threads on {len(speed_cases)} questions, "
        f"for {', '.join(good)}."
    )
    runs: list[Run] = []
    for backend in good:
        # Graphics hardware has no CPU thread setting: time it once.
        for threads in [0] if backend.endswith("-gpu") else counts:
            runs.append(run_speed(backend, threads, speed_cases))
            label = "gpu" if backend.endswith("-gpu") else f"{threads} threads"
            console.print(f"  {backend}, {label}: {runs[-1].median:.2f} s")

    table = Table(title="Step 2: median seconds per question by thread count")
    table.add_column("Engine")
    for threads in counts:
        table.add_column(f"{threads} thr")
    for backend in good:
        timed = {r.threads: f"{r.median:.2f}" for r in runs if r.backend == backend}
        if 0 in timed:  # graphics: one number for every column
            table.add_row(backend, *[timed[0]] * len(counts))
        else:
            table.add_row(backend, *[timed.get(n, "") for n in counts])
    console.print(table)

    if not runs:
        console.print("[red]No engine matched PyTorch's hit rate.[/red]")
        return 1
    best = min(runs, key=lambda r: r.median)
    console.print(
        f"\nBest: {best.backend} with {best.threads} threads, {best.median:.2f} s per question, "
        f"hit rate {accuracy[best.backend].hits}/{accuracy[best.backend].scored} "
        f"(PyTorch default: {bar}/{len(cases)}, {reference.median if reference else 0:.2f} s)."
    )
    console.print("Put these two lines in .env:")
    console.print(f"RERANKER_BACKEND={best.backend}")
    console.print(f"RERANKER_THREADS={best.threads}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
