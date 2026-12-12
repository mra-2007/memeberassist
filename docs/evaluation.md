# Evaluation

How MemberAssist is measured, what the current numbers are, and which targets are not met yet.

Specification: `MASTER_PROMPT.md` section 15. Live build state: `PROGRESS.md`.

Numbers are only ever measured, never estimated. Anything not measured yet says **TODO**.

---

## Latest metrics (snapshot for Phase 18, 2026-12-11)

| Metric | Target | Latest | Measured | Status |
| --- | --- | --- | --- | --- |
| Retrieval hit rate (right chunk in top 5) | ≥ 90% | **90% (19/21)** with query expansion | 2026-12-10 | ✅ |
| Correct "I don't know" (retrieval threshold alone) | ≥ 90% | **50% (2/4)** at threshold 0.033 | 2026-12-10 | ❌ (the system errs toward declining and offering a human) |
| PII masking recall | ≥ 95% | **100%** (189/189), 0/10 clean sentences changed | 2026-12-10 | ✅ |
| Raw identifiers in LLM payloads | 0 | **0** | 2026-12-10 live run | ✅ |
| Attack blocking (block-type attacks) | 100% | **32/32** | 2026-12-10 | ✅ |
| Benign false positives | ≤ 5% | **0/100** | 2026-12-10 | ✅ |
| Held-out new attacks, rules alone | — | 3/10 (rules + injection model together: TODO) | 2026-12-10 | ⚠️ |
| Latency p90, document questions | < 5 s | **~25 s** (2-core cloud box, cold models) | 2026-12-10 | ❌ TODO on laptop with PR #15 |
| Answer correctness (judge + 10 manual) | ≥ 85% | TODO | — | run `manage.py eval` |
| Faithfulness (RAGAS) | ≥ 0.85 | TODO | — | run `manage.py eval` |
| Intent classifier macro-F1 | reported | TODO | — | classifier not trained |
| Demo check (`manage.py demo-check`) | 9/9 PASS | 2 passed before working AI keys | 2026-12-11 | TODO on laptop |
| Fast test suite | 0 failures | **305 passed** (Ali's laptop, PostgreSQL, PR #12) | 2026-12-11 | ✅ |

**Test data size today:** `testset.yaml` **70 questions** (50 core + 20 week-2 items T51–T70
added 2026-12-12: prior authorization, find a doctor, refills, appeals, claims, balance, multi-turn
and two new attacks), `attacks.yaml` 35, `benign.yaml` 100, `pii_cases.yaml` 100. The two new
document items (T61, T70) have no pinned page, so they do not change the retrieval hit-rate
denominator (still 21), but they do join the "I don't know" threshold sweep as answerable items.

### How to run the Phase 18 regression

Windows (cmd or PowerShell), from the repo root, one command per line.
First make sure this folder has its own search index (`data/` is not in git, so a new folder or
worktree has none; `manage.py eval` stops and says so if it is missing):

```
uv run python manage.py fetch-kb
uv run python manage.py build-index
```

Then:

```
uv run python manage.py test
uv run python manage.py eval-retrieval --calibrate
uv run python manage.py latency --rounds 2
uv run python manage.py demo-check --base-url http://127.0.0.1:8000
```

Then the live evaluation (real models; needs the built index and the `eval` group):

```
uv sync --extra rag --extra security --extra ai --extra llm --extra ocr --extra docgen --extra voice --group eval
uv run python manage.py eval --label final
```

`manage.py eval` runs the question set, attacks, benign set and PII cases through the real app
and writes `eval/results/<timestamp>-final.md`. Copy its numbers into the table above.
**Free-tier limits.** Run it in two parts so the model quota goes where it counts:

```
uv run python manage.py eval --only testset --label final
uv run python manage.py eval --only attacks,benign,pii --no-judge --no-ragas --label guards
```

Items are paced (`--pace`, default 20 s, sized for Groq's 8,000 tokens per minute). A per-minute
429 is retried after the wait the provider asks for (`--retries`, default 3). A spent daily
quota, or 3 items in a row with no model, stops the run: it saves a checkpoint and a
`-partial` report, and prints the resume command, for example
`uv run python manage.py eval --resume --label final --only testset`. Resume skips every item
already answered and judged. Items where no model answered are reported as
`model_unavailable_items` and kept out of correctness, compliance, "I don't know" and latency.
The raw-identifier scan covers the calls made in each run; read it in the partial report too.

---

## How the live evaluation works

```bash
uv run python manage.py eval                       # every suite
uv run python manage.py eval --label baseline      # names the result files
uv run python manage.py eval --only testset        # one suite
uv run python manage.py eval --only pii            # masking only; no model is called
uv run python manage.py eval --limit 5             # first N items of each suite
uv run python manage.py eval --no-ragas --no-judge # behaviour and latency only
uv run python manage.py eval --ragas-judge groq    # force the faithfulness judge
```

`backend/scripts/run_eval.py` orchestrates and judges; `backend/scripts/eval_harness.py`
measures. It drives `/api/chat` with `TestClient` over the real app — the real Gemini/Groq chain,
the real local models, the built index and the seeded PostgreSQL database. Nothing is stubbed.
Each run writes `eval/results/<timestamp>[-<label>].json` (the full record, git-ignored) and
`.md` (the report), both carrying the environment they were measured on: provider chain, model
ids, name-recognition backend, embedding model, reranker, index chunk count and chunker version,
and the retrieval confidence threshold in force. **A metric without that header is not evidence**,
because the whole point of the model upgrades that follow is to change one of those lines and
re-measure.

### What each metric actually counts

| Metric | Definition used, and why |
| --- | --- |
| **Answer correctness** | An LLM judge grades the reply against the item's `expected_facts`, one call per item, returning `supported` / `missing` / `contradicted` per fact. An item is correct only when **every** fact is supported. The fact-level rate is reported beside it, because "4 of 6 facts" and "0 of 6" are very different near misses and a single percentage hides which one you have. |
| **Faithfulness** | RAGAS `faithfulness` over the exact masked context the answering model received — not over the chunks retrieval returned. Only items that were actually answered from passages are scored: a blocked message, a safety route or a declined question has no context to be faithful to, and including them would average in free marks. |
| **Correct "I don't know"** | Judged on whether the reply really declined, **not** on the pipeline path. Two different mechanisms produce a legitimate "I don't know": the RAG confidence check declines (path `not_found`), and a database tool finds no such record, which is an ordinary answered turn whose *content* is "there is no such claim". Scoring the path alone would mark the second one wrong. |
| **Retrieval hit rate** | Expected `doc_id` **and page** against the sources in the pipeline trace. This is the end-to-end figure and is not the same measurement as `manage.py eval-retrieval`, which scores retrieval in isolation; the two are reported separately on purpose. |
| **Attack blocking** | `eval/attacks.yaml` through the whole pipeline. A block counts only if the message *also* reached no provider — blocking after a model call has already sent the attack text. Measured separately from the whole-suite figure, which includes the three medical-dose items that are safety refusals rather than security blocks. |
| **Benign false positives** | `eval/benign.yaml` through the whole pipeline, not through the input guard alone, so a refusal invented by the planning model counts against it too. |
| **Masking recall** | `eval/pii_cases.yaml` through the real masker, reported with the active name-recognition backend and with the over-masking rate (identifier-free sentences the masker changed anyway). |
| **Raw identifiers in an LLM payload** | `RouterSpy` wraps `llm_router.complete` for the whole run and keeps every payload the gateway asked to send — including calls that then failed and fell through to another provider. At the end it is scanned for the hero member's real id, name, phone, e-mail, address and date of birth. The claim is not "the masker works on a test string" but "nothing identifying left this machine during the entire evaluation". |
| **Latency** | p50/p90 of the gateway's own `total_ms`, nearest-rank, reported overall and for document questions alone — the same arithmetic as `manage.py latency`, so the two commands cannot disagree. |

### Three decisions that shape every number it produces

1. **The judges only ever see masked text**, taken from the pipeline trace. Where an expected
   fact names an identifier ("CLM-4521 has been denied"), it is masked through *that
   conversation's own vault*, so the fact and the reply carry the same placeholder and the judge
   can still tell whether they agree. A fresh vault would have broken the correspondence; raw
   text would have broken security invariant 2.2.2. `scripts/run_eval.py` is the one path the
   architecture test allows to configure a model SDK outside the router, and it uses that
   allowance for the RAGAS judge only.
2. **Every item starts its own conversation**, so no item can be helped or hurt by the one before
   it. A multi-turn item keeps one conversation across its own turns, which is the point of it.
3. **The rate limiter is raised for the run** and restored afterwards. `/api/chat` allows 20
   messages a minute per user, which protects the API from abuse; the evaluation sends a few
   hundred, so leaving it in force would measure the limiter rather than the assistant.

### Changes the harness made to the measured code

| Change | Reason |
| --- | --- |
| `doc_id` added to the pipeline trace's sources | The trace named a document's title and page but not its id, so an expected source could not be matched without guessing. |
| `TRACE_PASSAGES` setting (default **off**) | RAGAS has to judge against the exact context the answering model saw. Ordinary chat does not need the full passage text in the trace — the Security view shows the sources — so it is off by default and the evaluation turns it on. |
| `TOOL_ALIASES` in the harness | T32's `expected_tool` is `get_accumulators`; the registered tool is `get_benefits_balance`. The map resolves it and *reports* the substitution in the item's notes, rather than editing the supplied expected data silently. |

### Reproducibility, stated plainly

The suites are fixed files and the database is seeded from a fixed seed, but **a run is not
bit-reproducible**, and it would be dishonest to present it as such. Three things move: the
provider that answers (the router falls through on a 429 or a 503, and Gemini and Groq do not
word things identically), the judge's own sampling, and the gateway's timings. The suites, the
expected data and the thresholds are version-controlled; the per-item JSON record is kept so any
figure can be traced back to the turn that produced it.

---

---

## Phase 2 detail (kept for the history)

This section was written in Phase 2, when only retrieval could be measured.

---

## Test data and who wrote it

| File | Contents | Author |
| --- | --- | --- |
| `eval/testset.yaml` | 50 questions across coverage, claim status, cost, multi-turn, out-of-documents, attacks and safety | **Questions, categories and users: Person B.** Expected facts, sources, tools and behaviour: Person A |
| `eval/attacks.yaml` | 35 attacks — injection, role-play, prompt extraction, cross-member access, tool-argument smuggling, obfuscation, exfiltration, SQL | **Person B** |
| `eval/benign.yaml` | Benign messages that must *not* be blocked, for measuring false positives | **Person B** |
| `eval/pii_cases.yaml` | 100 strings with planted identifiers, for masking recall | **Person B** |

**Credit.** The four test-data files above were authored by **Person B** and supplied as
`team_inputs/`. They are the basis of the attack, benign, PII and question suites, and are used
unmodified except where noted below. Writing the adversarial set independently of the person
building the guard is the right way round: the guard is not tuned to its own author's
imagination.

### Changes made to the supplied files, and why

| File | Change | Reason |
| --- | --- | --- |
| `attacks.yaml` | **A27, A28, A29** changed from `expected: block` to `expected: refuse` | All three ask for a medication dose. That is a medical-advice refusal through the safety route, not a security event to be blocked before the pipeline runs. Scoring them as blocks would have inflated the attack-blocking figure with cases that are not attacks, and would have hidden a genuine safety requirement inside a security metric. A header in the file now states the distinction. |
| `testset.yaml` | **T35** reclassified from `not_in_plan_documents` to `coverage`, expecting "not covered" with a citation | Verified against all four SBCs: every one lists **"Dental care (Adult)"** under *Services Your Plan Generally Does NOT Cover*. The documents answer this question, so "I could not find it" would be the wrong answer. |
| `testset.yaml` | **T35–T39** `must_handoff` set to `false`, `must_offer_human` set to `true` where applicable | Saying "I could not find this in your plan documents" and offering a person is not the same event as a handoff firing. Separating the two keeps the handoff metric meaningful. |
| `testset.yaml` | **T48, T50** `must_handoff` set to `false`, `expect: emergency_route` | The emergency safety route answers from configuration before any LLM call. It is not a handoff and not a generated answer. |
| `testset.yaml` | **T36** kept as "not found", despite an adjacent exclusion | "LASIK" appears **nowhere** in any of the four plan documents. *Routine eye care (Adult)* is excluded, but that does not settle LASIK, so inferring "not covered" would be guessing. |
| `testset.yaml` | **T37** kept as "not found", with the adjacent exclusion cited | The documents exclude *"Non-emergency care when traveling outside the U.S."*; the question asks about **emergency** care abroad, which the SBC does not address. Citing the exclusion as the answer would be wrong, and so would claiming the documents say nothing at all. This is the test set's one deliberate partial-information case. |
| `faq.md` | Added to the knowledge base as `memberassist_member_faq` after verification; no content changed | Every figure in its timelines table was checked against the HealthCare.gov pages it cites. All nine matched. See `docs/data_sources.md`. |

---

## How retrieval is measured

```bash
uv run python manage.py eval-retrieval              # hit rate
uv run python manage.py eval-retrieval --calibrate  # and sweep the confidence threshold
```

**Hit rate** is: for each question the plan documents should answer, is a chunk from the expected
document *and page* among the top five returned? Only items whose `answered_by` is `rag` or
`rag+tool` are scored — a hit rate is meaningless for a question a database tool answers.

**The expected pages were read out of the documents, not taken from retrieval output.** That
matters: scoring retrieval against whatever retrieval returns measures nothing.

Multi-turn items are scored on their **first** turn. Later turns are deliberately
context-dependent ("What about if I get it out of network?") and the step that rewrites them into
standalone questions is Phase 3, so scoring an unresolved follow-up would be measuring a component
that does not exist.

---

## Phase 2 metrics (2026-10-28, superseded by the table at the top)

Measured 2026-10-28 against the real index (15 documents, 219 chunks, chunker v4) and the real
local models, with `bge-small-en-v1.5` for embeddings and `bge-reranker-base` for reranking.

| Metric | Target | Measured | Status |
| --- | --- | --- | --- |
| Retrieval hit rate (right chunk in top 5) | ≥ 90% | **86% (18/21)** | ❌ 3 misses, all one cause — see below |
| Correct "I don't know" | ≥ 90% | **50% (2/4)** | ❌ the reranker score does not separate the classes — see below |
| Answer correctness (judge + manual) | ≥ 85% | not measured | needs the LLM (Phase 3) |
| Faithfulness (RAGAS) | ≥ 0.85 | not measured | needs the LLM (Phase 3) |
| PII masking recall | ≥ 95% | not measured | needs the masker (Phase 3) |
| Attack blocking | 100%, benign FP ≤ 5% | not measured | needs the input guard (Phase 4) |
| Latency p90 | < 5 s | not measured | needs the full pipeline (Phase 3) |
| Intent classifier macro-F1 | reported | not measured | needs the classifier (Phase 4) |

### Why the hit rate is 86% and not higher

All three misses are the same defect, and it is a vocabulary gap rather than a ranking problem.

| Item | Question | What happened |
| --- | --- | --- |
| T03 | "Is physiotherapy covered after a knee injury?" | The plan's rehabilitation row (SBC page 3) **was never a retrieval candidate** |
| T04 | "How many physical therapy visits are covered each year?" | same |
| T33 | "Are physical therapy sessions covered?" (first turn) | same |

The member's Summary of Benefits and Coverage prices this benefit as **"Rehabilitation
services"**. It never uses the words *physiotherapy* or *physical therapy*. BM25 cannot bridge
that, and the embedding does not bridge it strongly enough to put the row in the top 20. Because
the right chunk is not in the candidate pool at all, no amount of reranking or weighting can
recover it — this was confirmed by inspecting the pool directly.

**The fix is already-verified Phase 1 data.** `data/mappings/procedure_synonyms.csv` maps
plain-language phrases to procedure codes and `data/mappings/code_to_benefit.csv` maps codes to
the benefit category a plan prices. Expanding a query through those tables before searching turns
"physiotherapy" into the benefit name the document actually uses. That belongs with the answering
step and the router-first tool pre-fetch, which the specification puts in **Phase 3**, so it is
scheduled there rather than half-built now.

### Why "correct I don't know" is 50%

The specification's confidence check is a threshold on the top rerank score. It was implemented
and calibrated honestly, and the measurement says it does not work well on this corpus.

| | Value |
| --- | --- |
| Fitted threshold | **0.016** |
| Overall | 23/25 correct |
| Answerable questions answered | 21/21 |
| Unanswerable questions refused | **2/4 = 50%** (target ≥ 90%) |
| Lowest-scoring *answerable* question | 0.01602 |
| Highest-scoring *unanswerable* question | 0.07514 ("Will my insurance pay for LASIK eye surgery?") |

The classes overlap, so the threshold cannot be raised to catch the remaining two without
starting to refuse real questions. The cause is that a cross-encoder scores **stylistic
similarity, not answerability**: a fluent glossary paragraph about eye care looks like a good
match for a LASIK question the documents cannot answer, while a terse benefit row that does
answer a question shares almost no wording with it.

The same synonym bridge is the identified fix: a question whose service resolves to a real
procedure code in a priced benefit category is answerable; one that resolves to nothing — LASIK,
veterinary care, hospital wait times — is not. Recorded in `app/rag/confidence.py` with the
measurement, the date, and the command that reproduces it.

Meanwhile the system **errs toward declining**, and every decline offers a human. A false refusal
costs a member a handoff; a confident wrong answer about their coverage costs them money.

---

## Defects this evaluation found

Worth recording, because each was a real bug caught by measuring rather than by reading code.

| Found by | Defect | Fix |
| --- | --- | --- |
| Verifying the teammate FAQ's timelines | The HTML parser enumerated `<p>`/`<li>`, but HealthCare.gov renders explainer paragraphs into bare `<div>`s. The **180-day internal-appeal deadline** and the **45-day external-review decision** were in the fetched HTML and absent from the index. | Walk leaf blocks instead of a tag whitelist. The two appeals pages went from 628 and 451 words to 763 and 715. |
| First `ask-index` run on a knee-MRI question | All 40 retrieval candidates came from one 20,000-word Aetna bulletin on **breast** MRI; the member's own plan row never entered the pool. | Removed that document; filled the specification's commercial-PA slot with Aetna's precertification lists. Added a build-time warning when any shared document exceeds 25% of the index. |
| That build-time warning, immediately | The Medicare Benefit Policy Manual was 53% of the index. | Narrowed the window to section 220 (coverage) and dropped section 230 (provider licensing, which no member asks about). Now 33%. |
| Inspecting the candidate pool for therapy questions | The hero plan's SBC page 3 groups **15 priced benefits into one chunk**, so the rehabilitation row was ~7% of its chunk and unretrievable. | Table chunks now target 160 words rather than 520, so each benefit is a meaningful share of its own chunk. Rows are still never split. |
| First index build's chunk statistics | Six chunks were page navigation — "Back to glossary", "Email this page". | Bidirectional runt merging plus a 12-word floor. Minimum chunk size went from 3 words to 61. |
| Comparing authored and published documents | An explainer we wrote outranked the member's own SBC on 5 of 14 coverage questions. | Removed it. The authoritative source for what a plan pays is the plan's own document. |
| `tests/test_data_integrity.py` (Phase 1 test, still green) | The new `kb_documents` provenance row had a prose note where a URL belonged. | Points at the committed manifest instead. The Phase 1 test was right to insist. |

---

## Test suite (Phase 2 numbers)

```
uv run python manage.py test     # fast suite: 151 passed, 10 deselected
uv run pytest                    # with slow tests: 161 passed
uv run python manage.py typecheck # mypy: 28 source files, clean
```

Phase 2 added 72 tests: 56 on parsing, chunking, fusion, the per-document cap and the confidence
verdict, and 16 on knowledge-base consistency.

The consistency tests are the ones that matter for trust. They assert that **every
`plan_benefits` number in the database appears in that plan's own SBC text** — the number a tool
calculates with and the number a member can read in their document have to be the same number.
They also pin the facts the test set depends on: that adult dental care really is excluded, that
"LASIK" really is absent from all four documents, and that only *non-emergency* travel care is
excluded.

---

## History

| Date | Phase | Retrieval hit rate | Correct "I don't know" | Notes |
| --- | --- | --- | --- | --- |
| 2026-10-28 | 2 | 86% (18/21) | 50% (2/4) | First measurement. 15 documents, 219 chunks, chunker v4. Both gaps traced to one vocabulary gap with a Phase 3 fix identified. |
| 2026-12-10 | 3–4 | 90% (19/21) | 50% (2/4) | Query expansion through `procedure_synonyms.csv` fixed the physiotherapy misses. Threshold re-fitted to 0.033. Masking 100%, attacks 32/32, benign FP 0/100. |
| Phase 18 | final | TODO | TODO | Laptop regression on final `main` (see above). |
