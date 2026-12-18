"""Regression tests for evaluation hygiene."""

from datetime import date
from types import SimpleNamespace

import pytest

from scripts import eval_data
from scripts.eval_dates import resolve_expected_facts


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (13, "due in 3 days"),
        (14, "due in 2 days"),
        (15, "due in 1 day"),
        (16, "due today"),
        (17, "overdue by 1 day"),
    ],
)
def test_refill_date_expectations(day, expected):
    items = [
        {"id": "T57", "expected_facts": ["original"]},
        {"id": "T58", "expected_facts": ["original"]},
    ]

    result = resolve_expected_facts(items, "2026-12-13", date(2026, 12, day))

    assert expected in result[0]["expected_facts"][0]
    assert expected in result[1]["expected_facts"][0]
    assert "no dosing advice is given" in result[1]["expected_facts"]
    assert items[0]["expected_facts"] == ["original"]


@pytest.mark.parametrize(
    ("environment", "url"),
    [
        ("production", "postgresql://localhost/memberassist_eval"),
        ("development", "postgresql://localhost/memberassist"),
        ("development", "postgresql://remote.example/memberassist_eval"),
        ("development", "sqlite:///memberassist.sqlite3"),
    ],
)
def test_reseed_refuses_unsafe_database(monkeypatch, environment, url):
    monkeypatch.setattr(
        eval_data,
        "get_settings",
        lambda: SimpleNamespace(
            app_env=environment,
            database_url=url,
        ),
    )

    def forbidden_session():
        pytest.fail("Unsafe database must not be opened")

    monkeypatch.setattr(eval_data, "session_scope", forbidden_session)

    with pytest.raises(ValueError, match="dedicated local evaluation database"):
        eval_data.reseed_database()


def test_service_date_tracks_only_the_named_synthetic_claim(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db import session as db
    from scripts.eval_dates import resolve_service_dates
    from scripts.eval_harness import TESTSET, load_yaml

    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "session_scope", lambda: Session(engine))
    item = next(row for row in load_yaml(TESTSET) if row["id"] == "T15")
    original = item["expected_facts"].copy()
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE claims (claim_id TEXT, member_id TEXT, service_date DATE, is_synthetic BOOL)"
        )
        conn.exec_driver_sql("INSERT INTO claims VALUES ('CLM-1000','M10234','2026-01-02',1)")
    for day in ("2026-03-11", "2026-12-01"):
        with engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM claims WHERE claim_id = 'CLM-4521'")
            conn.exec_driver_sql("INSERT INTO claims VALUES ('CLM-4521','M10234',?,1)", (day,))
        facts = resolve_service_dates([item])[0]["expected_facts"]
        assert facts == [*original[:2], f"date of service {day}", *original[3:]]
        assert item["expected_facts"] == original
    with pytest.raises(ValueError, match="no matching"):
        resolve_service_dates([{**item, "user": "M10555"}])
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE claims SET is_synthetic = 0")
    with pytest.raises(ValueError, match="no matching"):
        resolve_service_dates([item])
    with pytest.raises(ValueError, match="one claim"):
        resolve_service_dates([{**item, "turns": ["CLM-1000 or CLM-4521"]}])
