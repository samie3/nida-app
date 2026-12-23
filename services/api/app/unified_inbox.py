"""Lightweight, Revenue-Focused Unified Inbox & Auto-CRM Engine.

Pure Python standard library (SQLite WAL + atomic JSON settings with .bak recovery).
Channels: SMS, WhatsApp, Telegram, Email (Gmail App Password / Hostinger SMTP / Gmail OAuth / Custom SMTP),
and Social DMs (Instagram, TikTok, LinkedIn, Facebook, X, Threads, Snapchat, Substack, Pinterest, Reddit, Quora).

Safety defaults:
- auto_reply = False, auto_post = False, auto_message = False, mode = "approve_first"
- auto_fill_crm = True
- Never sends real outbound messages/emails/posts automatically over the network without explicit action.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import smtplib
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

AST_TZ = timezone(timedelta(hours=3))

CHANNEL_GROUPS: dict[str, str] = {
    "sms": "sms",
    "whatsapp": "whatsapp",
    "telegram": "telegram",
    "email": "email",
    "gmail": "email",
    "smtp": "email",
    "instagram": "dm",
    "tiktok": "dm",
    "linkedin": "dm",
    "facebook": "dm",
    "x": "dm",
    "twitter": "dm",
    "threads": "dm",
    "snapchat": "dm",
    "substack": "dm",
    "pinterest": "dm",
    "reddit": "dm",
    "quora": "dm",
    "dm": "dm",
}

DEAL_STAGES = ("New", "Qualified", "Quoted", "Booked", "Won")
STAGE_ORDER = {s: i for i, s in enumerate(DEAL_STAGES)}

EMAIL_PRESETS: dict[str, dict[str, Any]] = {
    "gmail_app_password": {
        "id": "gmail_app_password",
        "label": "Gmail (App Password)",
        "label_ar": "جيميل (كلمة مرور التطبيق)",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465,
        "smtp_alt_port": 587,
        "use_ssl": True,
        "use_starttls": False,
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "auth_type": "app_password",
        "help": "Use a 16-char Google App Password (myaccount.google.com/apppasswords).",
    },
    "hostinger_smtp": {
        "id": "hostinger_smtp",
        "label": "Hostinger SMTP",
        "label_ar": "هوستنجر SMTP",
        "smtp_host": "smtp.hostinger.com",
        "smtp_port": 465,
        "smtp_alt_port": 587,
        "use_ssl": True,
        "use_starttls": False,
        "imap_host": "imap.hostinger.com",
        "imap_port": 993,
        "auth_type": "password",
        "help": "Use your full Hostinger mailbox email and password.",
    },
    "gmail_oauth": {
        "id": "gmail_oauth",
        "label": "Gmail (OAuth)",
        "label_ar": "جيميل (OAuth)",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_alt_port": 465,
        "use_ssl": False,
        "use_starttls": True,
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "auth_type": "oauth",
        "help": "Connect via Google OAuth token without saving a password.",
    },
    "custom_smtp": {
        "id": "custom_smtp",
        "label": "Custom SMTP",
        "label_ar": "SMTP مخصص",
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_alt_port": 465,
        "use_ssl": False,
        "use_starttls": True,
        "imap_host": "",
        "imap_port": 993,
        "auth_type": "password",
        "help": "Enter any SMTP server, port, username, and password.",
    },
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "auto_reply": False,
    "auto_post": False,
    "auto_message": False,
    "auto_fill_crm": True,
    "mode": "approve_first",  # "approve_first" | "auto_send"
    "daily_reply_cap": 20,
    "daily_post_cap": 5,
    "daily_message_cap": 10,
    "default_followup_days": 3,
    "use_llm_replies": True,
    "channels": {
        "sms": True,
        "whatsapp": True,
        "telegram": True,
        "email": True,
        "dm": True,
    },
    "email_config": {
        "preset": "gmail_app_password",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465,
        "use_ssl": True,
        "use_starttls": False,
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "username": "",
        "password": "",
        "from_name": "",  # empty = the company's own name
        "oauth_connected": False,
    },
    "kb": {
        "business_name": "",  # empty = the company's own name from its workspace profile
        "domain": "",  # empty = the company's own website
        "offer_ar": "",  # empty = the company's own products/services (app/addon_brand.py)
        "offer_en": "",
        "tone": "friendly_saudi_human",
    },
}

_INTENT_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "not_interested",
        (
            "غير مهتم",
            "لا شكرا",
            "لا شكراً",
            "ما احتاج",
            "ما أحتاج",
            "توقف",
            "الغاء",
            "إلغاء",
            "not interested",
            "no thanks",
            "unsubscribe",
            "stop messaging",
            "remove me",
        ),
    ),
    (
        "ready_to_pay",
        (
            "جاهز للدفع",
            "ابغى ادفع",
            "أبغى أدفع",
            "حول",
            "تحويل",
            "فاتورة",
            "رابط الدفع",
            "نبدا",
            "نبدأ",
            "ابدا",
            "أبدأ",
            "موافق",
            "توكلنا على الله",
            "احجز",
            "أحجز",
            "ready to pay",
            "send invoice",
            "payment link",
            "let's start",
            "lets start",
            "sign me up",
            "i'll pay",
            "ill pay",
        ),
    ),
    (
        "callback",
        (
            "اتصل",
            "كلمني",
            "دق علي",
            "اتصال",
            "مكالمة",
            "تواصل معي",
            "بكرة",
            "بكرا",
            "غدا",
            "غداً",
            "بعد الظهر",
            "call me",
            "call back",
            "callback",
            "ring me",
            "talk later",
            "tomorrow",
        ),
    ),
    (
        "price_inquiry",
        (
            "كم السعر",
            "بكم",
            "الاسعار",
            "الأسعار",
            "الباقات",
            "عرض سعر",
            "سعر",
            "تكلفة",
            "التكلفة",
            "price",
            "pricing",
            "cost",
            "quote",
            "quotation",
            "how much",
            "package",
            "packages",
            "rate",
        ),
    ),
    (
        "interested",
        (
            "مهتم",
            "حلو",
            "جميل",
            "ممتاز",
            "ابغى تفاصيل",
            "أبغى تفاصيل",
            "تفاصيل",
            "تجربة",
            "interested",
            "details",
            "trial",
            "tell me more",
            "sounds good",
            "info",
        ),
    ),
]

_PHONE_RE = re.compile(r"(?:\+?966|00966|0)?5\d{8}|\+\d{8,15}")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_HANDLE_RE = re.compile(r"(?<!\w)@([A-Za-z0-9_.]{2,32})")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")


def _now_ast() -> datetime:
    return datetime.now(AST_TZ)


def _iso_now() -> str:
    return _now_ast().isoformat(timespec="seconds")


def _today_ast() -> str:
    return _now_ast().strftime("%Y-%m-%d")


def _norm_channel(ch: str) -> tuple[str, str]:
    c = (ch or "dm").strip().lower()
    if c in ("mail", "e-mail"):
        c = "email"
    grp = CHANNEL_GROUPS.get(c, "dm")
    return c, grp


def _detect_arabic(text: str) -> bool:
    return bool(_ARABIC_RE.search(text or ""))


def _extract_contacts(
    text: str, sender: str = "", phone: str = "", email: str = "", handle: str = ""
) -> dict[str, str]:
    blob = f"{sender} {text}"
    found_phone = (phone or "").strip()
    if not found_phone:
        m = _PHONE_RE.search(blob)
        if m:
            found_phone = m.group(0)
    if found_phone:
        raw = re.sub(r"\s+", "", found_phone)
        if raw.startswith("05") and len(raw) == 10:
            raw = "+966" + raw[1:]
        elif raw.startswith("5") and len(raw) == 9:
            raw = "+966" + raw
        elif raw.startswith("00966"):
            raw = "+" + raw[2:]
        found_phone = raw
    found_email = (email or "").strip()
    if not found_email:
        m = _EMAIL_RE.search(blob)
        if m:
            found_email = m.group(0).lower()
    found_handle = (handle or "").strip()
    if not found_handle:
        m = _HANDLE_RE.search(blob)
        if m:
            found_handle = "@" + m.group(1)
    return {"phone": found_phone, "email": found_email, "handle": found_handle}


def detect_intent(text: str, interest_keywords: list[str] | None = None) -> str:
    """Intent of a message. `interest_keywords` (the company's own product words) also count as interest."""
    low = (text or "").lower().strip()
    if not low:
        return "general"
    for intent, keywords in _INTENT_RULES:
        for kw in keywords:
            if kw in low:
                return intent
    for kw in interest_keywords or ():
        k = str(kw or "").lower().strip()
        if len(k) >= 3 and k in low:
            return "interested"
    return "general"


def _company_keywords() -> list[str]:
    try:
        from app.addon_brand import safe_kit

        return list(safe_kit().get("keywords") or [])
    except Exception:
        return []


def _load_lead_scorer():
    for mod_name in (
        ".lead_scorer",
        "lead_scorer",
        "app.lead_scorer",
        "sales_connector.lead_scorer",
    ):
        try:
            if mod_name.startswith("."):
                pkg = __package__
                if not pkg:
                    continue
                mod = importlib.import_module(mod_name, package=pkg)
            else:
                mod = importlib.import_module(mod_name)
            if hasattr(mod, "score_lead"):
                return mod
        except Exception:
            continue
    return None


def _score_contact(
    contact_name: str, text: str, phone: str, email: str, channel: str, intent: str, data_dir: Path
) -> tuple[int, str]:
    scorer = _load_lead_scorer()
    if scorer is not None:
        try:
            kb = scorer.load_kb(data_dir) if hasattr(scorer, "load_kb") else None
            res = scorer.score_lead(
                {
                    "name": contact_name,
                    "bio": text,
                    "notes": f"{text} {intent}",
                    "phone": phone,
                    "email": email,
                    "source": channel,
                },
                kb=kb,
            )
            sc = int(res.get("score", 50))
            if intent == "ready_to_pay":
                sc = max(sc, 88)
            elif intent == "price_inquiry":
                sc = max(sc, 72)
            elif intent == "callback":
                sc = max(sc, 70)
            elif intent == "interested":
                sc = max(sc, 65)
            elif intent == "not_interested":
                sc = min(sc, 15)
            sc = max(0, min(100, sc))
            tier = "hot" if sc >= 75 else ("warm" if sc >= 50 else "cold")
            return sc, tier
        except Exception:
            pass
    # Clean lightweight fallback scorer
    sc = 40
    if phone:
        sc += 15
    if email:
        sc += 10
    if intent == "ready_to_pay":
        sc = max(sc + 35, 90)
    elif intent in ("price_inquiry", "callback"):
        sc += 25
    elif intent == "interested":
        sc += 20
    elif intent == "not_interested":
        sc = 10
    sc = max(0, min(100, sc))
    tier = "hot" if sc >= 75 else ("warm" if sc >= 50 else "cold")
    return sc, tier


def _suggest_stage(current_stage: str, intent: str, score: int) -> str:
    cur = current_stage if current_stage in STAGE_ORDER else "New"
    if intent == "not_interested":
        return cur
    target = cur
    if intent == "ready_to_pay":
        target = "Booked"
    elif intent == "price_inquiry":
        target = "Quoted"
    elif intent in ("interested", "callback") or score >= 60:
        target = "Qualified"
    return target if STAGE_ORDER[target] >= STAGE_ORDER[cur] else cur


def _suggest_followup_days(intent: str, default_days: int = 3) -> int:
    if intent in ("ready_to_pay", "callback", "price_inquiry"):
        return 3
    if intent == "interested":
        return 5 if default_days == 5 else 3
    return 0


def _load_smart_key_detect():
    try:
        from . import smart_key_detect as _skd

        return _skd
    except Exception:
        try:
            import smart_key_detect as _skd

            return _skd
        except Exception:
            return None


def _load_human_kb_tone():
    try:
        from . import human_kb_tone as _hkt

        return _hkt
    except Exception:
        try:
            import human_kb_tone as _hkt

            return _hkt
        except Exception:
            return None


def _collect_llm_keys(data_dir: Path) -> list[tuple[str, str]]:
    """Discover active free/paid LLM keys (Groq, Gemini, OpenRouter) from env or local data dir."""
    keys: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(provider: str, val: str):
        v = (val or "").strip()
        if not v or len(v) < 12 or v in seen:
            return
        seen.add(v)
        keys.append((provider, v))

    for env_name, prov in (
        ("GROQ_API_KEY", "groq"),
        ("GROQ_API_KEYS", "groq"),
        ("GEMINI_API_KEY", "gemini"),
        ("GOOGLE_API_KEY", "gemini"),
        ("OPENROUTER_API_KEY", "openrouter"),
    ):
        raw = os.environ.get(env_name, "")
        for part in re.split(r"[,;\s]+", raw):
            _add(prov, part)

    # Also check sibling settings/keypool files if present
    for fname in ("keypool.json", "keys.json", "settings.json", "config.json"):
        fp = data_dir / fname
        if not fp.exists():
            continue
        try:
            obj = json.loads(fp.read_text(encoding="utf-8"))
            if not isinstance(obj, dict):
                continue
            for k, v in obj.items():
                kl = k.lower()
                prov = (
                    "groq"
                    if "groq" in kl
                    else ("gemini" if "gemini" in kl else ("openrouter" if "openrouter" in kl else ""))
                )
                if not prov:
                    continue
                if isinstance(v, str):
                    _add(prov, v)
                elif isinstance(v, list):
                    for item in v:
                        if isinstance(item, str):
                            _add(prov, item)
                        elif isinstance(item, dict) and item.get("key"):
                            _add(prov, str(item["key"]))
        except Exception:
            pass
    _skd = _load_smart_key_detect()
    if _skd is not None:
        try:
            chat_provs = tuple(p for p, m in _skd.PROVIDER_META.items() if m.get("chat_capable"))
            for p, v in _skd.SmartKeyStore(data_dir).get_rotation_keys(chat_provs):
                _add(p, v)
        except Exception:
            pass
    return keys


def _brand() -> dict[str, str]:
    """The company's own name/website (workspace profile, then brand config); empty outside the API."""
    try:
        from app.addon_brand import current_brand

        return current_brand()
    except Exception:
        return {"name": "", "name_en": "", "website": "", "domain": ""}


def _drop_legacy_kb(cfg: dict[str, Any]) -> dict[str, Any]:
    """Old sample offer text saved as a default reads as empty (= the company's own products)."""
    kb = cfg.get("kb")
    if isinstance(kb, dict):
        try:
            from app.addon_brand import is_legacy_sample
        except Exception:
            return cfg
        for k, v in list(kb.items()):
            if is_legacy_sample(v):
                kb[k] = ""
    return cfg


def _company_kb(kb: dict[str, Any]) -> dict[str, Any]:
    """Inbox KB with empty (or old sample) values filled from the company's own data."""
    out = dict(kb or {})
    try:
        from app.addon_brand import is_legacy_sample, safe_kit

        kit = safe_kit()
    except Exception:
        return out
    for k in ("business_name", "domain", "offer_ar", "offer_en"):
        v = out.get(k)
        if not str(v or "").strip() or is_legacy_sample(v):
            out[k] = {"business_name": kit.get("name"), "domain": kit.get("domain")}.get(k, kit.get(k)) or ""
    out["price_from"] = kit.get("price_from")
    return out


def _brand_ref(kb: dict[str, Any]) -> str:
    b = _brand()
    biz = str(kb.get("business_name") or "").strip() or b["name"]
    dom = str(kb.get("domain") or "").strip() or b["domain"]
    return f"{biz} ({dom})" if biz and dom else (biz or dom)


class UnifiedInboxStore:
    """Lightweight SQLite WAL + atomic JSON settings store for Unified Inbox & Auto-CRM."""

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "unified_inbox.db"
        self.settings_path = self.data_dir / "unified_inbox_settings.json"
        self.settings_bak = self.data_dir / "unified_inbox_settings.json.bak"
        self._lock = threading.RLock()
        self._rr_idx = 0
        self._init_db()
        self._ensure_settings()

    @contextmanager
    def _conn(self):
        con = sqlite3.connect(str(self.db_path), timeout=8.0, check_same_thread=False)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.execute("PRAGMA temp_store=MEMORY")
            con.execute("PRAGMA cache_size=-4000")
            with con:
                yield con
        finally:
            con.close()

    def _init_db(self) -> None:
        with self._lock, self._conn() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS threads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel TEXT NOT NULL,
                    channel_group TEXT NOT NULL,
                    external_id TEXT DEFAULT '',
                    contact_name TEXT DEFAULT '',
                    handle TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    subject TEXT DEFAULT '',
                    last_message TEXT DEFAULT '',
                    last_direction TEXT DEFAULT 'inbound',
                    unread_count INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'open',
                    intent TEXT DEFAULT 'general',
                    lead_score INTEGER DEFAULT 0,
                    deal_stage TEXT DEFAULT 'New',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_threads_group_upd ON threads(channel_group, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_threads_ext ON threads(channel, external_id);

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id INTEGER NOT NULL,
                    direction TEXT NOT NULL,
                    sender TEXT DEFAULT '',
                    body TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'received',
                    meta_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(thread_id) REFERENCES threads(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id ASC);
                CREATE INDEX IF NOT EXISTS idx_messages_status_day ON messages(status, created_at);

                CREATE TABLE IF NOT EXISTS crm_cards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id INTEGER NOT NULL UNIQUE,
                    contact_name TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    handle TEXT DEFAULT '',
                    channel TEXT DEFAULT '',
                    company TEXT DEFAULT '',
                    intent TEXT DEFAULT 'general',
                    lead_score INTEGER DEFAULT 0,
                    score_tier TEXT DEFAULT 'cold',
                    deal_stage TEXT DEFAULT 'New',
                    next_followup_days INTEGER DEFAULT 0,
                    next_followup_at TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    auto_filled INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(thread_id) REFERENCES threads(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_crm_stage_score ON crm_cards(deal_stage, lead_score DESC);

                CREATE TABLE IF NOT EXISTS post_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    media_url TEXT DEFAULT '',
                    scheduled_at TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending_approval',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_posts_hash ON post_queue(content_hash);
                CREATE INDEX IF NOT EXISTS idx_posts_day ON post_queue(created_at DESC);
                """
            )

    def _deep_merge(self, base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        out = json.loads(json.dumps(base))
        for k, v in (patch or {}).items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = self._deep_merge(out[k], v)
            else:
                out[k] = v
        return out

    def _read_settings_raw(self) -> dict[str, Any]:
        for path in (self.settings_path, self.settings_bak):
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        return _drop_legacy_kb(self._deep_merge(DEFAULT_SETTINGS, data))
                except Exception:
                    continue
        return json.loads(json.dumps(DEFAULT_SETTINGS))

    def _write_settings_atomic(self, data: dict[str, Any]) -> None:
        tmp = self.settings_path.with_suffix(".json.tmp")
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        if self.settings_path.exists():
            try:
                self.settings_bak.write_text(self.settings_path.read_text(encoding="utf-8"), encoding="utf-8")
            except Exception:
                pass
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.settings_path)

    def _ensure_settings(self) -> None:
        with self._lock:
            if not self.settings_path.exists():
                self._write_settings_atomic(json.loads(json.dumps(DEFAULT_SETTINGS)))

    def get_settings(self, include_secret: bool = False) -> dict[str, Any]:
        with self._lock:
            cfg = self._read_settings_raw()
        if not include_secret:
            ec = cfg.get("email_config", {})
            pw = ec.get("password", "")
            ec["password_set"] = bool(pw)
            ec["password_masked"] = "••••••••" if pw else ""
            ec["password"] = ""
            cfg["email_presets"] = EMAIL_PRESETS
        return cfg

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = self._read_settings_raw()
            p = dict(patch or {})
            # Preserve existing email password if patch omits or sends blank/masked
            if isinstance(p.get("email_config"), dict):
                ec_patch = dict(p["email_config"])
                preset_id = ec_patch.get("preset")
                if preset_id in EMAIL_PRESETS and preset_id != "custom_smtp":
                    pr = EMAIL_PRESETS[preset_id]
                    ec_patch.setdefault("smtp_host", pr["smtp_host"])
                    ec_patch.setdefault("smtp_port", pr["smtp_port"])
                    ec_patch.setdefault("use_ssl", pr["use_ssl"])
                    ec_patch.setdefault("use_starttls", pr["use_starttls"])
                    ec_patch.setdefault("imap_host", pr["imap_host"])
                    ec_patch.setdefault("imap_port", pr["imap_port"])
                pw_in = ec_patch.get("password", None)
                if pw_in in (None, "", "••••••••"):
                    ec_patch["password"] = cur.get("email_config", {}).get("password", "")
                ec_patch.pop("password_set", None)
                ec_patch.pop("password_masked", None)
                p["email_config"] = ec_patch
            p.pop("email_presets", None)
            if "mode" in p and p["mode"] not in ("approve_first", "auto_send"):
                p["mode"] = "approve_first"
            for cap_key in ("daily_reply_cap", "daily_post_cap", "daily_message_cap"):
                if cap_key in p:
                    try:
                        p[cap_key] = max(1, min(500, int(p[cap_key])))
                    except Exception:
                        p.pop(cap_key, None)
            merged = self._deep_merge(cur, p)
            self._write_settings_atomic(merged)
        return self.get_settings(include_secret=False)

    # ------------------------------------------------------------------ Email Preset Connection Test (non-sending)
    def test_email_connection(self, override: dict[str, Any] | None = None) -> dict[str, Any]:
        """Safe non-sending SMTP connectivity & auth check (never sends any email)."""
        cfg = self.get_settings(include_secret=True)
        ec = dict(cfg.get("email_config") or {})
        if isinstance(override, dict):
            for k, v in override.items():
                if k == "password" and v in (None, "", "••••••••"):
                    continue
                ec[k] = v
            preset_id = ec.get("preset")
            if preset_id in EMAIL_PRESETS and preset_id != "custom_smtp":
                pr = EMAIL_PRESETS[preset_id]
                if not override.get("smtp_host"):
                    ec["smtp_host"] = pr["smtp_host"]
                if not override.get("smtp_port"):
                    ec["smtp_port"] = pr["smtp_port"]
                ec["use_ssl"] = pr["use_ssl"]
                ec["use_starttls"] = pr["use_starttls"]

        host = str(ec.get("smtp_host") or "").strip()
        port = int(ec.get("smtp_port") or 465)
        username = str(ec.get("username") or "").strip()
        password = str(ec.get("password") or "").strip()
        preset = str(ec.get("preset") or "custom_smtp")

        if not host:
            return {
                "ok": False,
                "preset": preset,
                "error": "missing_smtp_host",
                "message": "Enter SMTP host first.",
            }
        if preset == "gmail_oauth":
            return {
                "ok": bool(ec.get("oauth_connected")),
                "preset": preset,
                "host": host,
                "port": port,
                "message": "Gmail OAuth ready."
                if ec.get("oauth_connected")
                else "Connect Gmail OAuth to activate.",
            }

        t0 = time.monotonic()
        try:
            ctx = ssl.create_default_context()
            if ec.get("use_ssl") or port == 465:
                server = smtplib.SMTP_SSL(host, port, timeout=6, context=ctx)
            else:
                server = smtplib.SMTP(host, port, timeout=6)
                server.ehlo()
                if ec.get("use_starttls") or port == 587:
                    server.starttls(context=ctx)
                    server.ehlo()
            auth_tested = False
            if username and password:
                server.login(username, password)
                auth_tested = True
            server.quit()
            ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": True,
                "preset": preset,
                "host": host,
                "port": port,
                "auth_tested": auth_tested,
                "latency_ms": ms,
                "message": f"Connected & authenticated ({ms}ms)"
                if auth_tested
                else f"SMTP reachable ({ms}ms) — add credentials to verify login.",
            }
        except smtplib.SMTPAuthenticationError:
            return {
                "ok": False,
                "preset": preset,
                "host": host,
                "port": port,
                "error": "auth_failed",
                "message": "Login rejected — check email & App Password.",
            }
        except (TimeoutError, OSError, smtplib.SMTPException) as e:
            return {
                "ok": False,
                "preset": preset,
                "host": host,
                "port": port,
                "error": "connect_failed",
                "message": str(e)[:180],
            }

    # ------------------------------------------------------------------ Daily Cap Counters
    def _count_today(self, con: sqlite3.Connection, table: str, statuses: tuple[str, ...]) -> int:
        day = _today_ast()
        q_marks = ",".join("?" for _ in statuses)
        row = con.execute(
            f"SELECT COUNT(*) AS c FROM {table} WHERE status IN ({q_marks}) AND substr(created_at,1,10)=?",
            (*statuses, day),
        ).fetchone()
        return int(row["c"]) if row else 0

    # ------------------------------------------------------------------ Clever Dynamic Human Reply Generator
    def _call_llm(self, prompt: str, system_prompt: str) -> str | None:
        keys = _collect_llm_keys(self.data_dir)
        if not keys:
            return None
        n = len(keys)
        _skd = _load_smart_key_detect()
        for attempt in range(min(n, 5)):
            prov, key = keys[(self._rr_idx + attempt) % n]
            try:
                if _skd is not None:
                    txt = _skd.call_provider_chat(
                        prov,
                        key,
                        prompt,
                        system_prompt,
                        temperature=0.65,
                        max_tokens=160,
                        timeout=6.0,
                    )
                    if txt:
                        self._rr_idx = (self._rr_idx + attempt + 1) % n
                        return txt
                    continue
                if prov == "groq":
                    req_body = json.dumps(
                        {
                            "model": "llama-3.3-70b-versatile",
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": prompt},
                            ],
                            "temperature": 0.65,
                            "max_tokens": 160,
                        }
                    ).encode("utf-8")
                    req = urllib.request.Request(
                        "https://api.groq.com/openai/v1/chat/completions",
                        data=req_body,
                        headers={
                            "Authorization": f"Bearer {key}",
                            "Content-Type": "application/json",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        obj = json.loads(resp.read().decode("utf-8"))
                        txt = obj["choices"][0]["message"]["content"].strip()
                        if txt:
                            self._rr_idx = (self._rr_idx + attempt + 1) % n
                            return txt
                elif prov == "openrouter":
                    req_body = json.dumps(
                        {
                            "model": "meta-llama/llama-3.3-70b-instruct:free",
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": prompt},
                            ],
                            "temperature": 0.65,
                            "max_tokens": 160,
                        }
                    ).encode("utf-8")
                    req = urllib.request.Request(
                        "https://openrouter.ai/api/v1/chat/completions",
                        data=req_body,
                        headers={
                            "Authorization": f"Bearer {key}",
                            "Content-Type": "application/json",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        obj = json.loads(resp.read().decode("utf-8"))
                        txt = obj["choices"][0]["message"]["content"].strip()
                        if txt:
                            self._rr_idx = (self._rr_idx + attempt + 1) % n
                            return txt
                elif prov == "gemini":
                    req_body = json.dumps(
                        {
                            "contents": [{"parts": [{"text": f"{system_prompt}\n\n{prompt}"}]}],
                            "generationConfig": {"temperature": 0.65, "maxOutputTokens": 160},
                        }
                    ).encode("utf-8")
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={key}"
                    req = urllib.request.Request(
                        url, data=req_body, headers={"Content-Type": "application/json"}
                    )
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        obj = json.loads(resp.read().decode("utf-8"))
                        txt = obj["candidates"][0]["content"]["parts"][0]["text"].strip()
                        if txt:
                            self._rr_idx = (self._rr_idx + attempt + 1) % n
                            return txt
            except Exception:
                continue
        return None

    def generate_reply(self, thread_id: int, use_llm: bool | None = None) -> dict[str, Any]:
        cfg = self._read_settings_raw()
        with self._lock, self._conn() as con:
            th = con.execute("SELECT * FROM threads WHERE id=?", (thread_id,)).fetchone()
            if not th:
                return {"ok": False, "error": "thread_not_found"}
            msgs = con.execute(
                "SELECT direction, sender, body FROM messages WHERE thread_id=? ORDER BY id DESC LIMIT 6",
                (thread_id,),
            ).fetchall()

        history = list(reversed([dict(m) for m in msgs]))
        last_body = history[-1]["body"] if history else th["last_message"]
        is_ar = _detect_arabic(last_body)
        intent = th["intent"] or detect_intent(last_body, _company_keywords())
        name = (th["contact_name"] or "").split(" ")[0].strip()
        kb = _company_kb(cfg.get("kb") or DEFAULT_SETTINGS["kb"])

        allow_llm = cfg.get("use_llm_replies", True) if use_llm is None else bool(use_llm)
        if allow_llm:
            sys_p = (
                "You are a warm, sharp Saudi human sales consultant representing "
                f"{_brand_ref(kb)}. "
                f"Offer: {(kb.get('offer_ar') if is_ar else kb.get('offer_en')) or 'the services the company offers'}. "
                "Write a short, natural, non-pushy reply (1-2 sentences max) directly answering the person's message. "
                "Sound like a real helpful person on WhatsApp/DM/SMS, never like a stiff script or automated voicemail. "
                f"Reply in {'natural Saudi Arabic' if is_ar else 'natural friendly English'}."
            )
            conv_lines = "\n".join(f"{m['direction']}: {m['body']}" for m in history)
            prompt = f"Channel: {th['channel']}\nContact: {name or 'Customer'}\nIntent: {intent}\nConversation:\n{conv_lines}\n\nWrite the next human reply only:"
            _hkt = _load_human_kb_tone()
            if _hkt is not None:
                sys_p = _hkt.build_kb_system_prompt(
                    kb, lang="ar" if is_ar else "en", channel=str(th["channel"] or "dm")
                )
            llm_reply = self._call_llm(prompt, sys_p)
            if llm_reply:
                if _hkt is not None:
                    llm_reply = _hkt.normalize_human_tone(
                        llm_reply,
                        lang="ar" if is_ar else "en",
                        channel=str(th["channel"] or "dm"),
                        kb=kb,
                    )
                return {
                    "ok": True,
                    "reply": llm_reply,
                    "source": "llm",
                    "intent": intent,
                    "lang": "ar" if is_ar else "en",
                }

        # Warm, context-aware human fallback (never stiff voicemail), from the company's own data only.
        greet_ar = f"هلا والله {name}، " if name else "هلا والله، "
        greet_en = f"Hi {name}, " if name else "Hi there, "
        biz = str(kb.get("business_name") or "").strip() or _brand()["name"]
        offer_ar = str(kb.get("offer_ar") or "").strip() or "خدمات تناسب احتياجك"
        offer_en = str(kb.get("offer_en") or "").strip() or "services that fit what you need"
        price_from = kb.get("price_from")
        price_txt = ""
        if price_from:
            from app.addon_brand import format_price

            price_txt = format_price(float(price_from))

        if is_ar:
            if intent == "ready_to_pay":
                reply = f"{greet_ar}أبشر، نجهز لك التفاصيل ورابط البدء الآن عشان ننطلق على طول. تحب نرسله هنا ولا على الإيميل؟"
            elif intent == "price_inquiry":
                reply = (
                    f"{greet_ar}أسعارنا تبدأ من {price_txt} ريال وتختلف حسب اللي تحتاجه. وش اللي يناسبك عشان أعطيك السعر بالضبط؟"
                    if price_txt
                    else f"{greet_ar}الأسعار تختلف حسب اللي تحتاجه، وش اللي يناسبك عشان أعطيك السعر بالضبط؟"
                )
            elif intent == "callback":
                reply = f"{greet_ar}أكيد، أي وقت يناسبك اليوم أو بكرة نكلمك فيه بهدوء؟"
            elif intent == "not_interested":
                reply = f"{greet_ar}ولا يهمك أبد، تشرفت بتواصلك وإذا احتجتنا بأي وقت حنا موجودين."
            else:
                where = f" في {biz}" if biz else ""
                reply = f"{greet_ar}تسعدني خدمتك! عندنا{where} {offer_ar}. تحب أرسل لك التفاصيل؟"
        else:
            if intent == "ready_to_pay":
                reply = f"{greet_en}awesome, I'll put the invoice and onboarding details together right now. Want it sent here or by email?"
            elif intent == "price_inquiry":
                reply = (
                    f"{greet_en}prices start from {price_txt} SAR and depend on what you need. What are you looking for, so I can give you the exact price?"
                    if price_txt
                    else f"{greet_en}pricing depends on what you need. What are you looking for, so I can give you the exact price?"
                )
            elif intent == "callback":
                reply = f"{greet_en}of course, what time works best for a quick 5-minute call?"
            elif intent == "not_interested":
                reply = f"{greet_en}no worries at all, thanks for letting me know, and feel free to reach out anytime."
            else:
                where = f"At {biz} we" if biz else "We"
                reply = f"{greet_en}happy to help! {where} offer {offer_en}. Want me to send you the details?"

        _hkt = _load_human_kb_tone()
        if _hkt is not None:
            reply = _hkt.normalize_human_tone(
                reply, lang="ar" if is_ar else "en", channel=str(th["channel"] or "dm"), kb=kb
            )
        return {
            "ok": True,
            "reply": reply,
            "source": "human_fallback",
            "intent": intent,
            "lang": "ar" if is_ar else "en",
        }

    # ------------------------------------------------------------------ Multi-Channel Ingest + Auto-CRM + Auto-Reply
    def ingest_message(
        self,
        *,
        channel: str,
        body: str,
        contact_name: str = "",
        sender: str = "",
        phone: str = "",
        email: str = "",
        handle: str = "",
        subject: str = "",
        external_id: str = "",
        direction: str = "inbound",
        company: str = "",
        use_llm: bool | None = None,
    ) -> dict[str, Any]:
        text = (body or "").strip()
        if not text:
            return {"ok": False, "error": "empty_body"}

        ch, grp = _norm_channel(channel)
        extracted = _extract_contacts(text, sender=sender, phone=phone, email=email, handle=handle)
        eff_phone = extracted["phone"]
        eff_email = extracted["email"]
        eff_handle = extracted["handle"]
        eff_name = (contact_name or sender or eff_handle or eff_phone or eff_email or "Lead").strip()
        ext_id = (external_id or eff_phone or eff_email or eff_handle or eff_name).strip().lower()
        intent = detect_intent(text, _company_keywords()) if direction == "inbound" else "general"
        score, tier = _score_contact(eff_name, text, eff_phone, eff_email, ch, intent, self.data_dir)
        now = _iso_now()
        cfg = self._read_settings_raw()

        with self._lock, self._conn() as con:
            row = con.execute(
                "SELECT * FROM threads WHERE channel=? AND external_id=? LIMIT 1",
                (ch, ext_id),
            ).fetchone()
            if row:
                thread_id = int(row["id"])
                new_unread = int(row["unread_count"]) + (1 if direction == "inbound" else 0)
                new_intent = intent if intent != "general" else row["intent"]
                new_score = max(int(row["lead_score"]), score) if intent != "not_interested" else score
                new_stage = _suggest_stage(row["deal_stage"], new_intent, new_score)
                con.execute(
                    """
                    UPDATE threads
                    SET contact_name=COALESCE(NULLIF(?, ''), contact_name),
                        handle=COALESCE(NULLIF(?, ''), handle),
                        phone=COALESCE(NULLIF(?, ''), phone),
                        email=COALESCE(NULLIF(?, ''), email),
                        subject=COALESCE(NULLIF(?, ''), subject),
                        last_message=?, last_direction=?, unread_count=?,
                        intent=?, lead_score=?, deal_stage=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        eff_name,
                        eff_handle,
                        eff_phone,
                        eff_email,
                        subject,
                        text[:240],
                        direction,
                        new_unread,
                        new_intent,
                        new_score,
                        new_stage,
                        now,
                        thread_id,
                    ),
                )
            else:
                new_stage = _suggest_stage("New", intent, score)
                cur = con.execute(
                    """
                    INSERT INTO threads (
                        channel, channel_group, external_id, contact_name, handle, phone, email, subject,
                        last_message, last_direction, unread_count, status, intent, lead_score, deal_stage,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)
                    """,
                    (
                        ch,
                        grp,
                        ext_id,
                        eff_name,
                        eff_handle,
                        eff_phone,
                        eff_email,
                        subject,
                        text[:240],
                        direction,
                        1 if direction == "inbound" else 0,
                        intent,
                        score,
                        new_stage,
                        now,
                        now,
                    ),
                )
                thread_id = int(cur.lastrowid)

            msg_cur = con.execute(
                "INSERT INTO messages (thread_id, direction, sender, body, status, meta_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id,
                    direction,
                    sender or eff_name,
                    text,
                    "received" if direction == "inbound" else "sent_local",
                    json.dumps({"channel": ch, "intent": intent}),
                    now,
                ),
            )
            message_id = int(msg_cur.lastrowid)

            crm_card = None
            if cfg.get("auto_fill_crm", True):
                crm_card = self._upsert_crm_card_in_tx(
                    con,
                    thread_id=thread_id,
                    contact_name=eff_name,
                    phone=eff_phone,
                    email=eff_email,
                    handle=eff_handle,
                    channel=ch,
                    company=company,
                    intent=intent,
                    score=score,
                    tier=tier,
                    default_followup_days=int(cfg.get("default_followup_days", 3)),
                    now=now,
                )

        # Toggleable Auto-Reply (safe: respects approve_first & daily_reply_cap; never sends over network)
        auto_reply_result = None
        if direction == "inbound" and cfg.get("auto_reply", False) and intent != "not_interested":
            with self._lock, self._conn() as con:
                used_today = self._count_today(
                    con, "messages", ("pending_approval", "queued", "approved", "sent_local")
                )
            cap = int(cfg.get("daily_reply_cap", 20))
            if used_today < cap:
                gen = self.generate_reply(thread_id, use_llm=use_llm)
                if gen.get("ok"):
                    status = (
                        "pending_approval"
                        if cfg.get("mode", "approve_first") == "approve_first"
                        else "queued"
                    )
                    with self._lock, self._conn() as con:
                        rc = con.execute(
                            "INSERT INTO messages (thread_id, direction, sender, body, status, meta_json, created_at) VALUES (?, 'draft', 'auto_reply', ?, ?, ?, ?)",
                            (
                                thread_id,
                                gen["reply"],
                                status,
                                json.dumps({"source": gen.get("source"), "mode": cfg.get("mode")}),
                                _iso_now(),
                            ),
                        )
                        auto_reply_result = {
                            "message_id": int(rc.lastrowid),
                            "status": status,
                            "body": gen["reply"],
                            "source": gen.get("source"),
                        }
            else:
                auto_reply_result = {
                    "skipped": True,
                    "reason": "daily_reply_cap_reached",
                    "cap": cap,
                }

        return {
            "ok": True,
            "thread_id": thread_id,
            "message_id": message_id,
            "channel": ch,
            "channel_group": grp,
            "intent": intent,
            "lead_score": score,
            "deal_stage": crm_card["deal_stage"] if crm_card else new_stage,
            "crm_card": crm_card,
            "auto_reply": auto_reply_result,
        }

    def _upsert_crm_card_in_tx(
        self,
        con: sqlite3.Connection,
        *,
        thread_id: int,
        contact_name: str,
        phone: str,
        email: str,
        handle: str,
        channel: str,
        company: str,
        intent: str,
        score: int,
        tier: str,
        default_followup_days: int,
        now: str,
    ) -> dict[str, Any]:
        existing = con.execute("SELECT * FROM crm_cards WHERE thread_id=?", (thread_id,)).fetchone()
        fu_days = _suggest_followup_days(intent, default_followup_days)
        fu_at = (_now_ast() + timedelta(days=fu_days)).isoformat(timespec="seconds") if fu_days > 0 else ""

        if existing:
            merged_intent = intent if intent != "general" else existing["intent"]
            merged_score = max(int(existing["lead_score"]), score) if intent != "not_interested" else score
            merged_tier = "hot" if merged_score >= 75 else ("warm" if merged_score >= 50 else "cold")
            stage = _suggest_stage(existing["deal_stage"], merged_intent, merged_score)
            con.execute(
                """
                UPDATE crm_cards
                SET contact_name=COALESCE(NULLIF(?, ''), contact_name),
                    phone=COALESCE(NULLIF(?, ''), phone),
                    email=COALESCE(NULLIF(?, ''), email),
                    handle=COALESCE(NULLIF(?, ''), handle),
                    channel=COALESCE(NULLIF(?, ''), channel),
                    company=COALESCE(NULLIF(?, ''), company),
                    intent=?, lead_score=?, score_tier=?, deal_stage=?,
                    next_followup_days=CASE WHEN ?>0 THEN ? ELSE next_followup_days END,
                    next_followup_at=CASE WHEN ?!='' THEN ? ELSE next_followup_at END,
                    updated_at=?
                WHERE thread_id=?
                """,
                (
                    contact_name,
                    phone,
                    email,
                    handle,
                    channel,
                    company,
                    merged_intent,
                    merged_score,
                    merged_tier,
                    stage,
                    fu_days,
                    fu_days,
                    fu_at,
                    fu_at,
                    now,
                    thread_id,
                ),
            )
        else:
            stage = _suggest_stage("New", intent, score)
            con.execute(
                """
                INSERT INTO crm_cards (
                    thread_id, contact_name, phone, email, handle, channel, company,
                    intent, lead_score, score_tier, deal_stage,
                    next_followup_days, next_followup_at, notes, auto_filled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 1, ?, ?)
                """,
                (
                    thread_id,
                    contact_name,
                    phone,
                    email,
                    handle,
                    channel,
                    company,
                    intent,
                    score,
                    tier,
                    stage,
                    fu_days,
                    fu_at,
                    now,
                    now,
                ),
            )
        row = con.execute("SELECT * FROM crm_cards WHERE thread_id=?", (thread_id,)).fetchone()
        return dict(row)

    # ------------------------------------------------------------------ Threads, Replies & CRM APIs
    def list_threads(self, channel_group: str = "all", q: str = "", limit: int = 50) -> list[dict[str, Any]]:
        grp = (channel_group or "all").strip().lower()
        if grp == "gmail":
            grp = "email"
        sql = "SELECT t.*, c.score_tier, c.next_followup_days, c.next_followup_at FROM threads t LEFT JOIN crm_cards c ON c.thread_id = t.id WHERE 1=1"
        params: list[Any] = []
        if grp and grp != "all":
            sql += " AND t.channel_group = ?"
            params.append(grp)
        if q:
            like = f"%{q.strip()}%"
            sql += " AND (t.contact_name LIKE ? OR t.phone LIKE ? OR t.email LIKE ? OR t.handle LIKE ? OR t.last_message LIKE ?)"
            params.extend([like, like, like, like, like])
        sql += " ORDER BY t.updated_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock, self._conn() as con:
            rows = con.execute(sql, params).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                pend = con.execute(
                    "SELECT COUNT(*) AS c FROM messages WHERE thread_id=? AND status='pending_approval'",
                    (d["id"],),
                ).fetchone()
                d["pending_approvals"] = int(pend["c"]) if pend else 0
                out.append(d)
            return out

    def get_thread_detail(self, thread_id: int) -> dict[str, Any]:
        with self._lock, self._conn() as con:
            th = con.execute("SELECT * FROM threads WHERE id=?", (thread_id,)).fetchone()
            if not th:
                return {"ok": False, "error": "thread_not_found"}
            con.execute("UPDATE threads SET unread_count=0 WHERE id=?", (thread_id,))
            msgs = [
                dict(r)
                for r in con.execute(
                    "SELECT * FROM messages WHERE thread_id=? ORDER BY id ASC", (thread_id,)
                ).fetchall()
            ]
            crm = con.execute("SELECT * FROM crm_cards WHERE thread_id=?", (thread_id,)).fetchone()
            return {
                "ok": True,
                "thread": dict(th),
                "messages": msgs,
                "crm_card": dict(crm) if crm else None,
            }

    def reply_to_thread(
        self,
        *,
        thread_id: int,
        body: str = "",
        approve_message_id: int | None = None,
        dismiss_message_id: int | None = None,
        generate_only: bool = False,
    ) -> dict[str, Any]:
        if generate_only:
            return self.generate_reply(thread_id)
        now = _iso_now()
        with self._lock, self._conn() as con:
            if dismiss_message_id:
                con.execute(
                    "UPDATE messages SET status='dismissed' WHERE id=? AND thread_id=?",
                    (dismiss_message_id, thread_id),
                )
                return {"ok": True, "dismissed": dismiss_message_id}
            if approve_message_id:
                row = con.execute(
                    "SELECT * FROM messages WHERE id=? AND thread_id=?",
                    (approve_message_id, thread_id),
                ).fetchone()
                if not row:
                    return {"ok": False, "error": "message_not_found"}
                final_body = (body or row["body"]).strip()
                con.execute(
                    "UPDATE messages SET direction='outbound', body=?, status='approved' WHERE id=?",
                    (final_body, approve_message_id),
                )
                con.execute(
                    "UPDATE threads SET last_message=?, last_direction='outbound', unread_count=0, updated_at=? WHERE id=?",
                    (final_body[:240], now, thread_id),
                )
                return {
                    "ok": True,
                    "message_id": approve_message_id,
                    "status": "approved",
                    "body": final_body,
                }

            text = (body or "").strip()
            if not text:
                return {"ok": False, "error": "empty_reply"}
            cfg = self._read_settings_raw()
            used = self._count_today(
                con, "messages", ("pending_approval", "queued", "approved", "sent_local")
            )
            cap = int(cfg.get("daily_reply_cap", 20))
            if used >= cap:
                return {"ok": False, "error": "daily_reply_cap_reached", "cap": cap, "used": used}
            status = "pending_approval" if cfg.get("mode", "approve_first") == "approve_first" else "queued"
            cur = con.execute(
                "INSERT INTO messages (thread_id, direction, sender, body, status, meta_json, created_at) VALUES (?, 'outbound', 'agent', ?, ?, '{}', ?)",
                (thread_id, text, status, now),
            )
            con.execute(
                "UPDATE threads SET last_message=?, last_direction='outbound', unread_count=0, updated_at=? WHERE id=?",
                (text[:240], now, thread_id),
            )
            return {"ok": True, "message_id": int(cur.lastrowid), "status": status, "body": text}

    def list_crm_cards(self, stage: str = "all", limit: int = 100) -> list[dict[str, Any]]:
        sql = "SELECT * FROM crm_cards WHERE 1=1"
        params: list[Any] = []
        if stage and stage != "all":
            sql += " AND deal_stage=?"
            params.append(stage)
        sql += " ORDER BY lead_score DESC, updated_at DESC LIMIT ?"
        params.append(max(1, min(300, int(limit))))
        with self._lock, self._conn() as con:
            return [dict(r) for r in con.execute(sql, params).fetchall()]

    def update_crm_card(self, thread_id: int, patch: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "contact_name",
            "phone",
            "email",
            "handle",
            "company",
            "intent",
            "deal_stage",
            "next_followup_days",
            "notes",
        }
        updates = {k: v for k, v in (patch or {}).items() if k in allowed}
        if "deal_stage" in updates and updates["deal_stage"] not in STAGE_ORDER:
            return {"ok": False, "error": "invalid_deal_stage", "allowed": list(DEAL_STAGES)}
        if not updates:
            return {"ok": False, "error": "no_valid_fields"}
        now = _iso_now()
        if "next_followup_days" in updates:
            days = max(0, min(60, int(updates["next_followup_days"] or 0)))
            updates["next_followup_days"] = days
            updates["next_followup_at"] = (
                (_now_ast() + timedelta(days=days)).isoformat(timespec="seconds") if days > 0 else ""
            )
        updates["updated_at"] = now
        set_clause = ", ".join(f"{k}=?" for k in updates)
        with self._lock, self._conn() as con:
            con.execute(
                f"UPDATE crm_cards SET {set_clause} WHERE thread_id=?",
                (*updates.values(), thread_id),
            )
            if "deal_stage" in updates:
                con.execute(
                    "UPDATE threads SET deal_stage=?, updated_at=? WHERE id=?",
                    (updates["deal_stage"], now, thread_id),
                )
            row = con.execute("SELECT * FROM crm_cards WHERE thread_id=?", (thread_id,)).fetchone()
            return {"ok": bool(row), "crm_card": dict(row) if row else None}

    # ------------------------------------------------------------------ Auto-Post Queue (Cap + Duplicate Guard)
    def enqueue_post(
        self, *, platform: str, content: str, media_url: str = "", scheduled_at: str = ""
    ) -> dict[str, Any]:
        text = (content or "").strip()
        if not text:
            return {"ok": False, "error": "empty_content"}
        plat = (platform or "instagram").strip().lower()
        norm = re.sub(r"\s+", " ", text.lower()).strip()
        chash = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        cfg = self._read_settings_raw()
        cap = int(cfg.get("daily_post_cap", 5))
        now = _iso_now()

        with self._lock, self._conn() as con:
            dup = con.execute(
                "SELECT id, platform, status FROM post_queue WHERE content_hash=? AND status!='dismissed' LIMIT 1",
                (chash,),
            ).fetchone()
            if dup:
                return {"ok": False, "error": "duplicate_post", "existing_id": int(dup["id"])}
            used = self._count_today(con, "post_queue", ("pending_approval", "scheduled", "published_local"))
            if used >= cap:
                return {"ok": False, "error": "daily_post_cap_reached", "cap": cap, "used": used}
            status = (
                "pending_approval" if cfg.get("mode", "approve_first") == "approve_first" else "scheduled"
            )
            cur = con.execute(
                "INSERT INTO post_queue (platform, content, content_hash, media_url, scheduled_at, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (plat, text, chash, media_url, scheduled_at or now, status, now, now),
            )
            return {
                "ok": True,
                "post_id": int(cur.lastrowid),
                "platform": plat,
                "status": status,
                "used_today": used + 1,
                "cap": cap,
            }

    def list_posts(self, status: str = "all", limit: int = 50) -> list[dict[str, Any]]:
        sql = "SELECT * FROM post_queue WHERE 1=1"
        params: list[Any] = []
        if status and status != "all":
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock, self._conn() as con:
            return [dict(r) for r in con.execute(sql, params).fetchall()]

    def update_post_status(self, post_id: int, status: str) -> dict[str, Any]:
        if status not in ("pending_approval", "scheduled", "published_local", "dismissed"):
            return {"ok": False, "error": "invalid_status"}
        with self._lock, self._conn() as con:
            con.execute(
                "UPDATE post_queue SET status=?, updated_at=? WHERE id=?",
                (status, _iso_now(), post_id),
            )
            row = con.execute("SELECT * FROM post_queue WHERE id=?", (post_id,)).fetchone()
            return {"ok": bool(row), "post": dict(row) if row else None}

    # ------------------------------------------------------------------ Lightweight Stats
    def get_stats(self) -> dict[str, Any]:
        cfg = self.get_settings(include_secret=False)
        with self._lock, self._conn() as con:
            total_threads = int(con.execute("SELECT COUNT(*) FROM threads").fetchone()[0])
            unread_threads = int(
                con.execute("SELECT COUNT(*) FROM threads WHERE unread_count > 0").fetchone()[0]
            )
            pending_approvals = int(
                con.execute("SELECT COUNT(*) FROM messages WHERE status='pending_approval'").fetchone()[0]
            )
            crm_total = int(con.execute("SELECT COUNT(*) FROM crm_cards").fetchone()[0])
            hot_leads = int(
                con.execute(
                    "SELECT COUNT(*) FROM crm_cards WHERE lead_score >= 70 OR intent IN ('ready_to_pay','interested')"
                ).fetchone()[0]
            )
            ch_rows = con.execute(
                "SELECT channel_group, COUNT(*) AS c FROM threads GROUP BY channel_group"
            ).fetchall()
            st_rows = con.execute(
                "SELECT deal_stage, COUNT(*) AS c FROM crm_cards GROUP BY deal_stage"
            ).fetchall()
            posts_today = self._count_today(
                con, "post_queue", ("pending_approval", "scheduled", "published_local")
            )
            replies_today = self._count_today(
                con, "messages", ("pending_approval", "queued", "approved", "sent_local")
            )
        channel_counts = {k: 0 for k in ("sms", "whatsapp", "telegram", "email", "dm")}
        for r in ch_rows:
            channel_counts[r["channel_group"]] = int(r["c"])
        stage_counts = {s: 0 for s in DEAL_STAGES}
        for r in st_rows:
            stage_counts[r["deal_stage"]] = int(r["c"])
        return {
            "ok": True,
            "total_threads": total_threads,
            "unread_threads": unread_threads,
            "pending_approvals": pending_approvals,
            "crm_cards": crm_total,
            "hot_leads": hot_leads,
            "channel_counts": channel_counts,
            "stage_counts": stage_counts,
            "posts_today": posts_today,
            "daily_post_cap": cfg["daily_post_cap"],
            "replies_today": replies_today,
            "daily_reply_cap": cfg["daily_reply_cap"],
            "mode": cfg["mode"],
            "auto_reply": cfg["auto_reply"],
            "auto_post": cfg["auto_post"],
            "auto_message": cfg["auto_message"],
            "auto_fill_crm": cfg["auto_fill_crm"],
            "email_preset": cfg.get("email_config", {}).get("preset", "gmail_app_password"),
        }
