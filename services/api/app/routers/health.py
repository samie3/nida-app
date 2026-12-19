"""Liveness/readiness checks used by Docker, CI and the web health page."""

import redis
from fastapi import APIRouter
from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    """Cheap liveness probe: the process is up."""
    return {"status": "ok", "service": "api"}


@router.get("/health/ready")
def ready() -> dict:
    """Readiness: can we reach Postgres (with pgvector) and Redis?"""
    checks: dict[str, str] = {}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
            has_vector = conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first()
            checks["database"] = "ok"
            checks["pgvector"] = "ok" if has_vector else "missing"
    except Exception as exc:  # noqa: BLE001 - report any failure as "down"
        checks["database"] = f"down: {type(exc).__name__}"
    try:
        redis.Redis.from_url(get_settings().redis_url, socket_timeout=1).ping()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = f"down: {type(exc).__name__}"
    status = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
    return {"status": status, "checks": checks}
