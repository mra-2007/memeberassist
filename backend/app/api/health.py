"""Health and readiness endpoints.

``/api/health`` is cheap and safe to poll (Docker health checks use it).
``/api/health/models`` reports the live AI stack from the registry: which local
models are loaded and how each LLM provider last behaved.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter

from app import __version__
from app.config import Settings, get_settings

router = APIRouter(prefix="/api/health", tags=["health"])

_STARTED_AT = time.time()


@router.get("")
async def health() -> dict[str, Any]:
    """Liveness probe. Reveals no secrets and touches no external service."""
    settings: Settings = get_settings()
    return {
        "status": "ok",
        "app": "memberassist",
        "version": __version__,
        "env": settings.app_env,
        "uptime_seconds": round(time.time() - _STARTED_AT, 1),
        "synthetic_data": True,
    }


@router.get("/config")
async def config_status() -> dict[str, Any]:
    """Which configuration is present. Reports presence only, never values."""
    settings = get_settings()
    return {
        "llm_providers_configured": settings.configured_providers(),
        "cms_marketplace_key_present": bool(settings.cms_marketplace_api_key),
        "database_backend": "sqlite" if settings.is_sqlite else "postgresql",
        "privacy_mode": settings.privacy_mode,
        "plan_scope": {
            "state": settings.plan_state,
            "county_fips": settings.plan_county_fips,
            "year": settings.plan_year,
        },
        "missing_required": settings.missing_required_keys(),
    }


@router.get("/models")
def models_status() -> dict[str, Any]:
    """Live AI-stack status: which models are loaded and how providers last behaved.

    Read from the running process. It makes no provider calls; an admin can ask
    for a real probe of each provider at ``/api/admin/models?probe=true``.
    """
    from app.ai import registry

    return registry.status(probe=False)
