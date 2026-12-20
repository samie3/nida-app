"""The PC side of the sync: hello, pull the peer's changes, push ours. Runs from the jobs worker.

The peer is reached through its web address (`SYNC_PEER_URL` + `/api/sync/...`, the web app's API
proxy), with `X-Sync-Token`. Cursors are saved after every page, so a run that is cut short (the PC
sleeps, the internet drops) continues where it stopped.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx
from sqlalchemy.engine import Engine

from app.config import Settings
from app.sync import engine as se

log = logging.getLogger("nida.sync")
PEER = "peer"


class SyncFailed(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def peer_base(url: str) -> str:
    base = url.strip().rstrip("/")
    return base if base.endswith("/api") else base + "/api"


def _post(client: httpx.Client, path: str, body: dict) -> dict:
    try:
        r = client.post(path, json=body)
    except httpx.HTTPError as exc:
        raise SyncFailed("peer_unreachable", type(exc).__name__) from exc
    if r.status_code in (401, 403):
        raise SyncFailed("bad_token")
    if r.status_code == 404:
        raise SyncFailed("peer_sync_off")
    if r.status_code >= 400:
        raise SyncFailed("peer_error", f"http_{r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise SyncFailed("peer_error", "bad_json") from exc


def make_client(s: Settings, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=peer_base(s.sync_peer_url),
        headers={"X-Sync-Token": s.sync_token},
        timeout=s.sync_timeout_seconds,
        transport=transport,
    )


def run_sync(db: Engine, s: Settings, client: httpx.Client) -> dict:
    """One full exchange. Returns a summary; raises SyncFailed with a short code on a hard stop."""
    started = datetime.now(UTC)
    with db.begin() as conn:
        se.ensure_triggers(conn)
        me = se.identity(conn, s.encryption_key)
        state = se.load_state(conn, PEER)
    peer = _post(client, "/sync/hello", me)
    why = se.check_peer(me, peer)
    if why:
        raise SyncFailed(why, f"local={me.get('schema')} peer={peer.get('schema')}")
    secrets = me["key_fp"] == peer.get("key_fp")
    pulled, pushed = se.ApplyStats(), se.ApplyStats()
    pages = {"pull": 0, "push": 0}

    # Pull: the peer's changes into this copy.
    cursor = se.rewind(state.get("pull_cursor") or {}, s.sync_overlap_seconds)
    for _ in range(max(1, s.sync_max_pages)):
        page = _post(
            client, "/sync/changes", {"cursor": cursor, "limit": s.sync_page_rows, "include_secrets": secrets}
        )
        with db.begin() as conn:
            pulled.add(se.apply_changes(conn, page.get("rows") or {}, page.get("tombstones") or [], secrets))
            cursor = page.get("cursor") or cursor
            se.save_state(conn, PEER, pull_cursor=cursor)
        pages["pull"] += 1
        if not page.get("more"):
            break

    # Push: this copy's changes to the peer.
    cursor = se.rewind(state.get("push_cursor") or {}, s.sync_overlap_seconds)
    for _ in range(max(1, s.sync_max_pages)):
        with db.begin() as conn:
            page = se.export_changes(conn, cursor, s.sync_page_rows, include_secrets=secrets)
        if page["rows"] or page["tombstones"]:
            res = _post(
                client,
                "/sync/apply",
                {"rows": page["rows"], "tombstones": page["tombstones"], "include_secrets": secrets},
            )
            pushed.add(res.get("stats") or {})
        cursor = page["cursor"]
        with db.begin() as conn:
            se.save_state(conn, PEER, push_cursor=cursor)
        pages["push"] += 1
        if not page["more"]:
            break

    result = {
        "ok": True,
        "pulled": pulled.as_dict(),
        "pushed": pushed.as_dict(),
        "pages": pages,
        "secrets_synced": secrets,
        "seconds": round((datetime.now(UTC) - started).total_seconds(), 2),
    }
    with db.begin() as conn:
        se.save_state(conn, PEER, last_ok_at=datetime.now(UTC), last_error="", last_result=result)
    return result


def record_failure(db: Engine, code: str) -> None:
    with db.begin() as conn:
        prev = se.load_state(conn, PEER).get("last_result") or {}
        se.save_state(
            conn,
            PEER,
            last_error=code,
            last_result={**prev, "failed_at": datetime.now(UTC).isoformat()},
        )
