"""Sign-in, sign-out and "who am I"."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.auth.jwt import CSRF_COOKIE, SESSION_COOKIE, issue_token
from app.auth.passwords import hash_password, verify_password
from app.config import get_settings
from app.db.models import Plan, Refill, User
from app.db.session import get_db
from app.gateway import audit
from app.gateway.rate_limit import LOGIN_LIMIT_PER_MINUTE, limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """A real hash to verify against when the username is unknown.

    A wrong username and a wrong password then take the same time and give the
    same answer, so the endpoint cannot be used to find out which usernames exist.
    """
    return hash_password("not-a-real-account-password")


class LoginRequest(BaseModel):
    """Sign-in form."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


def _profile(user: User, db: Session) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "synthetic": user.is_synthetic,
    }
    if user.member is not None:
        plan = db.get(Plan, user.member.plan_id)
        profile["member_id"] = user.member.member_id
        profile["plan_name"] = plan.name if plan else None

        if user.role == "member":
            profile["refill_alert_count"] = (
                db.scalar(
                    select(func.count(Refill.id)).where(
                        Refill.member_id == user.member.member_id,
                        Refill.next_due <= date.today() + timedelta(days=7),
                    )
                )
                or 0
            )
    return profile


@router.post("/login")
def login(
    body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Check the password and start a session in httpOnly cookies."""
    client = request.client.host if request.client else "unknown"
    allowed, retry_after = limiter.allow(f"login:{client}", LOGIN_LIMIT_PER_MINUTE)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many sign-in attempts. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    user = db.scalar(select(User).where(User.username == body.username.strip()))
    valid = verify_password(user.password_hash if user else _dummy_hash(), body.password)
    if user is None or not valid:
        audit.append_event(db, event="login_failed", user_id=user.id if user else None)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password.")

    token, csrf, max_age = issue_token(user.id, user.role)
    secure = get_settings().app_env == "production"
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        samesite="strict",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=max_age,
        httponly=False,
        samesite="strict",
        secure=secure,
        path="/",
    )
    audit.append_event(db, event="login", user_id=user.id, details={"role": user.role})
    return {"user": _profile(user, db), "csrf_token": csrf}


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
    """End the session by clearing its cookies."""
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The signed-in user's profile."""
    return {"user": _profile(user, db)}


@router.get("/demo-accounts")
def demo_accounts(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Usernames of the seeded demo logins, shown on the sign-in page.

    All of them are synthetic. The shared demo password is in `.env`
    (``DEMO_PASSWORD``) and is never returned here.
    """
    users = db.scalars(select(User).where(User.is_synthetic.is_(True)).order_by(User.id)).all()
    return {
        "accounts": [
            {"username": u.username, "role": u.role, "display_name": u.display_name} for u in users
        ]
    }
