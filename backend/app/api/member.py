"""Member self-service pages that read the database directly, with no language model.

``GET /api/member/glance`` backs the "My plan at a glance" page,
``GET /api/member/what-if`` the cost what-if slider and
``GET /api/member/plan-match`` the plan matchmaker. The member is taken from
the verified session only; there is no member id in the path or query, so one
member can never ask for another's data.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.db.models import Member, User
from app.db.session import get_db
from app.gateway import audit
from app.services import plan_glance, plan_match, what_if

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


def _member(db: Session, user: User) -> Member:
    member = db.get(Member, user.member_id) if user.member_id else None
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No member record for this login.")
    return member


@router.get("/what-if/services")
def what_if_services(
    _: User = Depends(member_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Services the what-if slider can price (real CMS benchmark prices)."""
    return {
        "services": [
            {
                "code": s.code,
                "name": s.name,
                "benefit": s.benefit_name,
                "benchmark": str(s.benchmark),
            }
            for s in what_if.services(db)
        ],
        "max_visits": what_if.MAX_VISITS,
    }


@router.get("/what-if")
def what_if_estimate(
    response: Response,
    code: str = Query(min_length=5, max_length=5, pattern=r"^\d{5}$"),
    visits: int = Query(ge=1, le=what_if.MAX_VISITS),
    price: Decimal | None = Query(default=None, ge=0, le=50000, decimal_places=2),
    user: User = Depends(member_only),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """What the member pays for ``visits`` of one service at one price per visit."""
    try:
        result = what_if.what_if(db, _member(db, user), code=code, visits=visits, price=price)
    except what_if.WhatIfError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/plan-match")
def plan_matchmaker(
    response: Response, user: User = Depends(member_only), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """This plan year's claims re-priced under every plan on file, cheapest first."""
    try:
        result = plan_match.match(db, _member(db, user))
    except plan_match.PlanMatchError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    audit.append_event(
        db, event="plan_match_view", user_id=user.id,
        details={"plans": len(result["plans"]), "claims": result["claims_compared"]},
    )  # fmt: skip
    response.headers["Cache-Control"] = "no-store"
    return result
