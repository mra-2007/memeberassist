"""Insights dashboard (Phase 17): claims, utilization and chatbot-quality figures.

Every number here is computed on request from the live tables; nothing is
cached or pre-aggregated. The arithmetic lives in small pure functions that
take plain rows, so the tests can check them against hand-worked figures and
against direct SQL on the seeded database.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import AuditLog, Claim, Message, PaRequest, ProcedurePrice
from app.tools.reference import icd10_titles

#: How many procedures and diagnoses the "top by cost" charts show.
TOP_N = 10


def _money(value: Decimal | float | None) -> float:
    return round(float(value or 0), 2)


# ---- claims & utilization ---------------------------------------------------


def claims_by_month(
    rows: Iterable[tuple[dt.date, Decimal, Decimal, Decimal, str]],
) -> list[dict[str, Any]]:
    """Claim count, allowed cost, plan paid and member share per service month.

    Args:
        rows: ``(service_date, allowed, plan_paid, member_resp, status)`` per claim.

    Returns:
        One entry per month, oldest first. ``denied`` counts denied claims.
    """
    months: dict[str, dict[str, Any]] = {}
    for service_date, allowed, plan_paid, member_resp, status in rows:
        key = service_date.strftime("%Y-%m")
        m = months.setdefault(
            key,
            {"month": key, "claims": 0, "denied": 0, "allowed": 0.0, "plan_paid": 0.0,
             "member_paid": 0.0},
        )  # fmt: skip
        m["claims"] += 1
        m["denied"] += status == "DENIED"
        m["allowed"] += float(allowed or 0)
        m["plan_paid"] += float(plan_paid or 0)
        m["member_paid"] += float(member_resp or 0)
    out = []
    for key in sorted(months):
        m = months[key]
        for field in ("allowed", "plan_paid", "member_paid"):
            m[field] = round(m[field], 2)
        m["denial_rate"] = round(m["denied"] / m["claims"], 3)
        out.append(m)
    return out


def denial_rate_by_reason(
    rows: Iterable[tuple[str, str | None, str | None]], total_claims: int
) -> list[dict[str, Any]]:
    """Denied claims per denial code, with each code's share of all claims.

    Args:
        rows: ``(status, denial_code, denial_reason)`` per claim.
        total_claims: Number of claims, the denominator of ``rate``.
    """
    counts: dict[str, int] = defaultdict(int)
    reasons: dict[str, str] = {}
    for status, code, reason in rows:
        if status != "DENIED":
            continue
        key = code or "UNSPECIFIED"
        counts[key] += 1
        if reason and key not in reasons:
            reasons[key] = reason
    return [
        {
            "code": code,
            "reason": reasons.get(code),
            "denied": count,
            "rate": round(count / total_claims, 4) if total_claims else None,
        }
        for code, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def top_procedures(
    rows: Iterable[tuple[str, Decimal, Decimal]],
    descriptions: dict[str, str],
    limit: int = TOP_N,
) -> list[dict[str, Any]]:
    """Procedures (HCPCS/CPT) ranked by total allowed cost.

    Args:
        rows: ``(hcpcs_code, allowed, plan_paid)`` per claim.
        descriptions: Code -> description, from the CMS price table.
        limit: How many to return.
    """
    totals: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])
    for code, allowed, plan_paid in rows:
        t = totals[code]
        t[0] += 1
        t[1] += float(allowed or 0)
        t[2] += float(plan_paid or 0)
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1][1], kv[0]))[:limit]
    return [
        {
            "code": code,
            "description": descriptions.get(code),
            "claims": int(t[0]),
            "allowed": round(t[1], 2),
            "plan_paid": round(t[2], 2),
        }
        for code, t in ranked
    ]


def top_diagnoses(
    rows: Iterable[tuple[Sequence[str] | None, Decimal]],
    titles: dict[str, str],
    limit: int = TOP_N,
) -> list[dict[str, Any]]:
    """Diagnoses (ICD-10-CM) ranked by total allowed cost.

    A claim's cost is attributed to its primary (first-listed) diagnosis, as
    on a claim form, so no dollar is counted twice.

    Args:
        rows: ``(icd10_codes, allowed)`` per claim.
        titles: ICD-10 code -> verified official title.
        limit: How many to return.
    """
    totals: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for codes, allowed in rows:
        if not codes:
            continue
        t = totals[codes[0]]
        t[0] += 1
        t[1] += float(allowed or 0)
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1][1], kv[0]))[:limit]
    return [
        {"code": code, "title": titles.get(code), "claims": int(t[0]), "allowed": round(t[1], 2)}
        for code, t in ranked
    ]


def pa_turnaround(
    rows: Iterable[tuple[str, dt.datetime, dt.datetime | None]],
) -> dict[str, Any]:
    """Prior-authorization turnaround: days from submission to decision.

    Args:
        rows: ``(status, submitted_at, decided_at)`` per PA request.

    Returns:
        Counts by status, and average / median / max days over decided requests.
    """
    by_status: dict[str, int] = defaultdict(int)
    days: list[float] = []
    by_outcome: dict[str, list[float]] = defaultdict(list)
    for status, submitted, decided in rows:
        by_status[status] += 1
        if decided is not None and submitted is not None:
            d = (decided - submitted).total_seconds() / 86400
            days.append(d)
            by_outcome[status].append(d)
    return {
        "total": sum(by_status.values()),
        "by_status": dict(by_status),
        "decided": len(days),
        "open": sum(by_status.values()) - len(days),
        "avg_days": round(sum(days) / len(days), 2) if days else None,
        "median_days": round(median(days), 2) if days else None,
        "max_days": round(max(days), 2) if days else None,
        "avg_days_by_outcome": {
            status: round(sum(v) / len(v), 2) for status, v in sorted(by_outcome.items())
        },
    }


# ---- chatbot quality --------------------------------------------------------


def percentile(values: Sequence[int], pct: float) -> int | None:
    """Nearest-rank percentile (``pct`` in 0-100); None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * pct // 100))  # ceil without float error
    return int(ordered[int(rank) - 1])


def latency_summary(rows: Iterable[tuple[dt.datetime, int]]) -> dict[str, Any]:
    """Answer latency: median and p95 overall, and the median per day.

    Args:
        rows: ``(created_at, latency_ms)`` per answered assistant message.
    """
    all_ms: list[int] = []
    per_day: dict[str, list[int]] = defaultdict(list)
    for created_at, ms in rows:
        all_ms.append(int(ms))
        per_day[created_at.date().isoformat()].append(int(ms))
    return {
        "answers": len(all_ms),
        "p50_ms": percentile(all_ms, 50),
        "p95_ms": percentile(all_ms, 95),
        "by_day": [
            {"day": day, "p50_ms": percentile(v, 50), "answers": len(v)}
            for day, v in sorted(per_day.items())
        ],
    }


def model_fallbacks(
    message_models: Iterable[Sequence[str]], main_chain: Sequence[str]
) -> dict[str, Any]:
    """How often the main model was unavailable and a fallback provider answered.

    Each audited message lists the ``provider:model`` pairs it used. A message
    counts as a fallback when a main-chain provider other than the first one
    (the primary) produced part of it. Privacy-mode (local) messages and
    auxiliary-only providers are not part of the main chain and never count.

    Args:
        message_models: The ``models`` list from each ``message`` audit event.
        main_chain: The configured main provider order, primary first.
    """
    primary = main_chain[0] if main_chain else None
    backups = set(main_chain[1:])
    by_provider: dict[str, int] = defaultdict(int)
    llm_messages = 0
    fallbacks = 0
    for models in message_models:
        providers = {str(m).split(":", 1)[0] for m in models}
        main_used = providers & set(main_chain)
        if not main_used:
            continue
        llm_messages += 1
        for provider in main_used:
            by_provider[provider] += 1
        if providers & backups:
            fallbacks += 1
    return {
        "primary": primary,
        "llm_messages": llm_messages,
        "fallback_messages": fallbacks,
        "fallback_rate": round(fallbacks / llm_messages, 3) if llm_messages else None,
        "by_provider": dict(by_provider),
    }


# ---- the one call the API makes --------------------------------------------


def overview(db: Session) -> dict[str, Any]:
    """Everything the Phase 17 dashboard adds, read from the live tables."""
    claims = db.execute(
        select(
            Claim.service_date, Claim.allowed, Claim.plan_paid, Claim.member_resp, Claim.status,
            Claim.denial_code, Claim.denial_reason, Claim.hcpcs_code, Claim.icd10_codes,
        )
    ).all()  # fmt: skip
    price_rows = db.execute(
        select(ProcedurePrice.hcpcs_code, ProcedurePrice.description).order_by(
            ProcedurePrice.data_year
        )
    ).all()
    descriptions: dict[str, str] = {str(r[0]): str(r[1]) for r in price_rows}
    pas = db.execute(select(PaRequest.status, PaRequest.submitted_at, PaRequest.decided_at)).all()
    answered = db.execute(
        select(Message.created_at, Message.latency_ms).where(
            Message.role == "assistant",
            Message.path == "answered",
            Message.latency_ms.is_not(None),
        )
    ).all()
    audited = db.scalars(select(AuditLog.details_masked).where(AuditLog.event == "message")).all()
    message_models = [d.get("models") or [] for d in audited if isinstance(d, dict)]

    return {
        "claims": {
            "by_month": claims_by_month((c[0], c[1], c[2], c[3], c[4]) for c in claims),
            "denials_by_reason": denial_rate_by_reason(
                ((c[4], c[5], c[6]) for c in claims), len(claims)
            ),
            "top_procedures": top_procedures(((c[7], c[1], c[2]) for c in claims), descriptions),
            "top_diagnoses": top_diagnoses(((c[8], c[1]) for c in claims), icd10_titles()),
            "total_allowed": _money(sum((c[1] or 0) for c in claims)),
        },
        "prior_auth": pa_turnaround((p[0], p[1], p[2]) for p in pas),
        "chat": {
            "latency": latency_summary((r[0], int(r[1] or 0)) for r in answered),
            "model_fallbacks": model_fallbacks(message_models, get_settings().main_chain),
        },
        "synthetic_data": True,
    }
