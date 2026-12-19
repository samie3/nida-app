"""Nightly backup of one company's data + call recordings to that company's own Google Drive.

Multi-company rule: a company's backup holds only its own rows (every table filtered by org_id), never
a whole-database dump, because the dump would contain other companies' data. Secrets (password hashes,
encrypted provider keys and Google tokens) are left out: they are useless without the server key and
must never sit in a Drive folder. The full PostgreSQL backup of the server is a platform task
(docs/GOOGLE_SETUP.md, "For developers").

Layout in Drive (created with the `drive.file` scope, so Nida only ever sees its own files):
  Nida backups – <company>/
      data/        backup-<company>-YYYY-MM-DD-HHMM.zip   (manifest.json + one .jsonl per table)
      recordings/  YYYY-MM-DD_<call id>.wav
Retention: files older than `retention_days` are deleted from both folders; recordings older than that
are not uploaded again.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.calls import recordings
from app.config import get_settings
from app.google import oauth
from app.google.client import get_client
from app.models import BackupRun, Base, Call, GoogleConnection, Org

FORMAT = "nida-org-backup"
VERSION = 1
SECRET_COLUMNS = {"password_hash", "encrypted_key"}
MAX_RECORDINGS_PER_RUN = 500


def settings_of(conn: GoogleConnection | None) -> dict:
    s = get_settings()
    base = {
        "enabled": False,
        "hour": s.google_backup_hour,
        "retention_days": s.google_backup_retention_days,
        "include_recordings": True,
    }
    return {**base, **((conn.drive or {}) if conn else {})}


def _jsonable(v):
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, bytes | memoryview):
        return None
    if hasattr(v, "tolist"):  # pgvector embeddings (numpy arrays)
        return v.tolist()
    return v


def export_org(db: Session, org_id: uuid.UUID, path: str) -> tuple[int, dict[str, int]]:
    """Write the company's rows to a zip file. Returns (total rows, rows per table)."""
    counts: dict[str, int] = {}
    total = 0
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        org_table = Base.metadata.tables["orgs"]
        org_row = db.execute(select(org_table).where(org_table.c.id == org_id)).mappings().first()
        zf.writestr(
            "orgs.jsonl", json.dumps({k: _jsonable(v) for k, v in dict(org_row or {}).items()}) + "\n"
        )
        for table in Base.metadata.sorted_tables:
            if "org_id" not in table.c:
                continue
            cols = [
                c for c in table.c if c.name not in SECRET_COLUMNS and not c.name.startswith("encrypted_")
            ]
            n = 0
            with zf.open(f"{table.name}.jsonl", "w") as fh:
                result = db.execute(select(*cols).where(table.c.org_id == org_id)).mappings()
                for row in result:
                    fh.write(
                        (
                            json.dumps({k: _jsonable(v) for k, v in row.items()}, ensure_ascii=False) + "\n"
                        ).encode()
                    )
                    n += 1
            counts[table.name] = n
            total += n
        manifest = {
            "format": FORMAT,
            "version": VERSION,
            "org_id": str(org_id),
            "created_at": clock.now().isoformat(),
            "tables": counts,
            "secrets_excluded": sorted(SECRET_COLUMNS) + ["encrypted_*"],
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
    return total, counts


def _folders(conn: GoogleConnection, org: Org, access: str) -> dict:
    client = get_client()
    d = settings_of(conn)
    root = client.ensure_folder(
        access, f"{get_settings().brand_name} backups – {org.name}"[:200], None, d.get("folder_id")
    )
    data = client.ensure_folder(
        access, "data", root, d.get("data_folder_id") if root == d.get("folder_id") else None
    )
    recs = client.ensure_folder(
        access, "recordings", root, d.get("recordings_folder_id") if root == d.get("folder_id") else None
    )
    return {"folder_id": root, "data_folder_id": data, "recordings_folder_id": recs}


def _older_than(f: dict, cutoff: datetime) -> bool:
    try:
        return datetime.fromisoformat(f["createdTime"].replace("Z", "+00:00")) < cutoff
    except (KeyError, ValueError):
        return False


def run_backup(db: Session, org: Org, trigger: str = "nightly") -> BackupRun:
    """Run one backup now. Always returns the BackupRun row (status ok or error)."""
    run = BackupRun(trigger=trigger, status="running", started_at=clock.now())
    db.add(run)
    db.flush()
    conn = oauth.get_connection(db)
    tmpdir = tempfile.mkdtemp(prefix="nida-backup-")
    try:
        conn, access = oauth.require(db, "drive")
        cfg = settings_of(conn)
        client = get_client()
        folders = _folders(conn, org, access)
        conn.drive = {**(conn.drive or {}), **folders}
        tz = ZoneInfo(org.timezone or "Asia/Riyadh")
        stamp = clock.now().astimezone(tz).strftime("%Y-%m-%d-%H%M")
        name = f"backup-{org.slug}-{stamp}.zip"
        path = os.path.join(tmpdir, name)
        run.rows, _ = export_org(db, org.id, path)
        run.size_bytes = os.path.getsize(path)
        up = client.upload_file(access, name, folders["data_folder_id"], path, "application/zip")
        run.file_name, run.file_id = name, up.get("id", "")

        retention = max(1, int(cfg["retention_days"]))
        cutoff = clock.now() - timedelta(days=retention)
        if cfg.get("include_recordings", True):
            have = {f["name"] for f in client.list_files(access, folders["recordings_folder_id"])}
            calls = db.execute(
                select(Call.id, Call.created_at, Call.recording_path)
                .where(Call.recording_path.is_not(None), Call.created_at >= cutoff)
                .order_by(Call.created_at)
            ).all()
            for call_id, created, rel in calls:
                if run.recordings_uploaded >= MAX_RECORDINGS_PER_RUN:
                    break
                fname = f"{created.astimezone(tz):%Y-%m-%d}_{call_id}.wav"
                full = recordings.path_for(org.id, rel)
                if fname in have or full is None:
                    continue
                client.upload_file(access, fname, folders["recordings_folder_id"], str(full), "audio/wav")
                run.recordings_uploaded += 1

        for folder in (folders["data_folder_id"], folders["recordings_folder_id"]):
            for f in client.list_files(access, folder):
                if f.get("id") != run.file_id and _older_than(f, cutoff):
                    client.delete_file(access, f["id"])
                    run.deleted_old += 1
        run.status = "ok"
        conn.drive = {
            **(conn.drive or {}),
            "last_backup_at": clock.now().isoformat(),
            "last_backup_error": None,
        }
    except oauth.GoogleUnavailable as exc:
        run.status, run.error = "error", exc.code
    except Exception as exc:  # noqa: BLE001 - a failed backup must be recorded, never crash the worker
        run.status, run.error = "error", (getattr(exc, "code", None) or type(exc).__name__)[:500]
        if conn is not None:
            conn.drive = {**(conn.drive or {}), "last_backup_error": run.error}
    finally:
        run.finished_at = clock.now()
        for f in os.listdir(tmpdir):
            os.unlink(os.path.join(tmpdir, f))
        os.rmdir(tmpdir)
    db.flush()
    return run


def is_due(db: Session, org: Org, conn: GoogleConnection, now: datetime | None = None) -> bool:
    """Nightly backup due: switched on, the company's local hour has come, and none ran today."""
    cfg = settings_of(conn)
    if not cfg.get("enabled") or "drive" not in (conn.features or []) or conn.status != "connected":
        return False
    now = now or clock.now()
    tz = ZoneInfo(org.timezone or "Asia/Riyadh")
    local = now.astimezone(tz)
    if local.hour < int(cfg["hour"]):
        return False
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    last = db.execute(
        select(BackupRun.id).where(BackupRun.trigger == "nightly", BackupRun.started_at >= day_start).limit(1)
    ).scalar_one_or_none()
    return last is None
