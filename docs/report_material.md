# Report and slide material

Ready-to-copy material for the team report and slides. Detail lives in the linked docs; this
file keeps the short versions in one place. Structure of the report itself: `report_outline.md`.

---

## 1. One-line pitch

A secure insurance assistant that helps members understand their coverage, claims and costs, and
gets them to a human when it can't help.

Three Evernorth case studies in one product: **conversational agent** (primary),
**prior-authorization automation**, and **claims & utilization analytics**.

---

## 2. Architecture (for one slide)

```mermaid
flowchart LR
    UI[React app] --> API[FastAPI]
    API --> GW["SecureGateway (8 layers)"]
    GW --> LM["Local models (private)"]
    GW --> R["llm_router: Gemini -> Groq -> OpenRouter (masked text only)"]
    GW --> T[Tools]
    T --> RAG["Plan documents: Chroma + BM25 + reranker"]
    T --> DB[(PostgreSQL)]
    GW --> A[Hash-chained audit]
```

Key line for the slide: **rules come from documents (RAG, cited); personal facts come from tools
(database, signed-in member only). Member data never enters the vector index.**

Full diagrams: `docs/architecture.md`.

---

## 3. AI stack table

| Model | Where | Job |
|---|---|---|
| Gemini 3.5 Flash | Cloud | Tool planning, cited answers, explanations, appeal grounds |
| Groq gpt-oss-120b / gpt-oss-20b | Cloud | Fallback reasoning / fast auxiliary tasks |
| Gemini Flash-Lite, OpenRouter | Cloud | Backups |
| bge-small-en-v1.5 | Local | Embeddings |
| bge-reranker-base | Local | Reranking |
| deberta-v3 prompt-injection-v2 | Local | Attack detection |
| distilroberta emotion | Local | Frustration and sentiment |
| Presidio + spaCy en_core_web_lg | Local | PII/PHI masking |
| RapidOCR | Local | Reading uploaded statements |
| faster-whisper base.en | Local | Voice input (pending PR #14) |

Rules that are not AI, named plainly: cost calculator, suggestion chips, letter review, PA
readiness check. Full table with licences and sizes: `docs/ai_stack.md`.

---

## 4. Security layers (for one slide)

1. Identity and access (JWT cookie, CSRF, roles, ownership from DB)
2. Input guard (rules + injection model + LLM judge)
3. PII/PHI masking (Presidio + custom recognizers + per-session deny-list)
4. Locked LLM call (system prompt, canary, tool allowlist)
5. Safe tool execution (validated arguments, ownership check, minimal fields)
6. Output guard (IDs, canary, medical advice, links, citations)
7. Unmask only after the output guard passes
8. Hash-chained audit log

Threat model and tests: `docs/security.md`.

---

## 5. Metrics (fill the TODOs from the Phase 18 laptop run)

| Metric | Target | Result |
|---|---|---|
| Retrieval hit rate | ≥ 90% | **90% (19/21)** |
| PII masking recall | ≥ 95% | **100% (189/189)** |
| Raw IDs sent to any LLM | 0 | **0** |
| Attacks blocked | 100% | **32/32** |
| Benign false positives | ≤ 5% | **0/100** |
| Correct "I don't know" | ≥ 90% | 50% (2/4); errs toward declining + human |
| Latency p90 | < 5 s | ~25 s on a 2-core cloud box; laptop: TODO |
| Answer correctness | ≥ 85% | TODO |
| Faithfulness (RAGAS) | ≥ 0.85 | TODO |
| demo-check | all PASS | TODO |
| Fast test suite | 0 failures | 305 passed (laptop, 2026-12-11) |

Honest-results line for the report: the two misses are understood. "I don't know" fails because
a cross-encoder scores wording, not answerability; latency is dominated by the CPU reranker (PR #15
targets it).

---

## 6. Screenshots

Already in the repo (`docs/screenshots/demo-01.png` … `demo-16.png`): frontend integration run
before live AI keys. Also in the project files: Phase 17 insights dashboard, speed and fallbacks
panel, Phase 9 upload button.

To capture with live AI for the final report (save as `docs/screenshots/final-NN-name.png`):

| # | Screen |
|---|---|
| 01 | Login page with the synthetic-data badge |
| 02 | Knee MRI answer with citation and the Security view open |
| 03 | Security view close-up: masked text, model scores, sources, timings |
| 04 | Denied claim CLM-4521 explanation with suggestion chips |
| 05 | Cost estimate with breakdown |
| 06 | Blocked attack (M10555) with the checks that fired |
| 07 | Agent console: handoff summary and mood badge / frustration chart |
| 08 | Statement upload and its explanation |
| 09 | Appeal letter PDF |
| 10 | Find a doctor cards and refill cards |
| 11 | Admin Insights: claims analytics + sentiment |
| 12 | AI stack status page (all models loaded) |
| 13 | Audit log with chain verified |
| 14 | Voice input (only if PR #14 is merged) |

---

## 7. Limitations (for the last slide)

- All members, claims and logins are synthetic; plans, prices, codes and documents are real.
- No medical advice; emergencies get a fixed safety message with no model call.
- Costs are Medicare-benchmark estimates, not contracted rates.
- People make PA decisions; the app only checks readiness.
- Free-tier cloud models: rate limits, and prompts may be reviewed (we send masked data only).
- Privacy mode (Ollama) not available on the 13.7 GB laptop.
- Intent classifier and drug coverage (RxNav/openFDA/CMS) not built.
- English only. Not a certified or HIPAA-compliant system.
