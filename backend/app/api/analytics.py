"""Staff analytics (admin only): fixed, aggregate-only report templates.

Sits beside ``/api/admin/analytics`` (the Phase 17 dashboard, one fixed bundle
of charts) and adds two things it does not have: a parameterised report
catalogue, and "ask a question", where a language model picks a report id and
parameter values. The model never writes or sees SQL, and never sees data.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.db.models import User
from app.db.session import get_db
from app.gateway import audit, llm_router
from app.services import analytics_ask
from app.services import analytics_templates as templates

router = APIRouter(prefix="/api/analytics", tags=["analytics"])
_admin = require_role("admin")


class AskRequest(BaseModel):
    """An admin's plain-English analytics question."""

    question: str = Field(min_length=1, max_length=analytics_ask.MAX_QUESTION_CHARS)


@router.get("/templates")
def list_templates(_: User = Depends(_admin)) -> dict[str, Any]:
    """The report catalogue: ids, titles, parameters and allowed values."""
    return {"templates": templates.catalogue(), "synthetic_data": True}


@router.get("/reports/{template_id}")
def run_report(
    template_id: str,
    request: Request,
    _: User = Depends(_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run one fixed report. Query-string values are checked against the
    template's allowlist; unknown names or values are a 422."""
    try:
        return templates.run(db, template_id, dict(request.query_params))
    except templates.InvalidReportError as error:
        code = (
            status.HTTP_404_NOT_FOUND
            if template_id not in templates.TEMPLATES
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, str(error)) from error


@router.post("/ask")
def ask(
    body: AskRequest, user: User = Depends(_admin), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Let the model pick a report for a question, then run that report."""
    try:
        choice = analytics_ask.choose(body.question)
    except analytics_ask.QuestionRefusedError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    except templates.InvalidReportError as error:
        audit.append_event(
            db, event="analytics_query", user_id=user.id, details={"via": "ask", "ok": False}
        )
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{error} Pick a report from the list instead.",
        ) from error
    except llm_router.LlmError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The language service is busy. Pick a report from the list instead.",
        ) from error

    audit.append_event(
        db,
        event="analytics_query",
        user_id=user.id,
        details={
            "via": "ask",
            "ok": choice.template_id is not None,
            "template": choice.template_id,
            "params": choice.params,
            "model": choice.model,
        },
    )
    if choice.template_id is None:
        return {"matched": False, "reason": choice.reason, "chosen_by": choice.model}
    report = templates.run(db, choice.template_id, choice.params)
    return {"matched": True, "chosen_by": choice.model, "report": report}
