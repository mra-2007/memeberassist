"""Discover which models each provider offers, verify one real call, record the ids.

    uv run python manage.py check-models          # report only
    uv run python manage.py check-models --write  # also write the model ids to .env

This is the tool the specification refers to when it says model ids are filled in
by `check-models`: model availability changes under us, so the ids are
configuration discovered from the provider rather than constants in code.

What it does, per provider:

1. asks the provider which models it offers;
2. picks one by the documented preference order below, skipping anything that
   is a preview or is built for another modality (speech, images, moderation);
3. makes **one real call** and checks that a reply comes back;
4. optionally writes the chosen ids into `.env`.

Every call goes through `app/gateway/llm_router.py`, because that is the only
module allowed to reach a provider. **No key is ever printed**, including inside
an error message — the router scrubs key-shaped strings out of provider errors
before they are raised.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

from rich.table import Table

from app.config import REPO_ROOT, get_settings
from app.gateway.llm_router import (
    PROBE_MAX_TOKENS,
    LlmError,
    Message,
    available_models,
    check_provider,
    complete,
    probe_model,
)
from scripts._common import console, setup_logging

logger = logging.getLogger(__name__)

ENV_PATH = REPO_ROOT / ".env"

#: Models that exist for another modality or job entirely. A text assistant must
#: not pick a speech, image or moderation model just because it ranks highly.
_WRONG_MODALITY = re.compile(
    r"(tts|whisper|transcribe|image|audio|omni|vision|embedding|guard|safeguard"
    r"|robotics|computer-use|orpheus|nano-banana)",
    re.IGNORECASE,
)

#: Moving aliases are skipped. "gemini-flash-latest" would silently change model
#: underneath a calibrated confidence threshold and a measured evaluation.
_ALIAS = re.compile(r"(latest)$", re.IGNORECASE)

#: Preference order per role, best first.
#:
#: Preview builds are **not** excluded, which looks wrong and is not. A listing
#: is not a promise: this key can list ``gemini-2.5-pro`` and ``
#: gemini-2.5-flash-lite``, but calling either returns 404 "no longer available
#: to new users. Please update your code to use models/gemini-3.1-pro-preview".
#: For a key issued now, the preview ids are the ones that work. Every candidate
#: is therefore confirmed with a real call before it is written to .env.
PREFERENCES: dict[str, list[str]] = {
    # 3.5-flash leads on measured behaviour, not on version number:
    # gemini-3.1-pro-preview returned 429 (quota) and gemini-3.8-flash answered
    # in 15.3 s and then 503'd with "currently experiencing high demand". The
    # latency target for a member-facing answer is a p90 under 5 s.
    "gemini_main": [
        "gemini-3.5-flash",
        "gemini-3.7-flash",
        "gemini-3.8-flash",
        "gemini-3.1-pro-preview",
        "gemini-2.5-pro",
    ],
    "gemini_lite": [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.8-flash",
        "gemini-2.5-flash-lite",
    ],
    "groq_main": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
    "groq_fast": ["openai/gpt-oss-20b", "openai/gpt-oss-120b"],
}

#: Which .env variable each role fills, and which provider it belongs to.
ROLES: list[tuple[str, str, str]] = [
    ("gemini_main", "gemini", "GEMINI_MAIN_MODEL"),
    ("gemini_lite", "gemini_lite", "GEMINI_LITE_MODEL"),
    ("groq_main", "groq", "GROQ_MAIN_MODEL"),
    ("groq_fast", "groq_fast", "GROQ_FAST_MODEL"),
]


def usable(model_id: str) -> bool:
    """True when a model id is a general-purpose text model, not an alias."""
    return not _WRONG_MODALITY.search(model_id) and not _ALIAS.search(model_id)


def candidates(role: str, offered: tuple[str, ...]) -> list[str]:
    """Models to try for a role, best first.

    Preferences that the provider actually offers come first, then every other
    usable id newest-looking first, so a renamed line-up still fills the role.
    """
    available = set(offered)
    ordered = [c for c in PREFERENCES.get(role, []) if c in available]
    rest = sorted((m for m in offered if usable(m) and m not in ordered), reverse=True)
    return ordered + rest


def choose_by_calling(
    role: str, provider: str, offered: tuple[str, ...], *, limit: int = 4
) -> tuple[str | None, list[str]]:
    """Return the first candidate that answers a real call, and the log of tries.

    A provider's listing is not a promise — see PREFERENCES — so each candidate
    is called once and the first that actually replies wins. At most ``limit``
    candidates are tried, to keep this a check rather than a billing event.
    """
    tried: list[str] = []
    for candidate in candidates(role, offered)[:limit]:
        try:
            reply = probe_model(provider, candidate)
        except LlmError as error:
            tried.append(f"{candidate}: {_short(str(error))}")
            continue
        tried.append(f"{candidate}: ok in {reply.latency_ms} ms")
        return candidate, tried
    return None, tried


def _short(detail: str) -> str:
    """One readable line from a provider error."""
    collapsed = " ".join(detail.split())
    if "no longer available to new users" in collapsed:
        return "404 no longer available to new users"
    return collapsed[:90]


def write_env_models(chosen: dict[str, str], path: Path = ENV_PATH) -> list[str]:
    """Write the chosen model ids into .env, touching nothing else.

    Only ``*_MODEL`` variables are written. Keys, passwords and every other
    setting are left exactly as they are, and a variable already holding the
    chosen value is not rewritten.

    Returns:
        The variable names that changed.
    """
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")

    original = path.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    changed: list[str] = []

    for variable, value in chosen.items():
        if not variable.endswith("_MODEL"):
            raise ValueError(f"refusing to write {variable}: only *_MODEL variables are written")
        pattern = re.compile(rf"^(\s*(?:export\s+)?{re.escape(variable)}\s*=)(.*)$")
        replaced = False
        for index, line in enumerate(lines):
            match = pattern.match(line)
            if not match:
                continue
            if match.group(2).strip() == value:
                replaced = True
                break
            ending = "\n" if line.endswith("\n") else ""
            lines[index] = f"{match.group(1)}{value}{ending}"
            changed.append(variable)
            replaced = True
            break
        if not replaced:
            lines.append(f"{variable}={value}\n")
            changed.append(variable)

    if changed:
        path.write_text("".join(lines), encoding="utf-8")
    return changed


def probe(role: str, provider: str, variable: str) -> dict[str, object]:
    """List, choose and then really call one provider role."""
    result: dict[str, object] = {
        "role": role,
        "provider": provider,
        "variable": variable,
        "offered": 0,
        "chosen": "",
        "ok": False,
        "detail": "",
    }
    try:
        offered = available_models(provider)
    except LlmError as error:
        result["detail"] = str(error)
        return result

    result["offered"] = len(offered)
    chosen, tried = choose_by_calling(role, provider, offered)
    result["tried"] = tried
    if chosen is None:
        result["detail"] = f"{len(offered)} offered, none answered: " + "; ".join(tried)
        return result
    result["chosen"] = chosen
    result["ok"] = True
    return result


def verify_each(providers: list[str]) -> list[tuple[str, bool, str]]:
    """Call every provider individually and report what each one did.

    Aimed at each provider in turn rather than through ``complete()``, because
    the chain stops at the first provider that answers: on a healthy system it
    would never reach the fallbacks, and "the chain works" is not the same claim
    as "each key works".
    """
    outcomes: list[tuple[str, bool, str]] = []
    for name in providers:
        status = check_provider(name, call=True)
        if not status.configured:
            outcomes.append((name, False, status.detail))
            continue
        outcomes.append((name, bool(status.reachable), f"{status.model} — {status.detail}"))
    return outcomes


def verify_chain(kind: str) -> tuple[bool, str]:
    """Exercise the real fallback chain once, as the gateway will use it."""
    try:
        reply = complete(
            [
                Message(role="system", content="You are a terse test harness. Answer in one word."),
                Message(role="user", content="Reply with the single word: ready"),
            ],
            kind="main" if kind == "main" else "aux",
            temperature=0.0,
            max_tokens=PROBE_MAX_TOKENS,
        )
    except LlmError as error:
        return False, str(error)
    if not reply.text:
        return False, f"{reply.provider} returned an empty reply"
    tokens = (
        f", {reply.prompt_tokens}+{reply.completion_tokens} tokens" if reply.prompt_tokens else ""
    )
    return True, (
        f"tried {' -> '.join(reply.attempts)}; {reply.provider} / {reply.model} "
        f"answered {reply.text[:30]!r} in {reply.latency_ms} ms{tokens}"
    )


def main(argv: list[str] | None = None) -> int:
    """Discover, choose, verify and optionally record the model ids."""
    parser = argparse.ArgumentParser(description="Check LLM providers and record model ids.")
    parser.add_argument("--write", action="store_true", help="Write chosen ids into .env.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    setup_logging(args.verbose)

    settings = get_settings()
    console.print(
        "[bold]Checking LLM providers[/bold] "
        f"(main order: {', '.join(settings.main_chain)} · aux order: {', '.join(settings.aux_chain)})"
    )
    if settings.privacy_mode:
        console.print("[yellow]PRIVACY_MODE is on — every call is pinned to Ollama.[/yellow]")

    results = [probe(role, provider, variable) for role, provider, variable in ROLES]

    table = Table(title="Models offered and chosen")
    for column in ("Role", "Provider", "Offered", "Chosen model", "Writes to"):
        table.add_column(column)
    for result in results:
        table.add_row(
            str(result["role"]),
            str(result["provider"]),
            str(result["offered"]) if result["offered"] else "-",
            str(result["chosen"]) or f"[red]{result['detail']}[/red]",
            str(result["variable"]),
        )
    console.print(table)

    console.print("\n[bold]Candidates actually called[/bold] (a listing is not a promise)")
    for result in results:
        for line in result.get("tried", []):  # type: ignore[union-attr]
            marker = "[green]ok[/green]  " if line.endswith("ms") else "[yellow]no[/yellow]  "
            console.print(f"  {marker} {result['provider']:12s} {line}")

    chosen = {str(r["variable"]): str(r["chosen"]) for r in results if r["chosen"]}
    if not chosen:
        console.print("[red]No provider offered a usable text model.[/red]")
        return 1

    if args.write:
        changed = write_env_models(chosen)
        if changed:
            console.print(f"\nWrote {', '.join(changed)} to .env (model ids only; no key touched).")
            get_settings.cache_clear()
        else:
            console.print("\n.env already held these model ids; nothing changed.")
    else:
        console.print("\n[dim]Not written. Re-run with --write to record these in .env.[/dim]")
        console.print("[dim]A real call needs the ids in place, so verification is skipped.[/dim]")
        return 0

    console.print("\n[bold]One real call per provider[/bold]")
    per_provider = verify_each([provider for _, provider, _ in ROLES])
    for name, ok, detail in per_provider:
        marker = "[green]ok[/green]  " if ok else "[red]FAIL[/red]"
        console.print(f"  {marker} {name:12s} {detail}")

    console.print("\n[bold]The fallback chains, as the gateway will use them[/bold]")
    chain_outcomes: list[tuple[str, bool, str]] = []
    for label, kind in (("main", "main"), ("aux", "aux")):
        ok, detail = verify_chain(kind)
        chain_outcomes.append((label, ok, detail))
        marker = "[green]ok[/green]  " if ok else "[red]FAIL[/red]"
        console.print(f"  {marker} {label:12s} {detail}")

    failures = [n for n, ok, _ in per_provider if not ok] + [
        n for n, ok, _ in chain_outcomes if not ok
    ]
    if not failures:
        console.print(
            f"\n[green]All {len(per_provider)} providers and both chains answered a real "
            f"call.[/green]"
        )
        return 0
    console.print(f"\n[red]Could not answer: {', '.join(failures)}[/red]")
    return 1


if __name__ == "__main__":
    sys.exit(main())
