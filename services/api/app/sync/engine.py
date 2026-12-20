# ruff: noqa: S608  - table/column names come from the ORM metadata, never from a request; values are bound.
"""Two-way sync between two Nida copies (the PC at home and the online copy).

How it works (docs/DECISIONS.md, "Two-way sync"):
  * Every synced table has a UUID `id` and a change stamp (`updated_at`). A copy exports the rows whose
    (stamp, id) is past a cursor, as JSON made by PostgreSQL itself (`row_to_json`), so every column
    type (JSON, dates, vectors, bytes) round-trips without per-table code.
  * The other copy upserts them by id. Last write wins: a row is only replaced by a newer stamp.
  * Deletes: a trigger writes a tombstone for every deleted row. A tombstone deletes the row on the
    other copy unless that row was changed after the delete, and stops older copies of the row from
    coming back.
  * Rows whose parent is not there yet are retried after the rest of the page; a row that clashes with
    a different row on a unique field (same email on two different users) is skipped and counted.
  * Tables holding encrypted secrets (provider keys, Google tokens) are only synced when both copies
    use the same ENCRYPTION_KEY (compared by fingerprint, never sent).
The PC copy runs the exchange (pull, then push) on a timer; the online copy only answers.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Table, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from app.models import Base

log = logging.getLogger("nida.sync")

TOMBSTONES = "__tombstones__"
NIL = "00000000-0000-0000-0000-000000000000"
EPOCH = "1970-01-01T00:00:00+00:00"
# Never synced: sync bookkeeping, one-time e-mail tokens (security), Alembic's own table.
EXCLUDED = {"sync_tombstones", "sync_state", "email_tokens", "alembic_version"}
# Tables without updated_at use another column as their change stamp.
STAMP_OVERRIDE = {"notification_reads": "read_at"}
TRIGGER = "nida_sync_tombstone"
APPLY_FLAG = "nida.sync_apply"


@dataclass(frozen=True)
class SyncTable:
    name: str
    stamp: str
    columns: tuple[str, ...]
    secret: bool
    order: int


def _stamp_of(t: Table) -> str | None:
    if t.name in STAMP_OVERRIDE:
        return STAMP_OVERRIDE[t.name]
    return "updated_at" if "updated_at" in t.c else None


def synced_tables() -> list[SyncTable]:
    """Every table that syncs, parents before children (foreign-key order)."""
    out: list[SyncTable] = []
    for i, t in enumerate(Base.metadata.sorted_tables):
        stamp = _stamp_of(t)
        if (
            t.name in EXCLUDED
            or stamp is None
            or "id" not in t.c
            or [c.name for c in t.primary_key] != ["id"]
        ):
            continue
        cols = tuple(c.name for c in t.columns)
        secret = any("encrypted" in c or c.endswith("_enc") for c in cols)
        out.append(SyncTable(t.name, stamp, cols, secret, i))
    return out


def table_map() -> dict[str, SyncTable]:
    return {t.name: t for t in synced_tables()}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# ----------------------------------------------------------------------------- triggers


def ensure_triggers(conn: Connection) -> int:
    """Install the delete trigger on every synced table that exists and lacks it. Returns how many."""
    conn.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION {TRIGGER}() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              IF coalesce(current_setting('{APPLY_FLAG}', true), '') = 'on' THEN RETURN OLD; END IF;
              INSERT INTO sync_tombstones (table_name, row_id, deleted_at)
              VALUES (TG_TABLE_NAME, OLD.id, clock_timestamp())
              ON CONFLICT (table_name, row_id) DO UPDATE SET deleted_at = EXCLUDED.deleted_at;
              RETURN OLD;
            END $$;
            """
        )
    )
    existing = {
        r[0] for r in conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))
    }
    have = {
        r[0]
        for r in conn.execute(
            text("SELECT event_object_table FROM information_schema.triggers WHERE trigger_name = :n"),
            {"n": TRIGGER},
        )
    }
    added = 0
    for t in synced_tables():
        if t.name in existing and t.name not in have:
            conn.execute(
                text(
                    f"CREATE TRIGGER {TRIGGER} AFTER DELETE ON {_q(t.name)} "
                    f"FOR EACH ROW EXECUTE FUNCTION {TRIGGER}()"
                )
            )
            added += 1
    return added


# ----------------------------------------------------------------------------- identity


def key_fingerprint(encryption_key: str) -> str:
    """Tells whether two copies share ENCRYPTION_KEY without revealing it."""
    return hashlib.sha256(b"nida-sync-v1:" + (encryption_key or "").encode()).hexdigest()[:16]


def schema_revision(conn: Connection) -> str:
    try:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar() or ""
    except DBAPIError:
        return ""


def org_ids(conn: Connection) -> list[str]:
    return [str(r[0]) for r in conn.execute(text("SELECT id FROM orgs ORDER BY created_at"))]


def check_peer(local: dict, peer: dict) -> str | None:
    """Why two copies must not sync yet, or None. Both dicts come from `identity()`."""
    if local.get("schema") != peer.get("schema"):
        return "schema_mismatch"
    mine, theirs = set(local.get("orgs") or []), set(peer.get("orgs") or [])
    if mine and theirs and not (mine & theirs):
        return "first_copy_needed"
    return None


def identity(conn: Connection, encryption_key: str) -> dict:
    return {
        "schema": schema_revision(conn),
        "key_fp": key_fingerprint(encryption_key),
        "orgs": org_ids(conn),
        "server_time": datetime.now(UTC).isoformat(),
    }


# ----------------------------------------------------------------------------- cursors


def rewind(cursor: dict, seconds: int) -> dict:
    """Start a new run a little before where the last one stopped: a row stamped just before the
    cursor but committed just after it (a slow transaction) is then still picked up. Upserts are
    idempotent, so seeing a row twice is harmless."""
    out = {}
    for name, val in (cursor or {}).items():
        try:
            ts = datetime.fromisoformat(val[0]) - timedelta(seconds=seconds)
        except (TypeError, ValueError, IndexError):
            continue
        out[name] = [ts.isoformat(), NIL]
    return out


# ----------------------------------------------------------------------------- export


def export_changes(conn: Connection, cursor: dict, limit: int = 1000, include_secrets: bool = True) -> dict:
    """Rows and tombstones past `cursor`, at most `limit` in total. `more` = call again."""
    cursor = dict(cursor or {})
    budget = max(1, int(limit))
    rows: dict[str, list[dict]] = {}
    more = False
    for t in synced_tables():
        if t.secret and not include_secrets:
            continue
        if budget <= 0:
            more = True
            break
        ts, rid = (cursor.get(t.name) or [EPOCH, NIL])[:2]
        res = conn.execute(
            text(
                f"SELECT row_to_json(x)::text AS j, x.{_q(t.stamp)} AS s, x.id AS id FROM {_q(t.name)} x "
                f"WHERE (x.{_q(t.stamp)}, x.id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid)) "
                f"ORDER BY x.{_q(t.stamp)}, x.id LIMIT :n"
            ),
            {"ts": ts, "id": rid, "n": budget},
        ).all()
        if not res:
            continue
        rows[t.name] = [json.loads(r.j) for r in res]
        cursor[t.name] = [res[-1].s.isoformat(), str(res[-1].id)]
        budget -= len(res)
        if budget <= 0:
            more = True
    tombstones: list[dict] = []
    if budget > 0:
        ts, rid = (cursor.get(TOMBSTONES) or [EPOCH, NIL])[:2]
        res = conn.execute(
            text(
                "SELECT table_name, row_id, deleted_at FROM sync_tombstones "
                "WHERE (deleted_at, row_id) > (CAST(:ts AS timestamptz), CAST(:id AS uuid)) "
                "ORDER BY deleted_at, row_id LIMIT :n"
            ),
            {"ts": ts, "id": rid, "n": budget},
        ).all()
        tombstones = [
            {"table": r.table_name, "id": str(r.row_id), "deleted_at": r.deleted_at.isoformat()} for r in res
        ]
        if res:
            cursor[TOMBSTONES] = [res[-1].deleted_at.isoformat(), str(res[-1].row_id)]
        if len(res) >= budget:
            more = True
    else:
        more = True
    return {"rows": rows, "tombstones": tombstones, "cursor": cursor, "more": more}


# ----------------------------------------------------------------------------- apply


@dataclass
class ApplyStats:
    applied: int = 0
    unchanged: int = 0
    deleted: int = 0
    conflicts: int = 0
    missing_parent: int = 0
    errors: int = 0
    skipped_tables: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    def add(self, other: dict) -> None:
        for k, v in other.items():
            if isinstance(v, int) and hasattr(self, k):
                setattr(self, k, getattr(self, k) + v)


def _upsert_sql(t: SyncTable) -> str:
    cols = ", ".join(_q(c) for c in t.columns)
    sets = ", ".join(f"{_q(c)} = EXCLUDED.{_q(c)}" for c in t.columns if c != "id")
    stamp = _q(t.stamp)
    return (
        f"INSERT INTO {_q(t.name)} AS cur ({cols}) "
        f"SELECT {cols} FROM json_populate_record(NULL::{_q(t.name)}, CAST(:j AS json)) r "
        f"WHERE NOT EXISTS (SELECT 1 FROM sync_tombstones s WHERE s.table_name = :t "
        f"AND s.row_id = r.id AND s.deleted_at >= r.{stamp}) "
        f"ON CONFLICT (id) DO UPDATE SET {sets} WHERE cur.{stamp} < EXCLUDED.{stamp}"
    )


def _pgcode(exc: DBAPIError) -> str:
    orig = getattr(exc, "orig", None)
    return str(getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None) or "")


def apply_changes(
    conn: Connection, rows: dict[str, list[dict]], tombstones: list[dict], include_secrets: bool = True
) -> dict:
    """Upsert `rows` (last write wins) and apply `tombstones`, inside the caller's transaction."""
    stats = ApplyStats()
    tables = table_map()
    conn.execute(text(f"SELECT set_config('{APPLY_FLAG}', 'on', true)"))  # our deletes are not re-tombstoned

    def upsert(t: SyncTable, row: dict) -> str:
        try:
            with conn.begin_nested():
                n = conn.execute(text(_upsert_sql(t)), {"j": json.dumps(row), "t": t.name}).rowcount
            return "applied" if n else "unchanged"
        except DBAPIError as exc:
            code = _pgcode(exc)
            if code == "23503":
                return "missing_parent"
            if code in ("23505", "23P01"):
                return "conflicts"
            log.warning("sync: %s row %s not applied (%s)", t.name, row.get("id"), code or type(exc).__name__)
            return "errors"

    retry: list[tuple[SyncTable, dict]] = []
    for name in sorted(rows, key=lambda n: tables[n].order if n in tables else 10**6):
        t = tables.get(name)
        if t is None or (t.secret and not include_secrets):
            stats.skipped_tables.append(name)
            continue
        for row in rows[name]:
            if not isinstance(row, dict) or "id" not in row:
                stats.errors += 1
                continue
            res = upsert(t, row)
            if res == "missing_parent":
                retry.append((t, row))
            else:
                setattr(stats, res, getattr(stats, res) + 1)
    for t, row in retry:  # the parent may have come later in the same page
        res = upsert(t, row)
        setattr(stats, res, getattr(stats, res) + 1)

    for tomb in sorted(
        tombstones or [], key=lambda x: -(tables[x["table"]].order if x.get("table") in tables else 0)
    ):
        t = tables.get(tomb.get("table", ""))
        if t is None or (t.secret and not include_secrets):
            continue
        try:
            with conn.begin_nested():
                n = conn.execute(
                    text(
                        f"DELETE FROM {_q(t.name)} WHERE id = CAST(:id AS uuid) "
                        f"AND {_q(t.stamp)} <= CAST(:at AS timestamptz)"
                    ),
                    {"id": tomb["id"], "at": tomb["deleted_at"]},
                ).rowcount
                conn.execute(
                    text(
                        "INSERT INTO sync_tombstones (table_name, row_id, deleted_at) "
                        "VALUES (:t, CAST(:id AS uuid), CAST(:at AS timestamptz)) "
                        "ON CONFLICT (table_name, row_id) DO UPDATE "
                        "SET deleted_at = GREATEST(sync_tombstones.deleted_at, EXCLUDED.deleted_at)"
                    ),
                    {"t": t.name, "id": tomb["id"], "at": tomb["deleted_at"]},
                )
            stats.deleted += n
        except DBAPIError as exc:
            log.warning("sync: delete %s %s failed (%s)", t.name, tomb.get("id"), _pgcode(exc))
            stats.errors += 1
    conn.execute(text(f"SELECT set_config('{APPLY_FLAG}', 'off', true)"))
    return stats.as_dict()


# ----------------------------------------------------------------------------- state


def load_state(conn: Connection, name: str) -> dict:
    r = conn.execute(text("SELECT * FROM sync_state WHERE name = :n"), {"n": name}).mappings().first()
    return (
        dict(r)
        if r
        else {
            "name": name,
            "pull_cursor": {},
            "push_cursor": {},
            "last_ok_at": None,
            "last_seen_at": None,
            "last_error": "",
            "last_result": {},
        }
    )


def save_state(conn: Connection, name: str, **values: Any) -> None:
    conn.execute(text("INSERT INTO sync_state (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"), {"n": name})
    for key, val in values.items():
        if key not in {
            "pull_cursor",
            "push_cursor",
            "last_ok_at",
            "last_seen_at",
            "last_error",
            "last_result",
        }:
            raise ValueError(key)
        if isinstance(val, dict):
            conn.execute(
                text(f"UPDATE sync_state SET {key} = CAST(:v AS jsonb) WHERE name = :n"),
                {"v": json.dumps(val), "n": name},
            )
        else:
            conn.execute(text(f"UPDATE sync_state SET {key} = :v WHERE name = :n"), {"v": val, "n": name})
