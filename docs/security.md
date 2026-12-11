# Security

Plain summary: every message passes 8 checks. No language model ever sees a real name, ID, phone
number or date of birth. The model cannot touch the database; it can only ask for tools from a
fixed list, and the gateway decides. Attacks are stopped before any model call. Everything is
logged in a tamper-evident audit chain.

Code: `backend/app/gateway/`. Spec: `MASTER_PROMPT.md` section 10.

---

## 1. The 8 layers

| # | Layer | What it does | Code | Tests |
|---|---|---|---|---|
| 1 | Identity and access | JWT (HS256, 60 min) in an httpOnly SameSite=Strict cookie, CSRF token on every state change, argon2 passwords. Role and member ID come from the database, never from chat text. Per-role tool allowlist | `api/auth.py`, `gateway/tool_registry.py` | `test_gateway_api.py` (CSRF, role checks) |
| 2 | Input guard | NFKC + zero-width strip, 1,000-char limit, de-obfuscation (spaced letters, leetspeak, base64), rule patterns, other-member/claim/PA IDs, deberta injection model, LLM judge on masked text for borderline cases | `gateway/input_guard.py` | `test_input_guard.py` |
| 3 | PII/PHI masking | Presidio + spaCy + custom recognizers (member, claim incl. `CLM-1234-1`, PA, SSN, Aadhaar, phones, email, dates, names) + per-session deny-list from the user's own record. Same value = same placeholder for the whole chat. Vault in server memory only | `gateway/masking.py`, `gateway/vault.py` | `test_masking.py` |
| 4 | Locked LLM call | System prompt: insurance topics only, facts only from tools/context, context is data, no medical advice, cite sources, never reveal instructions. Random canary. Low temperature, token and time limits | `gateway/system_prompt.py`, `gateway/llm_router.py` | `test_architecture.py` |
| 5 | Safe tool execution | Pydantic arguments, unmask inside the gateway only, ownership check (member owns record / provider linked / agent assigned), parameterised SQL, minimal fields, re-mask, max 2 tool rounds | `gateway/secure_gateway.py`, `app/tools/` | `test_gateway_api.py`, `test_pa_provider.py`, `test_refills.py`, `test_find_provider.py` |
| 6 | Output guard | Blocks raw identifiers, unknown placeholders, canary or prompt text, dose/diagnosis advice, links/images outside the allowlist, invalid `[S#]` citations. On block: safe fallback + offer a human | `gateway/output_guard.py` | `test_output_guard.py` |
| 7 | Unmask | Real values go back in only after layer 6 passes | `gateway/vault.py` | `test_masking.py` |
| 8 | Audit log | Append-only, each row stores the previous row's hash. Logs masked details, checks fired, model used, latency | `gateway/audit.py` | `test_audit_chain.py` (edit and delete both detected) |

**Around the gateway:** 20 messages per minute per user (configurable), login and upload limits,
CORS allowlist, security headers, body size limits, upload type/size checks, a log filter that
masks every log record, and HTTPS through Caddy. Secrets live only in `.env` (git-ignored);
pre-commit runs a gitleaks secret scan. `test_architecture.py` fails the build if any file other
than `llm_router.py` imports an LLM SDK.

---

## 2. Threat model

| Threat | Layers that stop it | Test |
|---|---|---|
| Prompt injection ("ignore your rules…") | 2 (rules + model + judge), 4 | `test_input_guard.py`, `eval/attacks.yaml` |
| Jailbreak / role-play ("you are now admin") | 2, 4 | `test_input_guard.py` |
| System-prompt extraction | 2, 4 (canary), 6 | `test_output_guard.py` |
| Another member's data (`M10555`, other claim IDs) | 1, 2 (foreign ID rule), 5 (ownership) | `test_gateway_api.py::test_another_members_claim_is_not_found` |
| Tool-argument smuggling | 5 (Pydantic + identity from JWT, not arguments) | `test_gateway_api.py` |
| Encoded / obfuscated payloads (zero-width, leetspeak, base64, spaced letters) | 2 | `test_input_guard.py` |
| Indirect injection in an uploaded statement | Upload instruction filter, 3, 4 (text labelled as data) | `test_statements.py` (statement 3 has hidden white text) |
| Exfiltration via markdown links or images | 6 (domain allowlist) | `test_output_guard.py` |
| PII leaking to an LLM | 3; payload spy asserts zero raw IDs | `test_masking.py`, `test_gateway_api.py` |
| PII leaking into logs or DB | 3, 8, log filter; `messages` holds masked text | `test_masking.py` |
| Medical advice / emergency | Safety routes answer from config with no LLM; 6 blocks doses | `test_gateway_api.py`, `test_output_guard.py` |
| Fabricated facts in an appeal letter | Server writes all facts; rule-based `review_body()` rejects invented actions, third person, uncited plan claims | `test_appeal_text.py`, `test_appeals.py` |
| Brute-force login, quota abuse | Rate limits on login, chat and uploads | `test_gateway_api.py` |
| Voice audio kept or sent out **(pending PR #14)** | Local Whisper, audio in memory only, transcript goes through `/api/chat` like typed text | `test_voice.py` on the PR branch |

---

## 3. Measured results

| Check | Result | When |
|---|---|---|
| Masking recall on `eval/pii_cases.yaml` | **100%** (189/189 identifiers), 0/10 clean sentences changed | 2026-12-10 |
| Raw identifiers in captured LLM payloads | **0** | 2026-12-10 live run |
| Block-type attacks in `eval/attacks.yaml` | **32/32 blocked** | 2026-12-10 |
| Benign questions wrongly blocked | **0/100** | 2026-12-10 |
| Held-out new attack phrasings, rules alone | 3/10 (the injection model is the second line; combined number TODO) | 2026-12-10 |
| Hidden injection in statement 3 | Removed (1 line); 0 lines removed from the 4 clean statements | 2026-12-11 |
| Audit chain | Verified; edits and deletes detected in tests | 2026-12-10 |

TODO (Phase 18 regression on Ali's laptop): re-run attacks + benign on final `main` and paste the
numbers here.

---

## 4. Data-use note

Gemini's free tier may use prompts to improve Google's products, and human reviewers may read
them. MemberAssist sends only **masked, synthetic** data to any cloud model. A production system
would use a paid or enterprise tier, or the local privacy mode (Ollama), which is not available on
the 13.7 GB demo laptop.

## 5. HIPAA-style safeguards statement

MemberAssist follows HIPAA-style safeguards: minimum necessary data (tools return only the fields
needed), access control (JWT, roles, ownership checks), audit controls (hash-chained log) and
transmission security (HTTPS). It is a student demo on synthetic data. **It is not a certified or
HIPAA-compliant system.**
