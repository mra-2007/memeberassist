"""Phase 17 — insights dashboard.

The first part checks the dashboard arithmetic on small hand-worked rows (no
database). The second part calls ``GET /api/admin/analytics`` as the admin on
the seeded database and checks each chart against a direct SQL query (the
"matches SQL spot checks" done-check). It skips cleanly without a seed.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select

from app.services import insights

D = Decimal

# ---- arithmetic --------------------------------------------------------------


def test_claims_by_month_sums_and_orders_months() -> None:
    rows = [
        (dt.date(2026, 2, 3), D("100"), D("80"), D("20"), "PAID"),
        (dt.date(2026, 1, 9), D("50.50"), D("0"), D("50.50"), "DENIED"),
        (dt.date(2026, 2, 20), D("10"), D("5"), D("5"), "DENIED"),
    ]
    out = insights.claims_by_month(rows)
    assert [m["month"] for m in out] == ["2026-01", "2026-02"]
    jan, feb = out
    assert jan == {"month": "2026-01", "claims": 1, "denied": 1, "allowed": 50.5,
                   "plan_paid": 0.0, "member_paid": 50.5, "denial_rate": 1.0}  # fmt: skip
    assert feb["claims"] == 2 and feb["allowed"] == 110.0 and feb["denial_rate"] == 0.5


def test_denial_rate_by_reason_uses_all_claims_as_denominator() -> None:
    rows = [
        ("DENIED", "CO-197", "No prior auth"),
        ("DENIED", "CO-197", None),
        ("DENIED", "CO-50", "Not medically necessary"),
        ("PAID", None, None),
    ]
    out = insights.denial_rate_by_reason(rows, total_claims=4)
    assert out[0] == {"code": "CO-197", "reason": "No prior auth", "denied": 2, "rate": 0.5}
    assert out[1]["code"] == "CO-50" and out[1]["rate"] == 0.25
    assert insights.denial_rate_by_reason([], 0) == []


def test_top_procedures_ranked_by_allowed_cost() -> None:
    rows = [("70553", D("900"), D("700")), ("99213", D("100"), D("80")),
            ("99213", D("120"), D("90")), ("97110", D("40"), D("30"))]  # fmt: skip
    out = insights.top_procedures(rows, {"70553": "MRI brain"}, limit=2)
    assert [p["code"] for p in out] == ["70553", "99213"]
    assert out[0]["description"] == "MRI brain"
    assert out[1] == {"code": "99213", "description": None, "claims": 2, "allowed": 220.0,
                      "plan_paid": 170.0}  # fmt: skip


def test_top_diagnoses_counts_each_claim_once_on_its_primary_code() -> None:
    rows = [(["E11.9", "I10"], D("300")), (["I10"], D("200")), ([], D("999")), (None, D("1"))]
    out = insights.top_diagnoses(rows, {"I10": "Essential (primary) hypertension"})
    assert out == [
        {"code": "E11.9", "title": None, "claims": 1, "allowed": 300.0},
        {"code": "I10", "title": "Essential (primary) hypertension", "claims": 1,
         "allowed": 200.0},
    ]  # fmt: skip


def test_pa_turnaround_days() -> None:
    t0 = dt.datetime(2026, 3, 1, tzinfo=dt.UTC)
    rows = [
        ("APPROVED", t0, t0 + dt.timedelta(days=2)),
        ("DENIED", t0, t0 + dt.timedelta(days=4)),
        ("APPROVED", t0, t0 + dt.timedelta(days=3)),
        ("PENDING", t0, None),
    ]
    out = insights.pa_turnaround(rows)
    assert out["total"] == 4 and out["decided"] == 3 and out["open"] == 1
    assert out["avg_days"] == 3.0 and out["median_days"] == 3.0 and out["max_days"] == 4.0
    assert out["avg_days_by_outcome"] == {"APPROVED": 2.5, "DENIED": 4.0}
    assert insights.pa_turnaround([])["avg_days"] is None


def test_percentile_nearest_rank() -> None:
    assert insights.percentile([], 50) is None
    values = list(range(1, 101))
    assert insights.percentile(values, 50) == 50
    assert insights.percentile(values, 95) == 95
    assert insights.percentile([700], 95) == 700


def test_model_fallbacks_only_count_backup_main_providers() -> None:
    chain = ["gemini", "groq", "openrouter"]
    messages = [
        ["groq_fast:llama-8b", "gemini:gemini-2.5-flash"],  # primary answered
        ["groq_fast:llama-8b", "groq:llama-70b"],  # gemini unavailable
        ["ollama:llama3.2"],  # privacy mode: not counted
        [],  # safety route, no model
        ["openrouter:x"],  # fallback
    ]
    out = insights.model_fallbacks(messages, chain)
    assert out["primary"] == "gemini"
    assert out["llm_messages"] == 3 and out["fallback_messages"] == 2
    assert out["fallback_rate"] == 0.667
    assert out["by_provider"] == {"gemini": 1, "groq": 1, "openrouter": 1}


# ---- live endpoint vs SQL spot checks (seeded database) ----------------------


def _seeded() -> bool:
    try:
        from app.db.models import Claim
        from app.db.session import session_scope

        with session_scope() as db:
            return bool(db.scalar(select(func.count()).select_from(Claim)))
    except Exception:
        return False


@pytest.fixture
def admin_data(isolated_db: None) -> Iterator[dict[str, Any]]:
    if not _seeded():
        pytest.skip("database not seeded")
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db.models import User
    from app.db.session import session_scope
    from app.main import create_app

    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    with session_scope() as db:
        username = db.scalar(select(User.username).where(User.role == "admin").limit(1))
    if not username:
        pytest.skip("no admin login seeded")
    with TestClient(create_app()) as client:
        r = client.post(
            "/api/auth/login", json={"username": username, "password": settings.demo_password}
        )
        assert r.status_code == 200, r.text
        r = client.get("/api/admin/analytics")
        assert r.status_code == 200, r.text
        yield r.json()


async def test_analytics_requires_a_login(client: Any) -> None:
    assert (await client.get("/api/admin/analytics")).status_code in (401, 403)


def test_claim_totals_match_sql(admin_data: dict[str, Any]) -> None:
    from app.db.models import Claim
    from app.db.session import session_scope

    with session_scope() as db:
        count = db.scalar(select(func.count()).select_from(Claim))
        allowed = float(db.scalar(select(func.sum(Claim.allowed))) or 0)
        denied = db.scalar(select(func.count()).select_from(Claim).where(Claim.status == "DENIED"))
        top = db.execute(
            select(Claim.hcpcs_code, func.sum(Claim.allowed).label("s"))
            .group_by(Claim.hcpcs_code)
            .order_by(func.sum(Claim.allowed).desc(), Claim.hcpcs_code)
            .limit(1)
        ).one()
    months = admin_data["claims"]["by_month"]
    assert sum(m["claims"] for m in months) == count
    assert sum(m["denied"] for m in months) == denied
    assert sum(m["allowed"] for m in months) == pytest.approx(allowed, abs=0.05)
    assert admin_data["claims"]["total_allowed"] == pytest.approx(allowed, abs=0.01)
    assert sum(r["denied"] for r in admin_data["claims"]["denials_by_reason"]) == denied
    first = admin_data["claims"]["top_procedures"][0]
    assert first["code"] == top[0] and first["allowed"] == pytest.approx(float(top[1]), abs=0.01)


def test_pa_counts_match_sql(admin_data: dict[str, Any]) -> None:
    from app.db.models import PaRequest
    from app.db.session import session_scope

    with session_scope() as db:
        total = db.scalar(select(func.count()).select_from(PaRequest))
        decided = db.scalar(
            select(func.count()).select_from(PaRequest).where(PaRequest.decided_at.is_not(None))
        )
    pa = admin_data["prior_auth"]
    assert pa["total"] == total and pa["decided"] == decided
    assert admin_data["synthetic_data"] is True
