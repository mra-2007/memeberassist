"""Member self-service pages that read the database directly, with no language model.

``GET /api/member/glance`` backs the "My plan at a glance" page. The member is
taken from the verified session only; there is no member id in the path or
query, so one member can never ask for another's glance.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.db.models import Member, User
from app.db.session import get_db
from app.gateway import audit
from app.services import plan_glance

router = APIRouter(prefix="/api/member", tags=["member"])
member_only = require_role("member")


@router.get("/glance")
def glance(
    response: Response, user: User = Depends(member_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The signed-in member's plan year on one page."""
    member = db.get(Member, user.member_id) if user.member_id else None
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No member record for this login.")
    try:
        result = plan_glance.build_glance(db, member, user_id=user.id)
    except plan_glance.GlanceError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    audit.append_event(
        db, event="plan_glance_view", user_id=user.id,
        details={
            "open_prior_authorizations": len(result["prior_authorizations"]),
            "appeals": len(result["appeals"]),
            "refills": len(result["refills"]),
        },
    )  # fmt: skip
    response.headers["Cache-Control"] = "no-store"
    return result
