#!/usr/bin/env python
"""MemberAssist task runner.

Cross-platform replacement for a Makefile (the team uses Windows and macOS).
Run every command from the repository root:

    uv run python manage.py --help

Commands are added by the phase that makes them real; nothing here prints a
success message for work it did not actually do.
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, ClassVar

import typer
from rich.console import Console
from rich.table import Table

REPO_ROOT = Path(__file__).resolve().parent
BACKEND = REPO_ROOT / "backend"
FRONTEND = REPO_ROOT / "frontend"

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="MemberAssist development and operations commands.",
)
console = Console()


def _run(cmd: list[str], cwd: Path | None = None, env_extra: dict[str, str] | None = None) -> int:
    """Run a subprocess, echoing the command first. Returns its exit code."""
    env = {**os.environ, **(env_extra or {})}
    console.print(f"[dim]$ {' '.join(cmd)}[/dim]")
    # On Windows, npm/npx are .cmd shims that subprocess cannot resolve from a
    # bare name, so look the executable up before spawning it.
    executable = shutil.which(cmd[0])
    if executable is None:
        console.print(f"[red]Not found:[/red] {cmd[0]} — is it installed and on PATH?")
        return 127
    try:
        return subprocess.run(
            [executable, *cmd[1:]], cwd=cwd or REPO_ROOT, env=env, check=False
        ).returncode
    except OSError as error:
        console.print(f"[red]Could not run {cmd[0]}:[/red] {error}")
        return 127


def _exit(code: int) -> None:
    """Propagate a subprocess exit code as our own."""
    if code != 0:
        raise typer.Exit(code)


def _tool_version(name: str, args: list[str]) -> str:
    """Return a tool's version string, or 'not installed'."""
    exe = shutil.which(name)
    if not exe:
        return "[red]not installed[/red]"
    try:
        out = subprocess.run([exe, *args], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "[yellow]present, version unreadable[/yellow]"
    text = (out.stdout or out.stderr).strip().splitlines()
    return text[0] if text else "[yellow]present, version unreadable[/yellow]"


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
@app.command()
def env_report() -> None:
    """Print the machine and toolchain report (Phase 0 done-check)."""
    import ctypes

    table = Table(title="MemberAssist environment", show_lines=False)
    table.add_column("Item", style="cyan", no_wrap=True)
    table.add_column("Value")

    table.add_row("OS", f"{platform.system()} {platform.release()} ({platform.machine()})")
    table.add_row("Python (running)", sys.version.split()[0])
    table.add_row("CPU", platform.processor() or "unknown")
    table.add_row("CPU cores", str(os.cpu_count()))

    if platform.system() == "Windows":

        class MemoryStatusEx(ctypes.Structure):
            _fields_: ClassVar[list[tuple[str, Any]]] = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MemoryStatusEx()
        stat.dwLength = ctypes.sizeof(MemoryStatusEx)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))  # type: ignore[attr-defined]
        table.add_row("RAM total", f"{stat.ullTotalPhys / 1024**3:.1f} GB")
        table.add_row("RAM available", f"{stat.ullAvailPhys / 1024**3:.1f} GB")
    else:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        table.add_row("RAM total", f"{pages * page_size / 1024**3:.1f} GB")

    usage = shutil.disk_usage(REPO_ROOT)
    table.add_row("Disk free (repo drive)", f"{usage.free / 1024**3:.1f} GB")

    table.add_section()
    for name, args in [
        ("git", ["--version"]),
        ("uv", ["--version"]),
        ("node", ["--version"]),
        ("npm", ["--version"]),
        ("docker", ["--version"]),
        ("ollama", ["--version"]),
        ("java", ["-version"]),
    ]:
        table.add_row(name, _tool_version(name, args))

    console.print(table)
    console.print(
        "[dim]Need: >= 8 GB RAM (16 GB for Ollama) and >= 15 GB free disk. "
        "Node >= 20. Docker for PostgreSQL.[/dim]"
    )


# ---------------------------------------------------------------------------
# quality
# ---------------------------------------------------------------------------
@app.command()
def lint(
    fix: bool = typer.Option(False, "--fix", help="Apply ruff autofixes and format."),
) -> None:
    """Run ruff on the backend (and ESLint on the frontend when it exists)."""
    if fix:
        _exit(_run(["uv", "run", "ruff", "check", "--fix", "."], cwd=BACKEND))
        _exit(_run(["uv", "run", "ruff", "format", "."], cwd=BACKEND))
    else:
        _exit(_run(["uv", "run", "ruff", "check", "."], cwd=BACKEND))
        _exit(_run(["uv", "run", "ruff", "format", "--check", "."], cwd=BACKEND))
    if (FRONTEND / "package.json").exists():
        _exit(_run(["npm", "run", "lint"], cwd=FRONTEND))


@app.command()
def typecheck() -> None:
    """Run mypy over the gateway and tools packages."""
    _exit(_run(["uv", "run", "mypy"], cwd=BACKEND))


@app.command()
def test(
    live: bool = typer.Option(False, "--live", help="Include tests that call real APIs/models."),
) -> None:
    """Run the fast test suite (the live and slow markers are excluded by default)."""
    cmd = ["uv", "run", "pytest"]
    if not live:
        cmd += ["-m", "not live and not slow"]
    _exit(_run(cmd, cwd=BACKEND))


# ---------------------------------------------------------------------------
# running the app
# ---------------------------------------------------------------------------
@app.command()
def api(
    host: str = "127.0.0.1",
    port: int = 8000,
    reload: bool = typer.Option(True, help="Auto-reload on code changes."),
) -> None:
    """Start the FastAPI backend with uvicorn."""
    cmd = ["uv", "run", "uvicorn", "app.main:app", "--host", host, "--port", str(port)]
    if reload:
        cmd.append("--reload")
    _exit(_run(cmd, cwd=BACKEND))


@app.command()
def web() -> None:
    """Start the Vite frontend dev server."""
    if not (FRONTEND / "package.json").exists():
        console.print("[red]frontend/package.json is missing.[/red]")
        raise typer.Exit(1)
    _exit(_run(["npm", "run", "dev"], cwd=FRONTEND))


@app.command()
def check_models(
    write: bool = typer.Option(False, "--write", help="Write the chosen model ids into .env."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """List each provider's models, choose ids, and make one real call each."""
    extra = (["--write"] if write else []) + (["-v"] if verbose else [])
    _script("check_models", extra)


@app.command()
def demo_check(
    base_url: str = typer.Option("https://localhost", "--base-url"),
    ca_file: str = typer.Option("", "--ca-file"),
) -> None:
    """Verify the live MemberAssist demo through the API."""
    extra = ["--base-url", base_url]
    if ca_file:
        extra += ["--ca-file", ca_file]
    _script("demo_check", extra)


@app.command()
def download_models() -> None:
    """Download and verify all required local AI models."""
    _script("download_models")


@app.command()
def db_up() -> None:
    """Start the PostgreSQL container used for development."""
    _exit(_run(["docker", "compose", "up", "-d", "db"]))


@app.command()
def db_wait(timeout: int = 60) -> None:
    """Block until the development database accepts TCP connections."""
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as sock:
            sock.settimeout(2.0)
            if sock.connect_ex(("127.0.0.1", 5432)) == 0:
                console.print("[green]PostgreSQL is accepting connections.[/green]")
                return
        time.sleep(1.0)
    console.print(f"[red]PostgreSQL did not become ready within {timeout}s.[/red]")
    raise typer.Exit(1)


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
@app.command()
def migrate(revision: str = "head") -> None:
    """Apply Alembic migrations (default: upgrade to head)."""
    _exit(_run(["uv", "run", "alembic", "upgrade", revision], cwd=BACKEND))


@app.command()
def db_revision(message: str) -> None:
    """Autogenerate a new Alembic migration from the models."""
    _exit(_run(["uv", "run", "alembic", "revision", "--autogenerate", "-m", message], cwd=BACKEND))


@app.command()
def db_stats() -> None:
    """Print the row count of every table."""
    _exit(_run(["uv", "run", "python", "-m", "scripts.db_stats"], cwd=BACKEND))


# ---------------------------------------------------------------------------
# data pipeline (run in this order)
# ---------------------------------------------------------------------------
def _script(module: str, extra: list[str] | None = None) -> None:
    """Run one pipeline script as a module so package imports resolve."""
    _exit(_run(["uv", "run", "python", "-m", f"scripts.{module}", *(extra or [])], cwd=BACKEND))


@app.command()
def fetch_plans(
    year: int = typer.Option(None, help="Plan year (default: PLAN_YEAR from .env)."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Load real Marketplace plans and cost sharing from the CMS PUFs."""
    extra = (["--year", str(year)] if year else []) + (["-v"] if verbose else [])
    _script("fetch_plans", extra)


@app.command()
def fetch_prices(verbose: bool = typer.Option(False, "-v", "--verbose")) -> None:
    """Load Medicare benchmark prices from the CMS Physician Fee Schedule."""
    _script("fetch_prices", ["-v"] if verbose else [])


@app.command()
def fetch_providers(verbose: bool = typer.Option(False, "-v", "--verbose")) -> None:
    """Load real providers for the chosen city from the NPI Registry."""
    _script("fetch_providers", ["-v"] if verbose else [])


@app.command()
def verify_mappings(verbose: bool = typer.Option(False, "-v", "--verbose")) -> None:
    """Verify every ICD-10 code in the mappings against NLM Clinical Tables."""
    _script("verify_mappings", ["-v"] if verbose else [])


@app.command()
def make_data(verbose: bool = typer.Option(False, "-v", "--verbose")) -> None:
    """Build the synthetic members, claims, accumulators and demo scenario."""
    _script("make_synthetic_data", ["-v"] if verbose else [])


@app.command()
def fetch_kb(verbose: bool = typer.Option(False, "-v", "--verbose")) -> None:
    """Fetch the knowledge-base documents and regenerate data/kb/manifest.yaml."""
    _script("fetch_kb", ["-v"] if verbose else [])


@app.command()
def build_index(
    force: bool = typer.Option(False, "--force", help="Rebuild even if the index is current."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Parse, chunk, embed and index the knowledge base (Chroma + BM25)."""
    extra = (["--force"] if force else []) + (["-v"] if verbose else [])
    _script("build_index", extra)


@app.command()
def ask_index(
    question: str,
    plan: str = typer.Option(None, help="Plan id to filter retrieval to."),
    member: str = typer.Option(None, help="Member id; its plan is looked up."),
    top: int = typer.Option(5, help="Chunks to keep after reranking."),
    full: bool = typer.Option(False, "--full", help="Print each chunk in full."),
) -> None:
    """Query the index and print vector, BM25, fused and rerank scores."""
    extra = [question, "--top", str(top)]
    if plan:
        extra += ["--plan", plan]
    if member:
        extra += ["--member", member]
    if full:
        extra.append("--full")
    _script("ask_index", extra)


@app.command()
def latency(
    rounds: int = typer.Option(1, help="How many times to ask the demo questions."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Measure real end-to-end latency per stage through the chat API."""
    extra = ["--rounds", str(rounds)]
    if verbose:
        extra.append("-v")
    _script("measure_latency", extra)


@app.command()
def proof_bench(
    models: list[str] = typer.Option(None, "--model", help="NLI model id; repeat for several."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Measure proof mode's NLI models on the knowledge base and pick a threshold."""
    extra = (["--models", *models] if models else []) + (["-v"] if verbose else [])
    _script("proof_bench", extra)


@app.command()
def rerank_bench(
    speed_questions: int = typer.Option(4, help="Questions timed per thread count."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Find the fastest reranker engine and thread count that keeps the hit rate."""
    extra = ["--speed-questions", str(speed_questions)] + (["-v"] if verbose else [])
    _script("bench_reranker", extra)


@app.command()
def eval_retrieval(
    calibrate: bool = typer.Option(
        False, "--calibrate", help="Also sweep the confidence threshold."
    ),
    limit: int = typer.Option(0, help="Only the first N test items."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Measure retrieval hit rate against eval/testset.yaml (Phase 2 done-check)."""
    extra: list[str] = []
    if calibrate:
        extra.append("--calibrate")
    if limit:
        extra += ["--limit", str(limit)]
    if verbose:
        extra.append("-v")
    _script("eval_retrieval", extra)


@app.command("eval")
def run_eval(
    only: str = typer.Option("testset,attacks,benign,pii", help="Comma-separated suites to run."),
    limit: int = typer.Option(0, help="Only the first N items of each suite."),
    ids: str = typer.Option("", help="Comma-separated test-set question IDs."),
    no_ragas: bool = typer.Option(False, "--no-ragas", help="Skip RAGAS faithfulness."),
    no_judge: bool = typer.Option(False, "--no-judge", help="Skip the correctness judge."),
    ragas_judge: str = typer.Option(
        "auto", help="Faithfulness judge: auto (gemini, then groq), gemini or groq."
    ),
    label: str = typer.Option("", help="Suffix for the result file names."),
    pace: float = typer.Option(20.0, help="Seconds between items (free-tier rate limits)."),
    retries: int = typer.Option(3, help="Retries for an item that hit a per-minute limit."),
    reseed: bool = typer.Option(
        False, "--reseed", help="Reset synthetic demo data before evaluation."
    ),
    resume: bool = typer.Option(
        False, "--resume", help="Continue a stopped run with the same --label."
    ),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Live evaluation against the real models (Phase 7 done-check)."""
    extra = ["--only", only, "--pace", str(pace), "--retries", str(retries)]
    if reseed:
        extra.append("--reseed")
    if resume:
        extra.append("--resume")
    if limit:
        extra += ["--limit", str(limit)]
    if ids:
        extra += ["--ids", ids]
    if no_ragas:
        extra.append("--no-ragas")
    if no_judge:
        extra.append("--no-judge")
    if ragas_judge != "auto":
        extra += ["--ragas-judge", ragas_judge]
    if label:
        extra += ["--label", label]
    if verbose:
        extra.append("-v")
    _script("run_eval", extra)


@app.command()
def verify_plans(
    apply: bool = typer.Option(False, "--apply", help="Correct the fields that differ."),
    verbose: bool = typer.Option(False, "-v", "--verbose"),
) -> None:
    """Cross-check the stored plans against the live CMS Marketplace API."""
    extra = (["--apply"] if apply else []) + (["-v"] if verbose else [])
    _script("verify_plans_api", extra)


@app.command()
def make_statements(
    member: str = typer.Option("M10234", help="Member whose synthetic claims to use."),
) -> None:
    """Make 5 synthetic claim statements (3 PDF, 2 images) for explain-my-claim."""
    _script("make_statements", ["--member", member])


@app.command()
def voice_check(
    make_audio: bool = typer.Option(False, "--make-audio", help="Speak missing clips with OS TTS."),
    no_answer: bool = typer.Option(False, "--no-answer", help="Only transcribe."),
) -> None:
    """Phase 14: transcribe the 5 spoken test questions locally and answer them."""
    extra = (["--make-audio"] if make_audio else []) + (["--no-answer"] if no_answer else [])
    _script("voice_check", extra)


@app.command()
def demo_facts() -> None:
    """Print the demo scenario's real numbers (plan, accumulators, claims)."""
    _script("demo_facts")


@app.command()
def seed() -> None:
    """Run the whole data pipeline in order, from empty database to demo-ready."""
    migrate()
    fetch_plans(year=None, verbose=False)
    fetch_prices(verbose=False)
    fetch_providers(verbose=False)
    verify_mappings(verbose=False)
    make_data(verbose=False)
    db_stats()


if __name__ == "__main__":
    app()
