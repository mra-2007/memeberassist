"""Trust Center: evaluation results, live guard checks, audit summary, CI status.

No seeded database and no network: saved results are written to a temp folder,
the audit log uses in-memory SQLite, and GitHub is an ``httpx.MockTransport``
built from the saved sample in ``data/samples/github_actions_ci_runs.json``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import DATA_DIR, get_settings
from app.db.models import Base
from app.gateway import audit
from app.services import trust

SAMPLE = json.loads((DATA_DIR / "samples" / "github_actions_ci_runs.json").read_text())


def _write_run(folder: Path, stamp: str, label: str, metrics: dict[str, float | None]) -> None:
    payload = {
        "run": {"timestamp": stamp, "label": label},
        "metrics": {
            k: {"value": v, "detail": f"detail {k}", "met": True} for k, v in metrics.items()
        },
    }
    (folder / f"{stamp}-{label}.json").write_text(json.dumps(payload))


def test_each_metric_comes_from_the_newest_run_that_measured_it(tmp_path: Path) -> None:
    _write_run(tmp_path, "20261212-090000", "final", {"answer_correctness": 0.70,
                                                      "masking_recall": 0.9})  # fmt: skip
    _write_run(tmp_path, "20261215-100000", "guards", {"answer_correctness": None,
                                                       "masking_recall": 1.0})  # fmt: skip
    (tmp_path / "checkpoint-final.json").write_text("{}")
    result = trust.latest_evaluation(tmp_path)
    by_key = {m["key"]: m for m in result["metrics"]}

    assert result["runs_found"] == 2
    assert by_key["answer_correctness"]["value"] == 0.70
    assert by_key["answer_correctness"]["run"]["label"] == "final"
    assert by_key["masking_recall"]["value"] == 1.0
    assert by_key["masking_recall"]["run"]["label"] == "guards"
    assert by_key["faithfulness"]["measured"] is False
    assert by_key["faithfulness"]["value"] is None


def test_no_results_means_nothing_is_claimed(tmp_path: Path) -> None:
    result = trust.latest_evaluation(tmp_path / "missing")
    assert result["runs_found"] == 0
    assert all(not m["measured"] and m["met"] is None for m in result["metrics"])


def test_live_checks_run_the_real_suites() -> None:
    live = trust.live_guard_checks()
    attacks = live["attacks"]
    assert attacks["total"] > 0
    assert attacks["stopped"] + len(attacks["reached_planner"]) == attacks["total"]
    assert sum(attacks["by_layer"].values()) == attacks["stopped"]
    assert live["benign"]["total"] > 0
    assert live["masking"]["planted"] == live["masking"]["masked"] + len(live["masking"]["missed"])


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_audit_summary_counts_security_events(db: Session) -> None:
    for event in ("message", "message", "input_blocked", "handoff"):
        audit.append_event(db, event=event, user_id=1, details={})
    summary = trust.audit_summary(db)
    assert summary["chain_ok"] is True
    assert summary["rows"] == 4
    assert summary["messages"] == 2
    assert summary["events"]["input_blocked"] == 1
    assert summary["events"]["masking_backstop"] == 0


def _github(handler_status: int = 200) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if handler_status != 200:
            return httpx.Response(handler_status, json={"message": "rate limited"})
        if request.url.path.endswith("/runs"):
            assert request.url.params["branch"] == "main"
            return httpx.Response(200, json=SAMPLE["runs"])
        return httpx.Response(200, json=SAMPLE["jobs"])

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ci_status_reads_the_latest_main_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trust, "_ci_cache", trust._CiCache())
    status = trust.ci_status(client=_github())
    run = SAMPLE["runs"]["workflow_runs"][0]
    assert status["available"] is True
    assert status["run"]["conclusion"] == run["conclusion"]
    assert status["run"]["sha"] == run["head_sha"][:7]
    assert len(status["jobs"]) == SAMPLE["jobs"]["total_count"]


def test_ci_status_degrades_quietly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trust, "_ci_cache", trust._CiCache())
    assert trust.ci_status(client=_github(403))["available"] is False
    monkeypatch.setattr(get_settings(), "trust_ci_repo", "")
    assert trust.ci_status()["available"] is False
