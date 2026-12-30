# AI stack

Plain summary: cloud models write and plan answers, but only ever see masked text. Small local
models do the private, fast jobs: search, ranking, attack detection, mood, PII detection, OCR and
(pending) speech-to-text. Rules that are rules (cost maths, suggestion chips, letter review) are
written in Python and are **not** called AI.

Live status of every model: admin **AI stack status** page, or `GET /api/health/models`.
Model IDs for cloud providers are configuration (`.env`), chosen by `manage.py check-models`.

"TODO" below means not measured yet; it will be filled from the Phase 18 laptop run
(`manage.py latency`, `manage.py download-models`). No number here is estimated.

---

## 1. Cloud language models (masked text only)

| Model | Job | Configured as | Measured |
|---|---|---|---|
| Gemini 3.5 Flash | Main reasoning: tool planning, cited answers, explanations, appeal grounds | `GEMINI_MAIN_MODEL` | check-models 979 ms (2026-12-10) |
| Gemini Flash-Lite | Backup for auxiliary tasks | `GEMINI_LITE_MODEL` | check-models 499 ms |
| Groq `gpt-oss-120b` | First fallback for main reasoning | `GROQ_MAIN_MODEL` | check-models 554 ms |
| Groq `gpt-oss-20b` | Auxiliary: follow-up rewrite, handoff summary, borderline-injection judge | `GROQ_FAST_MODEL` | check-models 458 ms |
| OpenRouter free model | Second fallback | `OPENROUTER_MODEL` (optional) | TODO |
| Ollama local model | Optional privacy mode | `OLLAMA_MODEL` | Not available: laptop has 13.7 GB RAM, spec needs 16 GB (blocker B4) |

Order: `MAIN_LLM_ORDER=gemini,groq,openrouter`, `AUX_LLM_ORDER=groq_fast,gemini_lite`. On a 429,
5xx or timeout the router falls through to the next provider at once (SDK retries are off) and
records which model answered. A real Gemini 503 → Groq fallback was seen on 2026-12-10. Fallback
counts appear on the Insights dashboard (Phase 17).

Only `backend/app/gateway/llm_router.py` may import an LLM SDK (`test_architecture.py`).

---

## 2. Local models

| # | Model | Job | Licence | Size on disk | Latency |
|---|---|---|---|---|---|
| 1 | `BAAI/bge-small-en-v1.5` | Embeddings for plan-document search | MIT | ~130 MB (33M params) | TODO |
| 2 | `BAAI/bge-reranker-base` | Cross-encoder reranking of 12 candidates (20 until 2026-12-30) | MIT | ~1.1 GB (278M params) | 11–30 s per document question on a 2-core cloud box (2026-12-10); laptop TODO |
| 3 | `protectai/deberta-v3-base-prompt-injection-v2` | Prompt-injection score (second line after rules) | Apache-2.0 | ~740 MB | TODO |
| 4 | `j-hartmann/emotion-english-distilroberta-base` | Frustration signal for handoff (Phase 5) and sentiment tracking (Phase 16) | see model card | ~330 MB | TODO |
| 5 | spaCy `en_core_web_lg` in Microsoft Presidio | PII/PHI detection for masking | MIT | ~400 MB | TODO |
| 6 | RapidOCR (`rapidocr-onnxruntime`, PP-OCR ONNX) | Text from uploaded statement images and scanned pages (Phase 9) | Apache-2.0 | bundled in the package | 1.3–2.1 s per image on a 2-core box (2026-12-11) |
| 7 | faster-whisper `base.en` int8 **(pending PR #14)** | Voice input, on our server | MIT | ~145 MB | TODO: `manage.py voice-check --make-audio` |
| 8 | ONNX int8 reranker **(pending PR #15, opt-in)** | Same job as #2, about 2x faster (2.3 s vs 4.9 s per 20 candidates on a 4-core box) | MIT (same weights) | built locally | Kept only if `eval-retrieval` stays ≥ 20/21 hits |

Sizes are the published model sizes, rounded; confirm with `manage.py download-models` on the
laptop. Models 1–4 are packaged in the backend Docker image and load with the network off
(verified 2026-12-11).

---

## 3. Planned but not built

| Item | Status |
|---|---|
| Intent classifier (logistic regression on bge-small embeddings) | Not trained. The LLM planner picks tools today. Accuracy / macro-F1: TODO |
| RAGAS faithfulness (Gemini/Groq judge) | Built into `manage.py eval`; final score TODO |
| MedGemma 4B PA-extraction comparison | Optional; needs a Colab GPU (blocker B6) |
| GLiNER PII, bge-reranker-v2-m3, Llama Prompt Guard 2, Llama Guard | Listed upgrades; to be kept only if they beat the baseline. Not started |

## 4. Rules, not AI (named plainly)

| Rule | File |
|---|---|
| Cost calculator (deductible, coinsurance, OOP max) | `app/services/cost_sharing.py` |
| Suggestion chips (Phase 13) | `app/services/suggestions.py` |
| Appeal letter review: third person, invented actions, uncited plan claims | `app/services/appeals.py` |
| Upload instruction filter | `app/services/statements.py` |
| PA readiness check | `app/services/pa.py` |
| Rolling frustration score (maths on the emotion model's output) | `app/services/sentiment.py` |
