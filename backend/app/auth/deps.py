"""FastAPI dependencies for identity and access — security layer 1.

Who the user is comes from the verified session cookie and then the database,
on every request. Nothing in a request body, a chat message or a model's tool
arguments can change it.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth.jwt import CSRF_HEADER, SESSION_COOKIE, InvalidToken, verify_token
from app.db.models import User
from app.db.session import get_db

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """The logged-in user, or a 401.

    State-changing requests must also carry the session's CSRF token in the
    ``X-CSRF-Token`` header.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    try:
        claims = verify_token(token)
    except InvalidToken as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Session expired. Sign in again."
        ) from error

    if request.method not in _SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, claims.csrf):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or invalid CSRF token.")

    user = db.get(User, claims.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not found.")
    return user


def require_role(*roles: str) -> Callable[[User], User]:
    """Dependency factory: the logged-in user must hold one of these roles."""

    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed for this account.")
        return user

    return check
