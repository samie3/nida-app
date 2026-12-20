"""Two-way sync endpoints (app/sync/engine.py).

Peer-facing (through the web app's /api proxy, header `X-Sync-Token` = SYNC_TOKEN; 404 when sync is off):
  POST /sync/hello     who are you (schema version, key fingerprint, companies); marks the peer as seen
  POST /sync/changes   rows + tombstones after a cursor
  POST /sync/apply     upsert rows + apply tombstones (last write wins)
Service-to-service (jobs worker, X-Internal-Token):
  POST /internal/sync/run     the PC copy runs one exchange with SYNC_PEER_URL
  GET  /internal/sync/leader  should this copy run its timed jobs now (standby copies step aside)
  GET  /internal/sync/status  last result, last error, when the peer was last seen
"""

import hmac
import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine
from app.routers.internal import Internal
from app.sync import engine as se
from app.sync import runner

log = logging.getLogger("nida.sync")
router = APIRouter(tags=["sync"], include_in_schema=False)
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
