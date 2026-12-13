# SAFETY.md — rules for coding with free or third-party models

This repository is sometimes worked on with Claude Code routed through
**FreeLLMAPI** (`github.com/tashfeenahmed/freellmapi`), a local router that sends
Claude Code's requests to free-tier models from other providers instead of Claude.
That saves credits, but it changes two things: **where the code and anything the
assistant reads is sent**, and **how reliable the edits are**. These rules keep the
project safe either way. Every assistant session must follow them, whatever model
is behind it.

## 1. What goes where

| Item | Where it is sent with FreeLLMAPI on |
| --- | --- |
| Files the assistant opens, your prompts, command output it reads | The free provider the router picked for that request (it can change mid-session) |
| Your provider keys entered in FreeLLMAPI | Stored encrypted on your machine by FreeLLMAPI; used to call those providers |
| The project's own `.env` (Gemini, Groq, CMS keys, passwords, JWT secret) | **Nowhere** — blocked by `.claude/settings.json` (see section 2) |

Member data here is synthetic, so sending code and synthetic records is acceptable.
Secrets are not.

## 2. Guard rails already in this repository

`.claude/settings.json` (shared through git) is read by Claude Code at start-up:

- **Denied:** reading or editing `.env`, `.env.*` (except `.env.example`), key and
  certificate files, `data/raw/**`, `data/uploads/**`; force-push, `git reset --hard`,
  `git clean`, `docker compose down -v`, `docker volume rm`.
- **Ask first:** `git push`, `merge`, `rebase`, checking out `main`, `manage.py seed`,
  `manage.py eval`, and edits to `backend/app/gateway/**`, `backend/app/rag/**`,
  `eval/*.yaml`, `CLAUDE.md`, `.claude/**` and the pre-commit config.

Limits to know: these rules cover Claude Code's own tools and the shell commands it
can analyse (`cat`, `head`, redirects). They do **not** stop a Python script the
assistant runs from opening `.env` itself — the app does that by design. So never ask
an assistant to print settings or "debug the config" by dumping values.

## 3. Rules for every session on a free model

1. **Work on a new branch.** Never on `main`. One branch and pull request per task.
2. **Small tasks only** on free models: docs, report text, tests from clear specs,
   formatting, small fixes. Security, gateway, masking, guards, retrieval and
   evaluation logic need Claude (or careful human review).
3. **Start each session** with: *"Read CLAUDE.md, SAFETY.md and PROGRESS.md first."*
   The project's memory is in those files, not in the chat.
4. **Before committing:** `uv run python manage.py test 2>&1 | tail -5` must show
   0 failed, and `uv run pre-commit run --all-files` must pass. Never skip hooks.
5. **Review every diff yourself** (`git diff`) before committing. Free models change
   mid-session and can silently delete or rewrite code.
6. **Never** paste keys into the chat, ask the assistant to read `.env`, or commit
   `.env`, model weights, `data/raw`, uploads or the vector index.
7. **Never** edit `eval/testset.yaml` expectations or thresholds to make a score pass,
   and never weaken a guard, masking or the output guard.
8. **Don't share quota with evaluations.** If FreeLLMAPI uses the same Gemini/Groq
   keys as the project, don't use it while a `manage.py eval` run is going — they
   share one free limit.
9. **Merge only through a pull request** after the checks pass (and, where possible,
   a second person's review).

## 4. Running FreeLLMAPI safely

- Keep it **local and single-user**: don't expose port 3001 (or the dashboard) to
  your network or the internet.
- Prefer `npx freellmapi launch` for Claude Code sessions: it sets the routing for that
  session only, instead of changing your saved Claude Code configuration.
- Read its install script before running it, and give it only the provider keys you
  are willing to have used for coding.
- Some providers' terms limit proxy use; check them for the providers you enable.

## 5. Going back to normal Claude

- If you used `launch`: just start `claude` normally in a new terminal.
- If you used `setup-claude`: it backed up your previous Claude Code configuration;
  restore that backup (or remove the `ANTHROPIC_BASE_URL` / auth-token entries it
  added), then restart Claude Code. Check with `/status` which endpoint is in use.

## 6. If something goes wrong

- **A secret was exposed** (key pasted, `.env` read): revoke it at the provider's
  console straight away, create a new one, update `.env`, tell the team.
- **Bad edits:** `git diff` to inspect, `git restore <file>` to discard unstaged
  changes, or delete the branch and start again from `main`. Nothing on `main`
  changes without a pull request.
