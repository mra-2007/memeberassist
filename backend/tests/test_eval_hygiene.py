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

    result = resolve_expected_facts(
        items, "2026-12-13", date(2026, 12, day)
    )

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
