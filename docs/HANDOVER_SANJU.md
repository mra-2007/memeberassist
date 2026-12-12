# Handover to Sanju — answer-quality work (12 Dec 2026)

Ali is out of Claude credits, so the remaining quality work moves to you. This page says
exactly what is done, what is left, in which order, and the prompt to give your Claude Code.

## Why this work exists

The 12 Dec evaluation (your run, `20261212T115937Z-final-cpu`) met every security target but
answer quality was low: **answer correctness 54.3%** (target ≥ 85%), **correct "I don't know"
1/5** (target ≥ 90%), **end-to-end retrieval 65.5%** (target ≥ 90%). The 32 failures are
classified in `docs/evaluation.md` → **"12 Dec failure analysis"** (causes A–G). Read that first.

## Where things stand

| Stage | What | Status |
| --- | --- | --- |
| 0 | Failure analysis (causes A–G per item) | **Done** — `docs/evaluation.md` |
| 1 | Evaluation hygiene | **Partly done — this branch `fix/eval-hygiene`** (see below) |
| 2 | Search vocabulary (B items) | Not started — needs your `final-cpu.json` |
| 3 | Answer behaviour (C, D, E items) | **Done — PR #23**, open, tests pass |
| 4 | Judge review (F items) | Optional — only if credits allow |
| Final | Full eval + latency on a fresh seed | Not started |

Also open: **PR #14 (voice)** — tested by you, ready to merge.

### Stage 1 on this branch

| Item | Status |
| --- | --- |
| 1. Tests that write data never touch the demo data | **Done.** `isolated_db` fixture in `backend/tests/conftest.py` wraps each test in a transaction that is rolled back (SQLAlchemy `join_transaction_mode="create_savepoint"`, so `commit()` inside app code only ends a savepoint). Applied to `test_pa_provider.py`, `test_appeals.py`, `test_gateway_api.py`, `test_statements.py`. **Not yet confirmed by a full `manage.py test` run — do that first.** |
| 2. `manage.py eval --reseed` (re-seed first) and the seed date in the report header; refuse to start on a polluted DB | Not started |
| 3. Date-dependent expected facts (e.g. T57 "refill due in N days") computed from the seed date, not hard-coded | Not started |
| 4. Router-call counter ("0 router calls" in the test-set run) | **Started only:** `Checkpoint` in `backend/scripts/eval_limits.py` has new `router_calls` and `leaks` fields that persist across resumed runs. Still to do: hook the router spy into the test-set run in `backend/scripts/run_eval.py`, add to these fields, and print them in the report. |
| 5. Mark latency in the eval report as indicative; point to `manage.py latency` | Not started |

## Order of work

1. **Merge PR #14 (voice)** if Ali hasn't.
2. **Finish Stage 1 on this branch** (`git fetch`, `git checkout fix/eval-hygiene`). Run
   `uv run python manage.py test` (0 failed), push, mark this pull request ready, merge.
3. **Merge PR #23 (Stage 3)** — run `manage.py test` on it first (it was tested on a SQLite copy).
4. **Stage 2** — put your `20261212T115937Z-final-cpu.json` in `eval/results/`. Start by tracing
   **T03** end to end: which text reaches `expand_query` — the member's words or the planner's
   rewrite? The physical-therapy → rehabilitation mapping already exists, so fix the wiring first
   and add synonyms only for gaps the trace shows are missing.
5. **Final run** on a freshly seeded database:
   `uv run python manage.py eval --reseed --label final` then `uv run python manage.py latency`.
   A full run plus RAGAS needs more than the free Gemini/Groq quota in one day — use
   `--resume` across days, or a paid key for that run.

## Rules (same as always)

- Never edit `eval/testset.yaml` expectations just to pass. A change needs evidence from the plan
  documents, its own commit, and a line under "Test-set corrections" in `docs/evaluation.md`.
- Never weaken a guard, masking or the output guard to raise a score.
- `uv sync --all-extras` (never a partial sync — it removed Presidio once).
- `manage.py test` before every merge. Never commit `.env`.

## Prompt for your Claude Code

```
Read CLAUDE.md, PROGRESS.md, docs/evaluation.md (the "12 Dec failure analysis") and docs/HANDOVER_SANJU.md.
I'm on branch fix/eval-hygiene. Finish Stage 1 items 2–5 exactly as listed in HANDOVER_SANJU.md
(item 1 is done; item 4 is half done in eval_limits.py). Do not touch answer prompts or gateway
logic (that is PR #23). Keep live AI calls at zero. Run `uv run python manage.py test 2>&1 | tail -5`
before committing (0 failed). Commit on this branch, push, and tell me when it's ready to merge.
```
