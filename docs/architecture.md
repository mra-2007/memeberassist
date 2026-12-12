# MemberAssist architecture

Plain summary: one React app, one FastAPI app, one PostgreSQL database. Every chat message goes
through the **SecureGateway** (8 layers) before and after any language model sees it. Plan rules
come from documents (RAG); personal facts come from tools that query the database for the
signed-in member only.

State as of 2026-12-11 (`main` after PRs #5–#13 and #16). Items marked **(pending PR)** are not
on `main` yet.

---

## 1. System

```mermaid
flowchart TD
    U["Browser: member / agent / provider / admin"] -->|HTTPS| C[Caddy]
    C -->|static site| F["React + TypeScript (Nginx)"]
    C -->|"/api + SSE"| B[FastAPI]

    B --> AUTH["Auth: JWT cookie + CSRF, rate limits, size limits"]
    AUTH --> GW[SecureGateway]

    GW --> LOCAL["Local models: embeddings, reranker,<br/>injection, emotion, Presidio/spaCy, RapidOCR"]
    GW --> ROUTER["llm_router (only place that calls an LLM)"]
    ROUTER --> CLOUD["Gemini -> Groq -> OpenRouter"]
    ROUTER -.optional.-> OLLAMA["Ollama privacy mode (not available on this laptop)"]

    GW --> TOOLS["Tool registry (allowlist per role)"]
    TOOLS --> RAG["RAG: Chroma + BM25 + reranker"]
    TOOLS --> DB[(PostgreSQL)]
    TOOLS --> EXT["Public APIs: NLM Clinical Tables, MedlinePlus"]

    GW --> AUDIT["Hash-chained audit log"]
    AUDIT --> DB
```

All host ports bind to `127.0.0.1` only: Caddy on 80/443, and PostgreSQL on 5432 so laptop
tests can reach it. Nothing is open to other machines.

---

## 2. One message, step by step

```mermaid
sequenceDiagram
    participant UI as React chat
    participant API as FastAPI
    participant G as SecureGateway
    participant M as Local models
    participant T as Tools
    participant L as llm_router

    UI->>API: POST /api/chat (cookie + CSRF)
    API->>G: user + role + member id from DB
    G->>G: [2] input guard (rules + injection model)
    alt attack
        G-->>UI: blocked, audit event, no LLM call
    end
    G->>G: [3] mask PII/PHI into the vault
    G->>M: intent, injection, emotion scores
    alt emergency / crisis / medical advice
        G-->>UI: safety route, no LLM call
    end
    G->>L: plan (masked text, history, tool list)
    L-->>G: tool calls
    G->>T: [5] validate, authorize, run, re-mask
    T-->>G: minimal fields / cited chunks
    G->>L: [4] locked answer call (masked)
    L-->>G: draft reply
    G->>G: [6] output guard + citation check
    G->>G: [7] unmask
    G-->>UI: SSE stage / delta / done (sources, suggestions, cards, trace)
    G->>G: [8] audit + stage timings
```

The `done` event carries: reply, sources, path (`answered`, `blocked`, `safety_route`,
`not_found`, `handoff`), the Security-view trace, suggestion chips (Phase 13), provider cards
(Phase 12) and refill cards (Phase 15).

---

## 3. Features by phase

| Phase | Feature | Where it lives | State on `main` |
|---|---|---|---|
| 1–5 | Coverage with citations, claim status/denial, cost estimate, code explainer, handoff, memory, safety routes | `app/gateway/`, `app/tools/`, `app/rag/`, `app/services/` | Built; live answers verified 2026-12-10 |
| 6 | React app: member chat, Security view, agent console, admin AI-stack page, audit view | `frontend/src/` | Built |
| 8 | Docker Compose: db + backend + frontend behind Caddy HTTPS; models packaged offline | `docker-compose.yml`, `Caddyfile` | Built; `demo-check` 2 passed before keys, 9/9 TODO |
| 9 | Explain-my-claim upload: PDF text / RapidOCR, instruction filter, masking, `explain_statement` | `api/uploads.py`, `services/statements.py`, `ai/ocr.py` | Merged (#5); live check TODO |
| 10 | Appeal letter: server writes facts, model writes 2 cited grounds paragraphs, rule-based review, PDF/DOCX/TXT | `services/appeals.py`, `tools/appeals.py`, `api/appeals.py` | Merged (#11, #16) |
| 11 | Provider mode: PA status, eligibility, PA pre-fill from masked notes, Python readiness check | `api/provider.py`, `services/pa.py`, `tools/pa.py` | Merged |
| 12 | Find a doctor (real NPI providers, simulated network) | `tools/providers.py` | Merged (#9, #12) |
| 13 | Proactive suggestion chips (rules on tool results, not AI) | `services/suggestions.py` | Merged (#6) |
| 14 | Voice input with local faster-whisper | `ai/stt.py`, `api/voice.py` | **(pending PR #14)**; `main` still uses the browser mic |
| 15 | Refill reminders + refill cards | `tools/refills.py` | Merged (#10, #12). Drug coverage (RxNav/openFDA/CMS) not built |
| 16 | Sentiment tracking: rolling frustration, earlier handoff, agent trend chart | `services/sentiment.py` | Merged (#7); live check TODO |
| 17 | Insights dashboard: claims, denials, top codes, PA turnaround, latency, fallbacks | `services/insights.py`, `api/admin.py` | Merged (#13) |
| — | Search speed-up (cache, rerank batch 4, optional ONNX int8 reranker) | `ai/reranker.py`, `rag/` | **(pending PR #15)** |

---

## 4. Upload and voice paths

```mermaid
flowchart LR
    UP["Statement PDF/PNG/JPG (<=5 MB, <=5 pages)"] --> SNIFF[Type check by first bytes]
    SNIFF --> READ["PyMuPDF text / RapidOCR (local)"]
    READ --> FILT["Instruction filter (rules)"]
    FILT --> MASK[Mask into chat vault]
    MASK --> STORE["uploads table: masked text only"]
    STORE --> CHAT["/api/chat -> explain_statement tool"]

    MIC["Mic audio (<=60 s)"] -.pending PR 14.-> STT["faster-whisper base.en int8 (local)"]
    STT -.-> BOX[Text in message box]
    BOX -.member presses Send.-> CHAT
```

Raw uploaded bytes and audio are never written to disk by the app.

---

## 5. Docker services

| Service | Job |
|---|---|
| Caddy | HTTPS (`tls internal` locally) and reverse proxy |
| frontend | Built React app served by Nginx |
| backend | FastAPI, gateway, local models (packaged in the image, offline load verified) |
| db | PostgreSQL 16 |

This is a local synthetic-data demonstration, not a certified production healthcare system.
