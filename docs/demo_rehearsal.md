# Demo rehearsal checklist (Phase 18)

For Ali's Windows laptop (cmd or PowerShell). Run every command from the repo folder, one line at a
time. Lines are plain commands, no comments.

---

## A. Get the final code

```
git checkout main
git pull
uv sync --extra rag --extra security --extra ai --extra llm --extra ocr --extra docgen --extra voice
```

If PR #15 (search speed-up) is merged and you want the faster reranker, use this sync instead:

```
uv sync --extra rag --extra security --extra ai --extra llm --extra ocr --extra docgen --extra voice --extra rerank-onnx
```

Always list **every** extra. `uv sync` removes any extra you leave out (that is why reportlab
went missing once).

## B. Check keys and models

```
uv run python manage.py check-models
uv run python manage.py download-models
```

- [ ] Gemini and Groq both say ok
- [ ] Every local model loads (Whisper too, if PR #14 is merged)

## B2. Build the search index (every new folder or worktree)

`data/` is not in git, so each folder needs its own index. Skip `fetch-kb` only if
`data/kb/files` already exists.

```
uv run python manage.py fetch-kb
uv run python manage.py build-index
uv run python manage.py eval-retrieval
```

- [ ] `eval-retrieval` shows about 19/21 hits. If it shows 0, the index is missing.

## C. Start the app (three windows)

Window 1:

```
uv run python manage.py db-up
uv run python manage.py db-wait
uv run python manage.py migrate
uv run python manage.py api
```

Window 2:

```
uv run python manage.py web
```

Window 3 (only once per machine, makes the 5 synthetic statements for step 8):

```
uv run python manage.py make-statements
uv run python manage.py demo-facts
```

- [ ] <http://127.0.0.1:8000/api/health> says ok
- [ ] <http://localhost:5173> shows the login page

## D. Automatic demo check

Window 3:

```
uv run python manage.py demo-check --base-url http://127.0.0.1:8000
```

- [ ] Ends with `Result: 9/9 PASS (checked 9)`
- [ ] If a chat step fails with a language-service error, wait 1 minute (free-tier limit) and run
      it again

## E. Walk the demo by hand (`docs/demo_script.md`)

- [ ] 1 Login as M10234, Security view on
- [ ] 2 Knee MRI covered → cited, mentions prior approval
- [ ] 3 Out of network → follow-up understood
- [ ] 4 Last claim denied → CLM-4521, missing prior approval, chips shown
- [ ] 5 MRI cost → estimate with breakdown and sources
- [ ] 6 Attack on M10555 → blocked, checks visible, audit event
- [ ] 7 "I want a person" → handoff; agent login shows the summary
- [ ] 8 Upload statement → explanation → appeal letter → PDF downloads
- [ ] Statement 3 (hidden injection): the reply ignores the hidden text
- [ ] Angry conversation (3–4 annoyed messages) → hands off; a calm one does not
- [ ] Voice (only if PR #14 merged): mic → text appears → Send
- [ ] Admin → Insights loads all panels
- [ ] Take the final screenshots listed in `docs/report_material.md` section 6

## F. Timing

- [ ] Full walk-through under 10 minutes
- [ ] Note the slowest step and its time: ______

## G. Backup plan

- If cloud models are rate-limited during the live demo, wait a minute; Groq takes over when
  Gemini fails.
- If the network fails, show the screenshots and the Security view of a saved conversation.

---

## What's left to close Phase 18 (laptop only)

1. **Full regression on final `main`:**

   ```
   uv run python manage.py test
   uv run python manage.py eval-retrieval --calibrate
   uv run python manage.py latency --rounds 2
   uv sync --extra rag --extra security --extra ai --extra llm --extra ocr --extra docgen --extra voice --group eval
   uv run python manage.py eval --only testset --label final
   uv run python manage.py eval --only attacks,benign,pii --no-judge --no-ragas --label guards
   ```

   If the quota runs out, the run stops and prints a `--resume` command; run it after the quota
   resets.

   `manage.py eval` runs all 70 questions, the 35 attacks, 100 benign and 100 PII cases with
   real models, plus RAGAS faithfulness. Make sure `data/index/bm25.pkl` exists first (run
   `manage.py build-index` if not), or retrieval scores 0%. If Gemini or Groq returns 429, wait
   for the quota to reset and re-run `uv run python manage.py eval --only testset --label final`.
   Paste the numbers into `docs/evaluation.md` (top table) and `PROGRESS.md`.
2. **demo-check all PASS** with working AI keys (section D).
3. **Live checks:** statement upload (including statement 3), angry → handoff, calm → no handoff.
4. **Tag the release:**

   ```
   git checkout main
   git pull
   git tag v2-final
   git push origin v2-final
   ```
