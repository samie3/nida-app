"""Read-only Telegram bot alerts & HMAC-SHA256 signed webhooks with retry queue.

HARD SAFETY RULES:
- Default OFF (telegram.enabled=false, webhooks.enabled=false).
- NEVER opens COM12 or any serial port! Only reads event logs / receives
  internal hook events from the calling system.
- NEVER returns raw bot tokens or webhook signing secrets in public API output.
- Never fires external network requests unless explicitly enabled & dispatched.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Any

from app.net_guard import UnsafeURL, is_public_url, safe_urlopen

_LOCK = threading.RLock()

SUPPORTED_EVENTS = (
    "incoming_sms",
    "missed_call",
    "call_completed",
    "human_transfer_requested",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def mask_secret(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return s[:4] + "*" * (len(s) - 8) + s[-4:]


def sign_payload(body_bytes: bytes, secret: str, timestamp: int | None = None) -> tuple[str, str]:
    """Compute X-EC25-Timestamp and X-EC25-Signature (sha256=<hex>)."""
    ts = str(int(timestamp if timestamp is not None else time.time()))
    signed_input = f"{ts}.".encode() + body_bytes
    digest = hmac.new(str(secret or "").encode("utf-8"), signed_input, hashlib.sha256).hexdigest()
    return ts, f"sha256={digest}"


def verify_signature(body_bytes: bytes, secret: str, timestamp: str, signature_header: str) -> bool:
    """Constant-time verification of X-EC25-Signature."""
    if not secret or not timestamp or not signature_header:
        return False
    _, expected = sign_payload(body_bytes, secret, timestamp=int(timestamp))
    return hmac.compare_digest(expected, str(signature_header).strip())


def format_telegram_message(event_type: str, payload: dict[str, Any]) -> str:
    titles = {
        "incoming_sms": "📩 رسالة SMS واردة",
        "missed_call": "📵 مكالمة فائتة",
        "call_completed": "✅ مكالمة مكتملة",
        "human_transfer_requested": "🤝 طلب تحويل لخدمة العملاء",
    }
    header = titles.get(event_type, f"🔔 حدث: {event_type}")
    lines = [header]
    for k in (
        "phone",
        "caller_number",
        "target_number",
        "status",
        "duration_sec",
        "summary",
        "message",
    ):
        if payload.get(k) not in (None, ""):
            lines.append(f"• {k}: {payload[k]}")
    lines.append(f"⏰ {_utc_now()}")
    return "\n".join(lines)


class EventAlertsWebhooks:
    """Manages Telegram alert config, HMAC-SHA256 webhooks, and SQLite WAL retry queue."""

    def __init__(self, data_dir: str) -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.settings_path = os.path.join(self.data_dir, "event_alerts_settings.json")
        self.db_path = os.path.join(self.data_dir, "event_alerts.db")
        os.makedirs(self.data_dir, exist_ok=True)
        self._ensure_initialized()
        self._init_db()

    @staticmethod
    def _default_settings() -> dict[str, Any]:
        return {
            "telegram": {
                "enabled": False,
                "bot_token": "",
                "chat_id": "",
                "events": {
                    "incoming_sms": True,
                    "missed_call": True,
                    "call_completed": False,
                    "human_transfer_requested": True,
                },
            },
            "webhooks": {
                "enabled": False,
                "urls": [],
                "signing_secret": "",
                "max_retries": 5,
                "base_backoff_sec": 5,
                "timeout_sec": 6,
                "events": {
                    "incoming_sms": True,
                    "missed_call": True,
                    "call_completed": True,
                    "human_transfer_requested": True,
                },
            },
            "updated_at": _utc_now(),
        }

    def _init_db(self) -> None:
        with _LOCK:
            conn = sqlite3.connect(self.db_path)
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS delivery_queue (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        channel TEXT NOT NULL,
                        target TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        headers_json TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending',
                        attempts INTEGER NOT NULL DEFAULT 0,
                        max_retries INTEGER NOT NULL DEFAULT 5,
                        next_attempt_at REAL NOT NULL,
                        last_error TEXT DEFAULT '',
                        last_status_code INTEGER DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def _write_atomic(self, cfg: dict[str, Any]) -> None:
        cfg["updated_at"] = _utc_now()
        tmp = self.settings_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.settings_path)

    def _ensure_initialized(self) -> None:
        with _LOCK:
            if not os.path.isfile(self.settings_path):
                self._write_atomic(self._default_settings())

    def _load_raw_settings(self) -> dict[str, Any]:
        with _LOCK:
            self._ensure_initialized()
            try:
                with open(self.settings_path, encoding="utf-8") as f:
                    raw = json.load(f)
                base = self._default_settings()
                if isinstance(raw, dict):
                    if isinstance(raw.get("telegram"), dict):
                        tg = dict(base["telegram"])
                        tg.update(raw["telegram"])
                        if isinstance(raw["telegram"].get("events"), dict):
                            ev = dict(base["telegram"]["events"])
                            ev.update(raw["telegram"]["events"])
                            tg["events"] = ev
                        base["telegram"] = tg
                    if isinstance(raw.get("webhooks"), dict):
                        wh = dict(base["webhooks"])
                        wh.update(raw["webhooks"])
                        if isinstance(raw["webhooks"].get("events"), dict):
                            ev = dict(base["webhooks"]["events"])
                            ev.update(raw["webhooks"]["events"])
                            wh["events"] = ev
                        base["webhooks"] = wh
                    if raw.get("updated_at"):
                        base["updated_at"] = raw["updated_at"]
                return base
            except Exception:
                return self._default_settings()

    def get_public_config(self) -> dict[str, Any]:
        """Return safe UI/API config with tokens & secrets masked."""
        cfg = self._load_raw_settings()
        tg = dict(cfg["telegram"])
        raw_token = tg.pop("bot_token", "")
        tg["bot_token_masked"] = mask_secret(raw_token)
        tg["has_bot_token"] = bool(raw_token)

        wh = dict(cfg["webhooks"])
        raw_secret = wh.pop("signing_secret", "")
        wh["signing_secret_masked"] = mask_secret(raw_secret)
        wh["has_signing_secret"] = bool(raw_secret)

        return {
            "telegram": tg,
            "webhooks": wh,
            "queue_stats": self.get_queue_stats(),
            "recent_deliveries": self.list_deliveries(limit=15),
            "updated_at": cfg.get("updated_at"),
        }

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            cfg = self._load_raw_settings()
            if isinstance(payload.get("telegram"), dict):
                tg_in = payload["telegram"]
                tg = cfg["telegram"]
                if "enabled" in tg_in:
                    tg["enabled"] = bool(tg_in["enabled"])
                if "chat_id" in tg_in:
                    tg["chat_id"] = str(tg_in["chat_id"] or "").strip()
                if "bot_token" in tg_in and str(tg_in["bot_token"]).strip():
                    # Ignore masked placeholder echo
                    tok = str(tg_in["bot_token"]).strip()
                    if "****" not in tok:
                        tg["bot_token"] = tok
                if isinstance(tg_in.get("events"), dict):
                    for ev in SUPPORTED_EVENTS:
                        if ev in tg_in["events"]:
                            tg["events"][ev] = bool(tg_in["events"][ev])

            if isinstance(payload.get("webhooks"), dict):
                wh_in = payload["webhooks"]
                wh = cfg["webhooks"]
                if "enabled" in wh_in:
                    wh["enabled"] = bool(wh_in["enabled"])
                if "urls" in wh_in:
                    urls = wh_in["urls"]
                    if isinstance(urls, str):
                        urls = [u.strip() for u in urls.replace("\n", ",").split(",") if u.strip()]
                    # Only http(s) to public addresses (no server-local, private or cloud-metadata targets).
                    clean_urls = [str(u).strip() for u in (urls or []) if is_public_url(str(u).strip())]
                    wh["urls"] = clean_urls
                if "signing_secret" in wh_in and str(wh_in["signing_secret"]).strip():
                    sec = str(wh_in["signing_secret"]).strip()
                    if "****" not in sec:
                        wh["signing_secret"] = sec
                if "max_retries" in wh_in:
                    wh["max_retries"] = max(1, min(10, int(wh_in["max_retries"])))
                if "base_backoff_sec" in wh_in:
                    wh["base_backoff_sec"] = max(1, min(300, int(wh_in["base_backoff_sec"])))
                if isinstance(wh_in.get("events"), dict):
                    for ev in SUPPORTED_EVENTS:
                        if ev in wh_in["events"]:
                            wh["events"][ev] = bool(wh_in["events"][ev])

            self._write_atomic(cfg)
            return self.get_public_config()

    def test_sign(
        self,
        event_type: str = "call_completed",
        sample_payload: dict[str, Any] | None = None,
        secret_override: str = "",
    ) -> dict[str, Any]:
        """Verify HMAC-SHA256 signing & payload formatting without firing external HTTP traffic."""
        cfg = self._load_raw_settings()
        secret = secret_override or cfg["webhooks"].get("signing_secret") or "ec25-demo-signing-secret"
        envelope = {
            "event": event_type,
            "timestamp": _utc_now(),
            "data": sample_payload or {"phone": "+966500000000", "status": "completed", "duration_sec": 42},
        }
        body_bytes = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ts, sig = sign_payload(body_bytes, secret)
        verified = verify_signature(body_bytes, secret, ts, sig)
        return {
            "ok": verified,
            "external_traffic_sent": False,
            "verified": verified,
            "headers": {
                "Content-Type": "application/json",
                "X-EC25-Event": event_type,
                "X-EC25-Timestamp": ts,
                "X-EC25-Signature": sig,
            },
            "payload": envelope,
            "telegram_preview": format_telegram_message(event_type, envelope["data"]),
        }

    def enqueue_event(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Enqueue deliveries for enabled channels matching event_type (does not send if disabled)."""
        cfg = self._load_raw_settings()
        enqueued: list[int] = []
        now = time.time()
        now_iso = _utc_now()

        with _LOCK:
            conn = sqlite3.connect(self.db_path)
            try:
                # Webhooks
                wh = cfg["webhooks"]
                if wh.get("enabled") and wh.get("events", {}).get(event_type, False) and wh.get("urls"):
                    envelope = {"event": event_type, "timestamp": now_iso, "data": data}
                    body_str = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
                    ts, sig = sign_payload(body_str.encode("utf-8"), wh.get("signing_secret", ""))
                    headers = {
                        "Content-Type": "application/json",
                        "X-EC25-Event": event_type,
                        "X-EC25-Timestamp": ts,
                        "X-EC25-Signature": sig,
                    }
                    for url in wh["urls"]:
                        cur = conn.execute(
                            """
                            INSERT INTO delivery_queue
                            (channel, target, event_type, payload_json, headers_json, status, attempts, max_retries, next_attempt_at, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?)
                            """,
                            (
                                "webhook",
                                url,
                                event_type,
                                body_str,
                                json.dumps(headers),
                                int(wh.get("max_retries", 5)),
                                now,
                                now_iso,
                                now_iso,
                            ),
                        )
                        enqueued.append(int(cur.lastrowid))

                # Telegram
                tg = cfg["telegram"]
                if (
                    tg.get("enabled")
                    and tg.get("events", {}).get(event_type, False)
                    and tg.get("bot_token")
                    and tg.get("chat_id")
                ):
                    msg_payload = {
                        "chat_id": tg["chat_id"],
                        "text": format_telegram_message(event_type, data),
                    }
                    cur = conn.execute(
                        """
                        INSERT INTO delivery_queue
                        (channel, target, event_type, payload_json, headers_json, status, attempts, max_retries, next_attempt_at, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, 'pending', 0, 3, ?, ?, ?)
                        """,
                        (
                            "telegram",
                            f"chat:{tg['chat_id']}",
                            event_type,
                            json.dumps(msg_payload, ensure_ascii=False),
                            "{}",
                            now,
                            now_iso,
                            now_iso,
                        ),
                    )
                    enqueued.append(int(cur.lastrowid))

                conn.commit()
            finally:
                conn.close()

        return {"ok": True, "event_type": event_type, "enqueued_ids": enqueued}

    def record_attempt(
        self,
        delivery_id: int,
        success: bool,
        status_code: int = 0,
        error: str = "",
        base_backoff_sec: int | None = None,
    ) -> dict[str, Any]:
        """Update delivery status with exponential backoff or dead-letter transition."""
        cfg = self._load_raw_settings()
        base = int(
            base_backoff_sec if base_backoff_sec is not None else cfg["webhooks"].get("base_backoff_sec", 5)
        )
        now = time.time()
        now_iso = _utc_now()

        with _LOCK:
            conn = sqlite3.connect(self.db_path)
            try:
                row = conn.execute(
                    "SELECT attempts, max_retries FROM delivery_queue WHERE id = ?",
                    (delivery_id,),
                ).fetchone()
                if not row:
                    raise ValueError(f"Delivery id {delivery_id} not found")
                attempts = int(row[0]) + 1
                max_retries = int(row[1])
                if success:
                    status = "delivered"
                    next_at = now
                    backoff = 0
                elif attempts >= max_retries:
                    status = "dead_letter"
                    next_at = now
                    backoff = 0
                else:
                    status = "retry"
                    backoff = base * (2 ** (attempts - 1))
                    next_at = now + backoff

                conn.execute(
                    """
                    UPDATE delivery_queue
                    SET status=?, attempts=?, next_attempt_at=?, last_error=?, last_status_code=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        status,
                        attempts,
                        next_at,
                        error[:300],
                        int(status_code),
                        now_iso,
                        delivery_id,
                    ),
                )
                conn.commit()
                return {
                    "id": delivery_id,
                    "status": status,
                    "attempts": attempts,
                    "max_retries": max_retries,
                    "backoff_sec": backoff,
                    "next_attempt_at": next_at,
                }
            finally:
                conn.close()

    def process_due_deliveries(self, limit: int = 10) -> list[dict[str, Any]]:
        """Attempt delivery of due queued webhooks/Telegram alerts (only runs if items are queued)."""
        cfg = self._load_raw_settings()
        now = time.time()
        results: list[dict[str, Any]] = []

        with _LOCK:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT * FROM delivery_queue
                    WHERE status IN ('pending', 'retry') AND next_attempt_at <= ?
                    ORDER BY id ASC LIMIT ?
                    """,
                    (now, limit),
                ).fetchall()
            finally:
                conn.close()

        for row in rows:
            did = int(row["id"])
            ch = row["channel"]
            body = str(row["payload_json"]).encode("utf-8")
            headers = json.loads(row["headers_json"] or "{}")
            url = row["target"]
            if ch == "telegram":
                tok = cfg["telegram"].get("bot_token", "")
                if not tok:
                    results.append(self.record_attempt(did, False, 0, "Missing Telegram bot token"))
                    continue
                url = f"https://api.telegram.org/bot{tok}/sendMessage"
                headers = {"Content-Type": "application/json"}

            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                # Checked again right before sending (DNS may have changed since the URL was saved).
                with safe_urlopen(req, timeout=float(cfg["webhooks"].get("timeout_sec", 6))) as resp:
                    results.append(self.record_attempt(did, 200 <= resp.status < 300, resp.status, ""))
            except urllib.error.HTTPError as e:
                results.append(self.record_attempt(did, False, e.code, str(e)))
            except UnsafeURL as e:
                results.append(self.record_attempt(did, False, 0, f"blocked_url:{e}"))
            except Exception as e:
                results.append(self.record_attempt(did, False, 0, str(e)))
        return results

    def get_queue_stats(self) -> dict[str, int]:
        stats = {"pending": 0, "retry": 0, "delivered": 0, "dead_letter": 0}
        with _LOCK:
            conn = sqlite3.connect(self.db_path)
            try:
                for st, cnt in conn.execute("SELECT status, COUNT(*) FROM delivery_queue GROUP BY status"):
                    stats[str(st)] = int(cnt)
            finally:
                conn.close()
        return stats

    def list_deliveries(self, limit: int = 20) -> list[dict[str, Any]]:
        with _LOCK:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    "SELECT id, channel, target, event_type, status, attempts, max_retries, last_status_code, last_error, created_at, updated_at "
                    "FROM delivery_queue ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
