"""Session tokens: signed JWTs carried in an httpOnly cookie.

The token holds only the user's id and role and an expiry. It is signed with
HS256 using ``JWT_SECRET`` from `.env`. The browser never sees it from
JavaScript (httpOnly), it is not sent on cross-site requests
(SameSite=Strict), and state-changing requests must also echo a separate CSRF
token, so a forged cross-site form cannot act as the user.
"""

from __future__ import annotations

import datetime as dt
import secrets
from dataclasses import dataclass

import jwt

from app.config import get_settings

ALGORITHM = "HS256"
SESSION_COOKIE = "ma_session"
CSRF_COOKIE = "ma_csrf"
CSRF_HEADER = "X-CSRF-Token"


class InvalidToken(Exception):  # noqa: N818  (reads better at call sites than InvalidTokenError)
    """The session token is missing, expired, malformed or wrongly signed."""


@dataclass(frozen=True)
class SessionClaims:
    """What a verified token says.

    Attributes:
        user_id: The user's database id.
        role: The role at the time of login; the database is still consulted.
        csrf: The CSRF token bound to this session.
    """

    user_id: int
    role: str
    csrf: str


def _secret() -> str:
    secret = get_settings().jwt_secret
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters in .env")
    return secret


def issue_token(user_id: int, role: str) -> tuple[str, str, int]:
    """Create a session token.

    Returns:
        ``(token, csrf_token, max_age_seconds)``.
    """
    minutes = get_settings().jwt_expire_minutes
    now = dt.datetime.now(dt.UTC)
    csrf = secrets.token_urlsafe(24)
    token = jwt.encode(
        {
            "sub": str(user_id),
            "role": role,
            "csrf": csrf,
            "iat": now,
            "exp": now + dt.timedelta(minutes=minutes),
        },
        _secret(),
        algorithm=ALGORITHM,
    )
    return token, csrf, minutes * 60


def verify_token(token: str) -> SessionClaims:
    """Verify a session token's signature and expiry.

    Raises:
        InvalidToken: for any token that should not be trusted.
    """
    try:
        payload = jwt.decode(
            token, _secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub", "csrf"]}
        )
        return SessionClaims(
            int(payload["sub"]), str(payload.get("role", "")), str(payload["csrf"])
        )
    except (jwt.PyJWTError, ValueError, KeyError) as error:
        raise InvalidToken(type(error).__name__) from error
