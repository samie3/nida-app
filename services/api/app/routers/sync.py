"""Two-way sync endpoints (app/sync/engine.py).

Peer-facing (through the web app's /api proxy, header `X-Sync-Token` = SYNC_TOKEN; 404 when sync is off):
  POST /sync/hello     who are you (schema version, key fingerprint, companies); marks the peer as seen
  POST /sync/changes   rows + tombstones after a cursor
  POST /sync/apply     upsert rows + apply tombstones (last write wins)
Service-to-service (jobs worker, X-Internal-Token):
  POST /internal/sync/run     the PC copy runs one exchange with SYNC_PEER_URL
  GET  /internal/sync/leader  should this copy run its timed jobs now (standby copies step aside)
  GET  /internal/sync/status  last result, last error, when the peer was last seen
Owner-facing (platform owner, signed in; the sync card in Console and Settings):
  GET  /platform/sync          status + problems, each with the code the dashboard turns into a fix
  POST /platform/sync/run      "Sync now" (runs in the background; the card polls the status)
"""

import hmac
import logging
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine
from app.deps import TenantContext, require_platform_owner
from app.routers.internal import Internal
from app.sync import engine as se
from app.sync import runner

log = logging.getLogger("nida.sync")
router = APIRouter(tags=["sync"], include_in_schema=False)
owner = APIRouter(prefix="/platform/sync", tags=["sync"])
INBOUND = "inbound"
RUN_LOCK = 0x6E696461_73796E63 & 0x7FFFFFFFFFFFFFFF  # "nidasync"


def require_sync(x_sync_token: str = Header(default="")) -> None:
    expected = get_settings().sync_token
    if not expected:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if len(expected) < 24:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "sync_token_too_short")
    if not hmac.compare_digest(x_sync_token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_sync_token")


Peer = Depends(require_sync)


class HelloIn(BaseModel):
    schema_: str = Field(default="", alias="schema")
    key_fp: str = ""
    orgs: list[str] = []


class ChangesIn(BaseModel):
    cursor: dict = {}
    limit: int = Field(default=1000, ge=1, le=5000)
    include_secrets: bool = False


class ApplyIn(BaseModel):
    rows: dict[str, list[dict]] = {}
    tombstones: list[dict] = []
    include_secrets: bool = False


@router.post("/sync/hello", dependencies=[Peer])
def hello(body: HelloIn) -> dict:
    s = get_settings()
    with get_engine().begin() as conn:
        se.ensure_triggers(conn)
        se.save_state(conn, INBOUND, last_seen_at=datetime.now(UTC))
        me = se.identity(conn, s.encryption_key)
    return {**me, "role": s.sync_role}


@router.post("/sync/changes", dependencies=[Peer])
def changes(body: ChangesIn) -> dict:
    s = get_settings()
    with get_engine().begin() as conn:
        se.save_state(conn, INBOUND, last_seen_at=datetime.now(UTC))
        return se.export_changes(
            conn, body.cursor, min(body.limit, s.sync_page_rows * 5), body.include_secrets
        )


@router.post("/sync/apply", dependencies=[Peer])
def apply(body: ApplyIn) -> dict:
    with get_engine().begin() as conn:
        se.save_state(conn, INBOUND, last_seen_at=datetime.now(UTC))
        stats = se.apply_changes(conn, body.rows, body.tombstones, body.include_secrets)
    return {"ok": True, "stats": stats}


@router.post("/internal/sync/run", dependencies=[Internal])
def run() -> dict:
    s = get_settings()
    if not s.sync_token or not s.sync_peer_url:
        return {"skipped": "sync_not_configured"}
    db = get_engine()
    with db.connect() as lock:  # one run at a time, even if a caller gave up waiting and asked again
        if not lock.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": RUN_LOCK}).scalar():
            return {"skipped": "already_running"}
        try:
            with runner.make_client(s) as client:
                return runner.run_sync(db, s, client)
        except runner.SyncFailed as exc:
            log.warning("sync stopped: %s %s", exc.code, exc.detail)
            runner.record_failure(db, exc.code)
            return {"ok": False, "error": exc.code}
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": RUN_LOCK})
            lock.commit()


def is_leader(now: datetime | None = None) -> dict:
    s = get_settings()
    if s.sync_role != "standby":
        return {"active": True, "role": s.sync_role}
    with get_engine().begin() as conn:
        seen = se.load_state(conn, INBOUND).get("last_seen_at")
    now = now or datetime.now(UTC)
    away = seen is None or now - seen > timedelta(minutes=s.sync_standby_after_minutes)
    return {"active": away, "role": "standby", "primary_seen_at": seen.isoformat() if seen else None}


@router.get("/internal/sync/leader", dependencies=[Internal])
def leader() -> dict:
    return is_leader()


@router.get("/internal/sync/status", dependencies=[Internal])
def sync_status() -> dict:
    s = get_settings()
    with get_engine().begin() as conn:
        peer = se.load_state(conn, runner.PEER)
        inbound = se.load_state(conn, INBOUND)
    iso = lambda v: v.isoformat() if v else None  # noqa: E731
    return {
        "enabled": bool(s.sync_token),
        "role": s.sync_role,
        "peer_configured": bool(s.sync_peer_url),
        "last_ok_at": iso(peer.get("last_ok_at")),
        "last_error": peer.get("last_error") or "",
        "last_result": peer.get("last_result") or {},
        "peer_last_seen_at": iso(inbound.get("last_seen_at")),
    }


# ----------------------------------------------------------------------------- owner (dashboard card)
ERROR_COUNTS = ("errors", "conflicts", "missing_parent")


def _probe_online(url: str) -> bool | None:
    """Is the online copy answering right now? None when there is no online copy to check."""
    if not url:
        return None
    try:
        r = httpx.get(url.rstrip("/") + "/ar/health", timeout=4.0, follow_redirects=True)
        return r.status_code < 500
    except httpx.HTTPError:
        return False


def owner_status(probe: bool = True, now: datetime | None = None) -> dict:
    s = get_settings()
    base = sync_status()
    now = now or datetime.now(UTC)
    result = base["last_result"] or {}
    pulled, pushed = result.get("pulled") or {}, result.get("pushed") or {}
    standby = s.sync_role == "standby"
    problems: list[dict] = []
    if not s.sync_token:
        problems.append({"code": "sync_off"})
    elif not standby and not s.sync_peer_url:
        problems.append({"code": "no_peer"})
    if base["last_error"]:
        problems.append({"code": base["last_error"], "at": result.get("failed_at")})
    for side, stats in (("pull", pulled), ("push", pushed)):
        n = sum(int(stats.get(k) or 0) for k in ERROR_COUNTS)
        if n and not base["last_error"]:
            problems.append({"code": f"rows_{side}", "count": n})
    if standby and s.sync_token:
        seen = base["peer_last_seen_at"]
        quiet = seen is None or now - datetime.fromisoformat(seen) > timedelta(
            minutes=s.sync_standby_after_minutes
        )
        if quiet:
            problems.append({"code": "pc_quiet", "at": seen})
    online_url = (s.online_url or s.sync_peer_url).strip().rstrip("/") if not standby else ""
    online_up = _probe_online(online_url) if probe and online_url else None
    if online_up is False and not base["last_error"]:
        problems.append({"code": "online_asleep"})
    render_env = f"https://dashboard.render.com/web/{s.render_service_id}/env" if s.render_service_id else ""
    return {
        **base,
        "pulled": {k: int(pulled.get(k) or 0) for k in ("applied", "deleted", *ERROR_COUNTS)},
        "pushed": {k: int(pushed.get(k) or 0) for k in ("applied", "deleted", *ERROR_COUNTS)},
        "seconds": result.get("seconds"),
        "online_url": online_url,
        "online_up": online_up,
        "render_env_url": render_env or ("https://dashboard.render.com" if online_url else ""),
        "can_run": bool(s.sync_token and s.sync_peer_url and not standby),
        "problems": problems,
    }


@owner.get("")
def owner_sync_status(_: TenantContext = Depends(require_platform_owner)) -> dict:
    return owner_status()


@owner.post("/run", status_code=status.HTTP_202_ACCEPTED)
def owner_sync_run(bg: BackgroundTasks, _: TenantContext = Depends(require_platform_owner)) -> dict:
    s = get_settings()
    if s.sync_role == "standby":
        raise HTTPException(status.HTTP_409_CONFLICT, "sync_runs_on_pc")
    if not s.sync_token or not s.sync_peer_url:
        raise HTTPException(status.HTTP_409_CONFLICT, "sync_not_configured")
    bg.add_task(run)
    return {"started": True}
