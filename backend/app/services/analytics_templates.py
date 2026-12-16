"""Staff analytics: a fixed catalogue of SQL report templates.

Each report is a hand-written, aggregate-only SQL query with bound parameters.
Nothing outside this module can add SQL: a caller (the analytics page, or the
language model behind "ask a question") may only name a template id and give
values for that template's declared parameters, and every value is checked
against an allowlist or a numeric range before it reaches the database.

No template selects a member, provider or claim identifier; every row is a
group with a count or a sum. ``run`` also refuses any row holding a column the
template did not declare, so a later edit cannot leak a field by accident.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Date, DateTime, Integer, bindparam, text
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import TextClause


class InvalidReportError(ValueError):
    """A template id or parameter value is not allowed."""


# ---- parameters ---------------------------------------------------------------


@dataclass(frozen=True)
class Param:
    """One parameter a template accepts.

    Attributes:
        name: Query-string / JSON key.
        description: One line for the UI and for the model's catalogue.
        default: Value used when the caller leaves it out.
        choices: Allowed values for a choice parameter.
        minimum: Lowest allowed value for an integer parameter.
        maximum: Highest allowed value for an integer parameter.
    """

    name: str
    description: str
    default: str | int
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None

    @property
    def kind(self) -> str:
        return "choice" if self.choices else "int"

    def coerce(self, raw: object) -> str | int:
        """Check one value against the allowlist or range and return it typed.

        Raises:
            InvalidReportError: when the value is not allowed. The message never
                echoes the value, because it can come from a model.
        """
        if raw is None or raw == "":
            return self.default
        if self.choices:
            value = str(raw).strip().lower()
            if value not in self.choices:
                raise InvalidReportError(
                    f"'{self.name}' must be one of: {', '.join(self.choices)}."
                )
            return value
        if isinstance(raw, bool):
            raise InvalidReportError(f"'{self.name}' must be a whole number.")
        try:
            number = int(str(raw).strip())
        except ValueError as error:
            raise InvalidReportError(f"'{self.name}' must be a whole number.") from error
        lo = self.minimum if self.minimum is not None else number
        hi = self.maximum if self.maximum is not None else number
        if not lo <= number <= hi:
            raise InvalidReportError(f"'{self.name}' must be between {lo} and {hi}.")
        return number

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
            "default": self.default,
        }
        if self.choices:
            out["choices"] = list(self.choices)
        else:
            out["minimum"] = self.minimum
            out["maximum"] = self.maximum
        return out


MONTHS = Param(
    "months",
    "Look back this many months by service date; 0 means all time.",
    default=0,
    minimum=0,
    maximum=60,
)
DAYS = Param(
    "days",
    "Look back this many days; 0 means all time.",
    default=0,
    minimum=0,
    maximum=730,
)


# ---- templates ----------------------------------------------------------------


@dataclass(frozen=True)
class Column:
    """One output column: key, human label and how to format it."""

    key: str
    label: str
    kind: str = "number"  # number | money | percent | days | text


@dataclass(frozen=True)
class Template:
    """A fixed report: its SQL lives in ``runner``; callers only pick params."""

    id: str
    title: str
    description: str
    params: tuple[Param, ...]
    columns: tuple[Column, ...]
    label_key: str
    value_key: str
    runner: Callable[[Session, Mapping[str, Any]], list[dict[str, Any]]] = field(repr=False)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "params": [p.describe() for p in self.params],
            "columns": [{"key": c.key, "label": c.label, "kind": c.kind} for c in self.columns],
            "chart": {"label": self.label_key, "value": self.value_key},
        }


def _since_date(months: int) -> dt.date:
    if months <= 0:
        return dt.date(1900, 1, 1)
    today = dt.date.today()
    index = today.year * 12 + (today.month - 1) - months
    return dt.date(index // 12, index % 12 + 1, 1)


def _since_ts(days: int) -> dt.datetime:
    if days <= 0:
        return dt.datetime(1900, 1, 1, tzinfo=dt.UTC)
    return dt.datetime.now(dt.UTC) - dt.timedelta(days=days)


def _dialect(db: Session) -> str:
    return db.get_bind().dialect.name


def _num(value: Any, digits: int = 2) -> float | None:
    return None if value is None else round(float(value), digits)


# 1. Claim denial rate by reason -------------------------------------------------

_DENIALS_SQL = text(
    """
    SELECT COALESCE(c.denial_code, 'UNSPECIFIED') AS reason_code,
           MIN(c.denial_reason) AS reason,
           COUNT(*) AS denied
    FROM claims c
    WHERE c.status = 'DENIED' AND c.service_date >= :since
    GROUP BY COALESCE(c.denial_code, 'UNSPECIFIED')
    ORDER BY denied DESC, reason_code
    """
).bindparams(bindparam("since", type_=Date()))

_CLAIM_TOTAL_SQL = text("SELECT COUNT(*) FROM claims c WHERE c.service_date >= :since").bindparams(
    bindparam("since", type_=Date())
)


def _denial_rate_by_reason(db: Session, p: Mapping[str, Any]) -> list[dict[str, Any]]:
    since = _since_date(int(p["months"]))
    total = int(db.execute(_CLAIM_TOTAL_SQL, {"since": since}).scalar() or 0)
    rows = db.execute(_DENIALS_SQL, {"since": since}).mappings().all()
    return [
        {
            "reason_code": str(r["reason_code"]),
            "reason": r["reason"],
            "denied": int(r["denied"]),
            "denial_rate": round(int(r["denied"]) / total, 4) if total else None,
        }
        for r in rows
    ]


# 2. Top services by cost --------------------------------------------------------

#: One fixed statement per allowed metric; the metric never reaches SQL as text.
_TOP_SERVICES_SQL: dict[str, TextClause] = {
    metric: text(
        f"""
        SELECT c.hcpcs_code AS code, COUNT(*) AS claims, SUM(c.{metric}) AS total
        FROM claims c
        WHERE c.service_date >= :since
        GROUP BY c.hcpcs_code
        ORDER BY total DESC, code
        LIMIT :limit
        """  # metric comes from this module's fixed tuple, never a caller
    ).bindparams(bindparam("since", type_=Date()), bindparam("limit", type_=Integer()))
    for metric in ("allowed", "plan_paid", "member_resp")
}

_DESCRIPTIONS_SQL = text(
    "SELECT p.hcpcs_code, p.description FROM procedure_prices p ORDER BY p.data_year"
)


def _top_services_by_cost(db: Session, p: Mapping[str, Any]) -> list[dict[str, Any]]:
    descriptions = {str(code): str(desc) for code, desc in db.execute(_DESCRIPTIONS_SQL).all()}
    rows = (
        db.execute(
            _TOP_SERVICES_SQL[str(p["metric"])],
            {"since": _since_date(int(p["months"])), "limit": int(p["limit"])},
        )
        .mappings()
        .all()
    )
    return [
        {
            "code": str(r["code"]),
            "description": descriptions.get(str(r["code"])),
            "claims": int(r["claims"]),
            "total": _num(r["total"]),
        }
        for r in rows
    ]


# 3. Prior-authorization turnaround ----------------------------------------------

_PA_DAYS = {
    "postgresql": "EXTRACT(EPOCH FROM (pa.decided_at - pa.submitted_at)) / 86400.0",
    "sqlite": "(julianday(pa.decided_at) - julianday(pa.submitted_at))",
}
_PA_GROUP = {"status": "pa.status", "service": "pa.hcpcs_code"}


def _pa_sql(dialect: str, group_by: str) -> TextClause:
    days = _PA_DAYS.get(dialect, _PA_DAYS["postgresql"])
    return text(
        f"""
        SELECT {_PA_GROUP[group_by]} AS grp,
               COUNT(*) AS requests,
               SUM(CASE WHEN pa.decided_at IS NULL THEN 1 ELSE 0 END) AS still_open,
               AVG({days}) AS avg_days,
               MAX({days}) AS max_days
        FROM pa_requests pa
        WHERE pa.submitted_at >= :since
        GROUP BY {_PA_GROUP[group_by]}
        ORDER BY requests DESC, grp
        """  # both fragments come from this module's fixed dicts
    ).bindparams(bindparam("since", type_=DateTime(timezone=True)))


def _pa_turnaround(db: Session, p: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = (
        db.execute(_pa_sql(_dialect(db), str(p["group_by"])), {"since": _since_ts(int(p["days"]))})
        .mappings()
        .all()
    )
    return [
        {
            "group": str(r["grp"]),
            "requests": int(r["requests"]),
            "still_open": int(r["still_open"] or 0),
            "avg_days": _num(r["avg_days"]),
            "max_days": _num(r["max_days"]),
        }
        for r in rows
    ]


# 4. Handoff volume ---------------------------------------------------------------

_HANDOFF_GROUP = {"trigger": "h.trigger", "status": "h.status", "day": "DATE(h.created_at)"}


def _handoff_sql(group_by: str) -> TextClause:
    order = "grp" if group_by == "day" else "handoffs DESC, grp"
    return text(
        f"""
        SELECT {_HANDOFF_GROUP[group_by]} AS grp,
               COUNT(*) AS handoffs,
               SUM(CASE WHEN h.status = 'open' THEN 1 ELSE 0 END) AS still_open
        FROM handoffs h
        WHERE h.created_at >= :since
        GROUP BY {_HANDOFF_GROUP[group_by]}
        ORDER BY {order}
        """  # fragments come from this module's fixed dict
    ).bindparams(bindparam("since", type_=DateTime(timezone=True)))


def _handoff_volume(db: Session, p: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = (
        db.execute(_handoff_sql(str(p["group_by"])), {"since": _since_ts(int(p["days"]))})
        .mappings()
        .all()
    )
    return [
        {
            "group": str(r["grp"]).replace("_", " "),
            "handoffs": int(r["handoffs"]),
            "still_open": int(r["still_open"] or 0),
        }
        for r in rows
    ]


# ---- the catalogue -------------------------------------------------------------

TEMPLATES: dict[str, Template] = {
    t.id: t
    for t in (
        Template(
            id="denial_rate_by_reason",
            title="Claim denial rate by reason",
            description="Denied claims per denial code, as a share of all claims in the window.",
            params=(MONTHS,),
            columns=(
                Column("reason_code", "Denial code", "text"),
                Column("reason", "Reason", "text"),
                Column("denied", "Denied claims"),
                Column("denial_rate", "Share of all claims", "percent"),
            ),
            label_key="reason_code",
            value_key="denial_rate",
            runner=_denial_rate_by_reason,
        ),
        Template(
            id="top_services_by_cost",
            title="Top services by cost",
            description="Procedures (HCPCS/CPT) ranked by total allowed, plan-paid or "
            "member-paid amount.",
            params=(
                Param(
                    "metric",
                    "Which amount to rank by.",
                    default="allowed",
                    choices=("allowed", "plan_paid", "member_resp"),
                ),
                Param("limit", "How many services to show.", default=10, minimum=3, maximum=20),
                MONTHS,
            ),
            columns=(
                Column("code", "Code", "text"),
                Column("description", "Service", "text"),
                Column("claims", "Claims"),
                Column("total", "Total", "money"),
            ),
            label_key="code",
            value_key="total",
            runner=_top_services_by_cost,
        ),
        Template(
            id="pa_turnaround",
            title="Prior-authorization turnaround",
            description="Days from submission to decision, grouped by outcome or by service.",
            params=(
                Param(
                    "group_by",
                    "Group requests by outcome status or by service code.",
                    default="status",
                    choices=("status", "service"),
                ),
                DAYS,
            ),
            columns=(
                Column("group", "Group", "text"),
                Column("requests", "Requests"),
                Column("still_open", "Still open"),
                Column("avg_days", "Average days", "days"),
                Column("max_days", "Longest", "days"),
            ),
            label_key="group",
            value_key="avg_days",
            runner=_pa_turnaround,
        ),
        Template(
            id="handoff_volume",
            title="Handoff volume",
            description="Conversations handed to a human agent, by trigger, status or day.",
            params=(
                Param(
                    "group_by",
                    "Group handoffs by what triggered them, their status, or the day.",
                    default="trigger",
                    choices=("trigger", "status", "day"),
                ),
                DAYS,
            ),
            columns=(
                Column("group", "Group", "text"),
                Column("handoffs", "Handoffs"),
                Column("still_open", "Still open"),
            ),
            label_key="group",
            value_key="handoffs",
            runner=_handoff_volume,
        ),
    )
}


def catalogue() -> list[dict[str, Any]]:
    """Every template with its parameters, for the UI and the model prompt."""
    return [t.describe() for t in TEMPLATES.values()]


def validate(template_id: object, raw_params: Mapping[str, Any] | None) -> tuple[Template, dict]:
    """Resolve a template id and check every parameter value.

    Unknown parameter names are rejected rather than ignored, so a typo or a
    model's invented field is visible instead of silently changing nothing.

    Raises:
        InvalidReportError: unknown template, unknown parameter, or a bad value.
    """
    template = TEMPLATES.get(str(template_id)) if isinstance(template_id, str) else None
    if template is None:
        raise InvalidReportError("Unknown report.")
    raw = dict(raw_params or {})
    allowed = {p.name for p in template.params}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise InvalidReportError(f"This report does not take: {', '.join(unknown)}.")
    return template, {p.name: p.coerce(raw.get(p.name)) for p in template.params}


def run(db: Session, template_id: object, raw_params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate, run one fixed template and return its aggregate rows.

    Raises:
        InvalidReportError: see :func:`validate`.
    """
    template, params = validate(template_id, raw_params)
    rows = template.runner(db, params)
    declared = {c.key for c in template.columns}
    for row in rows:
        if set(row) - declared:
            raise RuntimeError(f"{template.id} returned an undeclared column")
    return {
        **template.describe(),
        "template": template.id,
        "values": params,
        "rows": rows,
        "synthetic_data": True,
    }
