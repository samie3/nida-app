"""
Multi-Platform Social Outreach & Lead Finder Engine (social_outreach.py)
========================================================================
Zero-dependency standard-library backend with resilient fallbacks for all 12 platforms:
Instagram, TikTok, LinkedIn, Facebook, Telegram, Snapchat, Substack, X,
Threads, Pinterest, Reddit, and Quora.

Safety & Compliance Defaults:
- Every platform toggle defaults to OFF.
- Default send mode is "approve_first" (user can switch to "auto_send" in Settings).
- Strict daily caps per platform for both unique DMs and value-first auto-comments.
- Strict CRM lead deduplication (SQLite UNIQUE index) so no handle is messaged twice.
- Message uniqueness guard (SHA-256 hash + Jaccard trigram/word similarity check).
- Self-paced Google Dorking planner & rate limiter (min/max delay + daily query cap).
- One-button persistent browser session Connect (Playwright -> Edge/Chrome fallback).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 12-Platform Canonical Catalog
# ---------------------------------------------------------------------------

PLATFORM_ORDER: tuple[str, ...] = (
    "instagram",
    "tiktok",
    "linkedin",
    "facebook",
    "telegram",
    "snapchat",
    "substack",
    "x",
    "threads",
    "pinterest",
    "reddit",
    "quora",
)

PLATFORM_CATALOG: dict[str, dict[str, Any]] = {
    "instagram": {
        "id": "instagram",
        "label_en": "Instagram",
        "label_ar": "إنستقرام",
        "brand_color": "#E1306C",
        "login_url": "https://www.instagram.com/accounts/login/",
        "dork_site": "site:instagram.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> comment/DM",
        "default_dm_cap": 8,
        "default_comment_cap": 10,
    },
    "tiktok": {
        "id": "tiktok",
        "label_en": "TikTok",
        "label_ar": "تيك توك",
        "brand_color": "#111827",
        "login_url": "https://www.tiktok.com/login",
        "dork_site": "site:tiktok.com/@",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": True,
        "recommended_flow": "find -> follow/comment -> DM when open",
        "default_dm_cap": 5,
        "default_comment_cap": 10,
    },
    "linkedin": {
        "id": "linkedin",
        "label_en": "LinkedIn",
        "label_ar": "لينكدإن",
        "brand_color": "#0A66C2",
        "login_url": "https://www.linkedin.com/login",
        "dork_site": "(site:linkedin.com/in OR site:linkedin.com/company)",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> comment/connect -> DM",
        "default_dm_cap": 8,
        "default_comment_cap": 10,
    },
    "facebook": {
        "id": "facebook",
        "label_en": "Facebook",
        "label_ar": "فيسبوك",
        "brand_color": "#1877F2",
        "login_url": "https://www.facebook.com/login",
        "dork_site": "site:facebook.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> page/group comment -> DM",
        "default_dm_cap": 8,
        "default_comment_cap": 10,
    },
    "telegram": {
        "id": "telegram",
        "label_en": "Telegram",
        "label_ar": "تيليجرام",
        "brand_color": "#26A5E4",
        "login_url": "https://web.telegram.org/",
        "dork_site": "site:t.me",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> channel/group comment -> DM",
        "default_dm_cap": 8,
        "default_comment_cap": 10,
    },
    "snapchat": {
        "id": "snapchat",
        "label_en": "Snapchat",
        "label_ar": "سناب شات",
        "brand_color": "#FFFC00",
        "login_url": "https://accounts.snapchat.com/accounts/login",
        "dork_site": "site:snapchat.com/add",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": True,
        "recommended_flow": "find -> spotlight comment/add -> DM when open",
        "default_dm_cap": 5,
        "default_comment_cap": 8,
    },
    "substack": {
        "id": "substack",
        "label_en": "Substack",
        "label_ar": "سابستاك",
        "brand_color": "#FF6719",
        "login_url": "https://substack.com/sign-in",
        "dork_site": "site:substack.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> helpful note/comment -> DM",
        "default_dm_cap": 6,
        "default_comment_cap": 10,
    },
    "x": {
        "id": "x",
        "label_en": "X (Twitter)",
        "label_ar": "إكس (تويتر)",
        "brand_color": "#0F1419",
        "login_url": "https://x.com/i/flow/login",
        "dork_site": "site:x.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> relevant reply -> DM",
        "default_dm_cap": 8,
        "default_comment_cap": 12,
    },
    "threads": {
        "id": "threads",
        "label_en": "Threads",
        "label_ar": "ثريدز",
        "brand_color": "#101010",
        "login_url": "https://www.threads.net/login",
        "dork_site": "site:threads.net",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> engaging reply/comment -> DM",
        "default_dm_cap": 6,
        "default_comment_cap": 12,
    },
    "pinterest": {
        "id": "pinterest",
        "label_en": "Pinterest",
        "label_ar": "بنترست",
        "brand_color": "#E60023",
        "login_url": "https://www.pinterest.com/login/",
        "dork_site": "site:pinterest.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> helpful pin comment -> message",
        "default_dm_cap": 6,
        "default_comment_cap": 10,
    },
    "reddit": {
        "id": "reddit",
        "label_en": "Reddit",
        "label_ar": "ريديت",
        "brand_color": "#FF4500",
        "login_url": "https://www.reddit.com/login/",
        "dork_site": "site:reddit.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> value-first comment -> chat/DM",
        "default_dm_cap": 5,
        "default_comment_cap": 10,
    },
    "quora": {
        "id": "quora",
        "label_en": "Quora",
        "label_ar": "كورا",
        "brand_color": "#B92B27",
        "login_url": "https://www.quora.com/",
        "dork_site": "site:quora.com",
        "supports_dm": True,
        "supports_comment": True,
        "cold_dm_restricted": False,
        "recommended_flow": "find -> helpful answer/comment -> DM",
        "default_dm_cap": 5,
        "default_comment_cap": 10,
    },
}


# ---------------------------------------------------------------------------
# Helpers: Time, Normalization, Similarity, Retry with Backoff
# ---------------------------------------------------------------------------


def _now_ast(tz_offset_hours: int = 3) -> datetime.datetime:
    tz = datetime.timezone(datetime.timedelta(hours=tz_offset_hours))
    return datetime.datetime.now(tz)


def _today_key(tz_offset_hours: int = 3, now_dt: datetime.datetime | None = None) -> str:
    dt = now_dt or _now_ast(tz_offset_hours)
    return dt.strftime("%Y-%m-%d")


def _normalize_handle(platform: str, handle: str, url: str = "") -> str:
    raw = (handle or "").strip().lower()
    if not raw and url:
        parsed = urllib.parse.urlparse(url.strip())
        path = (parsed.path or "").strip("/")
        raw = path.split("/")[0] if path else parsed.netloc.lower()
    raw = re.sub(r"^https?://(www\.)?", "", raw)
    raw = raw.lstrip("@").strip("/ ")
    raw = re.sub(r"\s+", "_", raw)
    return f"{platform}:{raw}" if raw else ""


def _normalize_text(text: str) -> str:
    t = (text or "").strip().lower()
    # Strip Arabic diacritics & tatweel
    t = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)
    # Normalize punctuation and whitespace
    t = re.sub(r"[^\w\u0600-\u06FF]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _message_hash(text: str) -> str:
    return hashlib.sha256(_normalize_text(text).encode("utf-8")).hexdigest()


def _text_shingles(text: str) -> list[str]:
    norm = _normalize_text(text)
    if not norm:
        return []
    words = norm.split()
    tokens = set(words)
    compact = norm.replace(" ", "")
    for i in range(max(0, len(compact) - 2)):
        tokens.add(compact[i : i + 3])
    return sorted(tokens)


def _jaccard_similarity(tokens_a: list[str], tokens_b: list[str]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    sa, sb = set(tokens_a), set(tokens_b)
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / union if union else 0.0


def _retry_with_backoff(
    fn: Callable[[], Any],
    retries: int = 3,
    base_delay: float = 0.4,
    max_delay: float = 4.0,
) -> Any:
    last_err: Exception | None = None
    for attempt in range(max(1, retries)):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                delay = min(max_delay, base_delay * (2**attempt)) + random.uniform(0.0, 0.2)
                time.sleep(delay)
    if last_err:
        raise last_err
    return None


def _detect_system_browser() -> str | None:
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def _playwright_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("playwright") is not None
    except Exception:
        return False


def _profile_has_session(profile_path: str) -> bool:
    p = Path(profile_path)
    if not p.exists():
        return False
    # Check for Playwright/Chromium cookie/storage files or explicit session marker
    markers = [
        p / "session_connected.json",
        p / "Default" / "Cookies",
        p / "Default" / "Network" / "Cookies",
        p / "Cookies",
        p / "storage_state.json",
    ]
    for m in markers:
        try:
            if m.exists() and m.stat().st_size > 0:
                return True
        except OSError:
            continue
    return False


# ---------------------------------------------------------------------------
# Natural Human Message & Comment Generator (Saudi Arabic & English)
# ---------------------------------------------------------------------------

_AR_DM_OPENERS = [
    "السلام عليكم {name}،",
    "أهلا {name}،",
    "حياك الله {name}،",
    "يا هلا {name}،",
    "مساء الخير {name}،",
]

# No business-specific claim: {offer} is the company's own offer line (its products), {cta} its own link.
_AR_DM_BODIES = [
    "شفت شغلكم الجميل في {topic} وشدني مستواه، وحبيت أعرفكم علينا بشكل سريع.",
    "لاحظت محتواكم الرائع حول {topic}، وحسيت إن عندنا شي ممكن يفيدكم.",
    "يعطيكم العافية على محتوى {topic}، لو حابين تتعرفون على {offer} يسعدنا نرسل لكم التفاصيل.",
    "محتواكم في {topic} مميز صدق، ونشتغل مع ناس في نفس المجال وحبيت أسلم عليكم.",
]

_AR_DM_CLOSERS = [
    "تقدر تشوف التفاصيل هنا: {cta}",
    "لو ناسبتك الفكرة، شوف {cta} وقول لي رأيك.",
    "هذا رابط فيه التفاصيل بدون أي التزام: {cta}",
    "إذا ودك تعرف أكثر، التفاصيل موجودة هنا: {cta}",
]
_AR_DM_CLOSERS_NO_LINK = [
    "وإذا ودك تعرف أكثر أنا حاضر.",
    "لو ناسبتك الفكرة قول لي وأرسل لك التفاصيل.",
]

_AR_COMMENT_TEMPLATES = [
    "نقطة ممتازة صدق بخصوص {topic}، خصوصا لما يكون الكلام قريب من الناس ويجاوب على سؤالهم مباشرة. بالتوفيق دايم! ({cta})",
    "طرح جميل ومفيد حول {topic}، التجربة الواقعية دايم تعطي نتائج أقوى. يعطيكم العافية ({cta})",
    "أبدعتوا في {topic}! الطرح الواضح والقريب من الناس يفرق كثير. بالتوفيق ({cta})",
    "محتوى يفتح النفس في {topic}، استمروا! ({cta})",
    "معلومة قيمة مرة عن {topic}، شكرا على المشاركة الواضحة والمختصرة. ({cta})",
]

_EN_DM_OPENERS = [
    "Hi {name},",
    "Hey {name},",
    "Hello {name},",
    "Hope you're having a great week {name},",
]

_EN_DM_BODIES = [
    "Came across your work in {topic} and really liked the direction. Thought I'd introduce us quickly.",
    "Loved your recent post on {topic}. If {offer} could help, happy to share the details.",
    "Great stuff on {topic}! We work with people in the same space and thought it could be a good fit.",
]

_EN_DM_CLOSERS = [
    "Details are at {cta}, zero pressure.",
    "Feel free to peek at {cta} whenever you have a minute.",
    "You can see more here: {cta}",
]
_EN_DM_CLOSERS_NO_LINK = [
    "Happy to send the details if useful.",
    "Just say the word and I'll share more.",
]

_EN_COMMENT_TEMPLATES = [
    "Really solid point on {topic}, keeping it practical and authentic always wins attention. ({cta})",
    "Great breakdown on {topic}! Clear examples like this make a huge difference for business owners. ({cta})",
    "Appreciate you sharing this about {topic}, super helpful perspective. ({cta})",
    "Spot on regarding {topic}, clear and practical. ({cta})",
]


def _kit() -> dict[str, Any]:
    """The company's own products/profile; neutral (empty) outside the API."""
    try:
        from app.addon_brand import safe_kit

        return safe_kit()
    except Exception:
        return {}


def _is_legacy(value: Any) -> bool:
    try:
        from app.addon_brand import is_legacy_sample

        return is_legacy_sample(value)
    except Exception:  # pragma: no cover
        return False


def _tidy(text: str) -> str:
    """Drop the "()" a template leaves when the company has no link yet."""
    t = re.sub(r"\s*\(\s*\)", "", text)
    return re.sub(r"\s{2,}", " ", t).strip()


# ---------------------------------------------------------------------------
# Main Store: SocialOutreachStore
# ---------------------------------------------------------------------------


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


def _brand() -> dict[str, str]:
    """The company's own name/website (workspace profile, then brand config); empty outside the API."""
    try:
        from app.addon_brand import current_brand

        return current_brand()
    except Exception:
        return {"name": "", "name_en": "", "website": "", "domain": ""}


class SocialOutreachStore:
    """Thread-safe, crash-resilient store for 12-platform social outreach & lead discovery."""

    def __init__(self, data_dir: str):
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.sessions_root = os.path.join(self.data_dir, "social_sessions")
        os.makedirs(self.sessions_root, exist_ok=True)
        self.settings_path = os.path.join(self.data_dir, "social_outreach_settings.json")
        self.settings_bak_path = self.settings_path + ".bak"
        self.db_path = os.path.join(self.data_dir, "social_outreach.db")
        self._lock = threading.RLock()
        self._init_db()
        # Ensure settings JSON exists on disk right away
        self._ensure_settings_file()

    # ------------------------------------------------------------------ DB
    def _connect_db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect_db()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS leads (
                        id TEXT PRIMARY KEY,
                        platform TEXT NOT NULL,
                        handle_norm TEXT NOT NULL,
                        handle TEXT NOT NULL,
                        url TEXT DEFAULT '',
                        name TEXT DEFAULT '',
                        bio TEXT DEFAULT '',
                        source TEXT DEFAULT 'manual',
                        status TEXT DEFAULT 'new',
                        first_seen_at TEXT NOT NULL,
                        contacted_at TEXT DEFAULT '',
                        UNIQUE(platform, handle_norm)
                    );

                    CREATE TABLE IF NOT EXISTS messages (
                        id TEXT PRIMARY KEY,
                        platform TEXT NOT NULL,
                        action_type TEXT NOT NULL,
                        lead_handle_norm TEXT NOT NULL,
                        lead_handle TEXT DEFAULT '',
                        lead_name TEXT DEFAULT '',
                        target_url TEXT DEFAULT '',
                        body TEXT NOT NULL,
                        body_hash TEXT NOT NULL,
                        tokens_json TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending_approval',
                        day_key TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        sent_at TEXT DEFAULT '',
                        error TEXT DEFAULT ''
                    );

                    CREATE INDEX IF NOT EXISTS idx_messages_day_plat
                        ON messages(day_key, platform, action_type, status);
                    CREATE INDEX IF NOT EXISTS idx_messages_hash
                        ON messages(body_hash);

                    CREATE TABLE IF NOT EXISTS daily_counters (
                        day_key TEXT NOT NULL,
                        platform TEXT NOT NULL,
                        dm_count INTEGER NOT NULL DEFAULT 0,
                        comment_count INTEGER NOT NULL DEFAULT 0,
                        dork_queries INTEGER NOT NULL DEFAULT 0,
                        last_dork_ts REAL NOT NULL DEFAULT 0,
                        PRIMARY KEY(day_key, platform)
                    );

                    CREATE TABLE IF NOT EXISTS dork_log (
                        id TEXT PRIMARY KEY,
                        day_key TEXT NOT NULL,
                        platform TEXT NOT NULL,
                        query TEXT NOT NULL,
                        executed_at TEXT NOT NULL,
                        results_count INTEGER NOT NULL DEFAULT 0,
                        source TEXT DEFAULT 'plan'
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------ Settings
    def _default_settings(self) -> dict[str, Any]:
        platforms: dict[str, dict[str, Any]] = {}
        for pid in PLATFORM_ORDER:
            meta = PLATFORM_CATALOG[pid]
            prof_dir = os.path.join(self.sessions_root, pid)
            platforms[pid] = {
                "id": pid,
                "label_en": meta["label_en"],
                "label_ar": meta["label_ar"],
                "brand_color": meta["brand_color"],
                "login_url": meta["login_url"],
                "dork_site": meta["dork_site"],
                "supports_dm": True,
                "supports_comment": True,
                "cold_dm_restricted": meta["cold_dm_restricted"],
                "recommended_flow": meta["recommended_flow"],
                "enabled": False,
                "dm_enabled": False,
                "comment_enabled": False,
                "daily_dm_cap": meta["default_dm_cap"],
                "daily_comment_cap": meta["default_comment_cap"],
                "profile_path": prof_dir,
                "connected": _profile_has_session(prof_dir),
                "connected_at": "",
            }
        return {
            "version": 1,
            "master_enabled": False,
            "mode": "approve_first",  # "approve_first" | "auto_send"
            "auto_comments_enabled": False,
            "google_dorking_enabled": False,
            "business_name": "",  # empty = the company's own name from its workspace profile
            "business_cta_url": "",  # empty = the company's own website
            "default_language": "ar",
            "niche": "",  # empty = the company's own field (its description)
            "keywords": [],  # empty = the company's own products/services
            "locations": [],  # empty = the company's own branches (workspace profile)
            "quiet_hours_start": "22:00",
            "quiet_hours_end": "09:00",
            "timezone_offset_hours": 3,
            "human_delay_min_sec": 45,
            "human_delay_max_sec": 180,
            "similarity_threshold": 0.78,
            "dorking": {
                "min_delay_sec": 20,
                "max_delay_sec": 60,
                "max_queries_per_day": 30,
                "searxng_url": "http://127.0.0.1:8080",
            },
            "platforms": platforms,
            "updated_at": _now_ast().isoformat(),
        }

    def _atomic_write_json(self, path: str, data: dict[str, Any]) -> None:
        tmp = f"{path}.{uuid.uuid4().hex}.tmp"
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            try:
                shutil.copy2(path, self.settings_bak_path)
            except OSError:
                pass
        os.replace(tmp, path)

    def _load_raw_settings(self) -> dict[str, Any]:
        for candidate in (self.settings_path, self.settings_bak_path):
            if os.path.exists(candidate):
                try:
                    with open(candidate, encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        return loaded
                except Exception:
                    continue
        return {}

    def _merge_with_defaults(self, loaded: dict[str, Any]) -> dict[str, Any]:
        base = self._default_settings()
        for k, v in loaded.items():
            if k == "platforms" and isinstance(v, dict):
                for pid in PLATFORM_ORDER:
                    if pid in v and isinstance(v[pid], dict):
                        p_in = v[pid]
                        p_out = base["platforms"][pid]
                        for fld in ("enabled", "dm_enabled", "comment_enabled", "connected"):
                            if fld in p_in:
                                p_out[fld] = bool(p_in[fld])
                        for fld in ("daily_dm_cap", "daily_comment_cap"):
                            if fld in p_in:
                                try:
                                    p_out[fld] = max(0, min(200, int(p_in[fld])))
                                except (TypeError, ValueError):
                                    pass
                        if isinstance(p_in.get("connected_at"), str):
                            p_out["connected_at"] = p_in["connected_at"]
                        if isinstance(p_in.get("profile_path"), str) and p_in["profile_path"].strip():
                            p_out["profile_path"] = p_in["profile_path"].strip()
                        # Refresh live session detection if profile directory has cookies
                        if _profile_has_session(p_out["profile_path"]):
                            p_out["connected"] = True
            elif k == "dorking" and isinstance(v, dict):
                for dk in ("min_delay_sec", "max_delay_sec", "max_queries_per_day"):
                    if dk in v:
                        try:
                            base["dorking"][dk] = max(1, int(v[dk]))
                        except (TypeError, ValueError):
                            pass
                if isinstance(v.get("searxng_url"), str):
                    base["dorking"]["searxng_url"] = v["searxng_url"].strip()
            elif k in ("niche", "keywords", "locations") and _is_legacy(v):
                continue  # old sample text saved as a default: use the company's own data
            elif k in base:
                base[k] = v

        # Keep mode strictly valid
        if base.get("mode") not in ("approve_first", "auto_send"):
            base["mode"] = "approve_first"
        # Ensure min <= max delays
        if base["dorking"]["min_delay_sec"] > base["dorking"]["max_delay_sec"]:
            base["dorking"]["max_delay_sec"] = base["dorking"]["min_delay_sec"]
        if int(base.get("human_delay_min_sec", 45)) > int(base.get("human_delay_max_sec", 180)):
            base["human_delay_max_sec"] = int(base["human_delay_min_sec"])
        return base

    def _ensure_settings_file(self) -> None:
        with self._lock:
            merged = self._merge_with_defaults(self._load_raw_settings())
            if not os.path.exists(self.settings_path):
                self._atomic_write_json(self.settings_path, merged)

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            return self._merge_with_defaults(self._load_raw_settings())

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            return self.get_settings()
        with self._lock:
            cur = self.get_settings()
            for k, v in patch.items():
                if k == "platforms" and isinstance(v, dict):
                    for pid, p_patch in v.items():
                        if pid in cur["platforms"] and isinstance(p_patch, dict):
                            cur["platforms"][pid].update(p_patch)
                elif k == "dorking" and isinstance(v, dict):
                    cur["dorking"].update(v)
                elif k in ("keywords", "locations"):
                    if isinstance(v, str):
                        cur[k] = [x.strip() for x in re.split(r"[,،\n]+", v) if x.strip()]
                    elif isinstance(v, list):
                        cur[k] = [str(x).strip() for x in v if str(x).strip()]
                elif k in cur and k != "version":
                    cur[k] = v
            merged = self._merge_with_defaults(cur)
            merged["updated_at"] = _now_ast(merged.get("timezone_offset_hours", 3)).isoformat()
            self._atomic_write_json(self.settings_path, merged)
            return merged

    # ------------------------------------------------- One-Button Connect
    def connect_platform(
        self,
        platform: str,
        launch: bool = False,
        mark_connected: bool | None = None,
    ) -> dict[str, Any]:
        pid = (platform or "").strip().lower()
        if pid not in PLATFORM_CATALOG:
            return {"ok": False, "error": f"unknown_platform:{pid}"}

        with self._lock:
            st = self.get_settings()
            pconf = st["platforms"][pid]
            prof_path = pconf["profile_path"]
            os.makedirs(prof_path, exist_ok=True)
            login_url = pconf["login_url"]

            launched = False
            launch_method = "none"
            launch_note = "Profile directory ready."

            if launch:
                # Primary: Playwright persistent browser context (detached helper)
                # Fallback 1: System Edge/Chrome with --user-data-dir=<profile_path>
                browser_exe = _detect_system_browser()
                if browser_exe:
                    try:
                        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                        )
                        subprocess.Popen(
                            [
                                browser_exe,
                                f"--user-data-dir={prof_path}",
                                "--no-first-run",
                                "--no-default-browser-check",
                                login_url,
                            ],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=creationflags,
                        )
                        launched = True
                        launch_method = "system_browser_persistent_profile"
                        launch_note = "Opened persistent login window. Sign in once and close the tab — session is saved locally."
                    except Exception as exc:
                        launch_note = f"Browser launch fallback failed safely: {exc}"
                elif _playwright_available():
                    launch_method = "playwright_ready"
                    launch_note = "Playwright is installed; profile directory prepared."
                else:
                    launch_method = "manual_profile_ready"
                    launch_note = "No GUI browser detected in this environment; profile directory prepared."

            if mark_connected is True:
                marker = Path(prof_path) / "session_connected.json"
                marker.write_text(
                    json.dumps(
                        {"platform": pid, "connected_at": _now_ast().isoformat()},
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                pconf["connected"] = True
                pconf["connected_at"] = _now_ast().isoformat()
                self.update_settings(
                    {"platforms": {pid: {"connected": True, "connected_at": pconf["connected_at"]}}}
                )
            elif mark_connected is False:
                marker = Path(prof_path) / "session_connected.json"
                if marker.exists():
                    try:
                        marker.unlink()
                    except OSError:
                        pass
                pconf["connected"] = False
                pconf["connected_at"] = ""
                self.update_settings({"platforms": {pid: {"connected": False, "connected_at": ""}}})
            else:
                has_sess = _profile_has_session(prof_path)
                if has_sess != pconf["connected"]:
                    pconf["connected"] = has_sess
                    self.update_settings({"platforms": {pid: {"connected": has_sess}}})

            return {
                "ok": True,
                "platform": pid,
                "label_en": pconf["label_en"],
                "label_ar": pconf["label_ar"],
                "login_url": login_url,
                "profile_path": prof_path,
                "connected": pconf["connected"],
                "launched": launched,
                "launch_method": launch_method,
                "note": launch_note,
                "cold_dm_restricted": pconf["cold_dm_restricted"],
                "recommended_flow": pconf["recommended_flow"],
            }

    # ------------------------------------------ Self-Paced Google Dorking
    def _dork_usage_today(self, conn: sqlite3.Connection, day_key: str) -> tuple[int, float]:
        row = conn.execute(
            "SELECT COALESCE(SUM(dork_queries), 0) AS total, COALESCE(MAX(last_dork_ts), 0) AS last_ts "
            "FROM daily_counters WHERE day_key = ?",
            (day_key,),
        ).fetchone()
        return (int(row["total"]), float(row["last_ts"])) if row else (0, 0.0)

    def build_dork_plan(
        self,
        platforms: list[str] | None = None,
        keywords: list[str] | None = None,
        locations: list[str] | None = None,
        niche: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        st = self.get_settings()
        dk = st["dorking"]
        min_d = int(dk.get("min_delay_sec", 20))
        max_d = max(min_d, int(dk.get("max_delay_sec", 60)))
        max_q = int(dk.get("max_queries_per_day", 30))

        target_plats = [p for p in (platforms or list(PLATFORM_ORDER)) if p in PLATFORM_CATALOG]
        if not target_plats:
            target_plats = list(PLATFORM_ORDER)

        kit = _kit()
        own_kws = [p.get("name") for p in (kit.get("products") or [])[:5] if p.get("name")]
        kws = (
            keywords
            if keywords
            else (st.get("keywords") or own_kws or ([st["niche"]] if st.get("niche") else []) or ["خدمات"])
        )
        locs = (
            locations
            if locations
            else (st.get("locations") or list(kit.get("locations") or [])[:5] or ["السعودية"])
        )
        niche_val = (niche if niche is not None else st.get("niche") or "").strip()

        day_key = _today_key(st.get("timezone_offset_hours", 3))
        conn = self._connect_db()
        try:
            used_today, _ = self._dork_usage_today(conn, day_key)
        finally:
            conn.close()

        remaining = max(0, max_q - used_today)
        plan_cap = min(max(1, int(limit)), remaining) if remaining > 0 else 0

        queries: list[dict[str, Any]] = []
        cumulative_delay = 0
        for pid in target_plats:
            site_op = PLATFORM_CATALOG[pid]["dork_site"]
            for kw in kws:
                for loc in locs:
                    if len(queries) >= plan_cap:
                        break
                    parts = [site_op, f'"{kw}"', f'"{loc}"']
                    if niche_val and niche_val != kw:
                        parts.append(f'"{niche_val}"')
                    q_str = " ".join(parts)
                    step_delay = random.randint(min_d, max_d) if queries else 0
                    cumulative_delay += step_delay
                    queries.append(
                        {
                            "platform": pid,
                            "query": q_str,
                            "delay_sec": step_delay,
                            "scheduled_offset_sec": cumulative_delay,
                            "google_url": "https://www.google.com/search?q=" + urllib.parse.quote_plus(q_str),
                        }
                    )
                if len(queries) >= plan_cap:
                    break
            if len(queries) >= plan_cap:
                break

        return {
            "ok": True,
            "google_dorking_enabled": bool(st.get("google_dorking_enabled")),
            "day_key": day_key,
            "used_today": used_today,
            "max_queries_per_day": max_q,
            "remaining_today": remaining,
            "min_delay_sec": min_d,
            "max_delay_sec": max_d,
            "queries": queries,
        }

    def record_dork_query(
        self,
        platform: str,
        query: str,
        results_count: int = 0,
        source: str = "searxng",
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        pid = (platform or "").strip().lower()
        if pid not in PLATFORM_CATALOG:
            return {"ok": False, "allowed": False, "error": f"unknown_platform:{pid}"}

        st = self.get_settings()
        dk = st["dorking"]
        min_d = int(dk.get("min_delay_sec", 20))
        max_q = int(dk.get("max_queries_per_day", 30))
        ts = float(now_ts if now_ts is not None else time.time())
        day_key = _today_key(st.get("timezone_offset_hours", 3))

        with self._lock:
            conn = self._connect_db()
            try:
                used_today, last_ts = self._dork_usage_today(conn, day_key)
                if used_today >= max_q:
                    return {
                        "ok": False,
                        "allowed": False,
                        "error": "daily_dork_cap_reached",
                        "used_today": used_today,
                        "max_queries_per_day": max_q,
                    }
                elapsed = ts - last_ts if last_ts > 0 else float(min_d + 1)
                if last_ts > 0 and elapsed < min_d:
                    return {
                        "ok": False,
                        "allowed": False,
                        "error": "self_paced_throttle_wait",
                        "wait_sec": round(min_d - elapsed, 2),
                        "min_delay_sec": min_d,
                    }
                conn.execute(
                    """
                    INSERT INTO daily_counters(day_key, platform, dm_count, comment_count, dork_queries, last_dork_ts)
                    VALUES(?, ?, 0, 0, 1, ?)
                    ON CONFLICT(day_key, platform) DO UPDATE SET
                        dork_queries = dork_queries + 1,
                        last_dork_ts = excluded.last_dork_ts
                    """,
                    (day_key, pid, ts),
                )
                conn.execute(
                    """
                    INSERT INTO dork_log(id, day_key, platform, query, executed_at, results_count, source)
                    VALUES(?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid.uuid4().hex[:12],
                        day_key,
                        pid,
                        query,
                        _now_ast().isoformat(),
                        int(results_count),
                        source,
                    ),
                )
                conn.commit()
                return {
                    "ok": True,
                    "allowed": True,
                    "used_today": used_today + 1,
                    "remaining_today": max(0, max_q - (used_today + 1)),
                }
            finally:
                conn.close()

    def search_dork_local(
        self,
        platform: str,
        query: str,
        dry_run: bool = True,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Self-paced lead discovery via local SearXNG with retry+backoff and safe fallback."""
        st = self.get_settings()
        if dry_run or not st.get("google_dorking_enabled"):
            return {
                "ok": True,
                "dry_run": True,
                "platform": platform,
                "query": query,
                "leads": [],
                "note": "Dry-run or Google Dorking toggle is OFF; no external search executed.",
            }

        gate = self.record_dork_query(platform, query, results_count=0, source="searxng", now_ts=now_ts)
        if not gate.get("allowed"):
            return gate

        base_url = (st["dorking"].get("searxng_url") or "http://127.0.0.1:8080").rstrip("/")
        url = f"{base_url}/search?format=json&q={urllib.parse.quote_plus(query)}"

        def _fetch() -> dict[str, Any]:
            req = urllib.request.Request(url, headers={"User-Agent": "SocialOutreachLeadFinder/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                return json.loads(resp.read().decode("utf-8"))

        try:
            data = _retry_with_backoff(_fetch, retries=2, base_delay=0.5)
            results = data.get("results") or []
            added: list[dict[str, Any]] = []
            for item in results[:10]:
                res_url = item.get("url") or ""
                title = item.get("title") or ""
                snippet = item.get("content") or ""
                lead = self.register_lead(
                    platform=platform,
                    handle="",
                    url=res_url,
                    name=title[:80],
                    bio=snippet[:240],
                    source="google_dork",
                )
                if lead.get("added"):
                    added.append(lead["lead"])
            return {
                "ok": True,
                "dry_run": False,
                "found": len(results),
                "new_unique_leads": len(added),
                "leads": added,
            }
        except Exception as exc:
            return {
                "ok": False,
                "fallback": "manual_dork_plan",
                "error": f"searxng_unavailable:{exc}",
                "google_url": "https://www.google.com/search?q=" + urllib.parse.quote_plus(query),
            }

    # ------------------------------------------ Lead Deduplication & CRM
    def register_lead(
        self,
        platform: str,
        handle: str,
        url: str = "",
        name: str = "",
        bio: str = "",
        source: str = "manual",
    ) -> dict[str, Any]:
        pid = (platform or "").strip().lower()
        if pid not in PLATFORM_CATALOG:
            return {"ok": False, "added": False, "error": f"unknown_platform:{pid}"}
        h_norm = _normalize_handle(pid, handle, url)
        if not h_norm:
            return {"ok": False, "added": False, "error": "missing_handle_or_url"}

        with self._lock:
            conn = self._connect_db()
            try:
                existing = conn.execute(
                    "SELECT * FROM leads WHERE platform = ? AND handle_norm = ?",
                    (pid, h_norm),
                ).fetchone()
                if existing:
                    return {
                        "ok": True,
                        "added": False,
                        "duplicate": True,
                        "lead": dict(existing),
                    }
                lid = uuid.uuid4().hex[:12]
                now_iso = _now_ast().isoformat()
                clean_handle = (handle or h_norm.split(":", 1)[-1]).strip()
                conn.execute(
                    """
                    INSERT INTO leads(id, platform, handle_norm, handle, url, name, bio, source, status, first_seen_at)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)
                    """,
                    (
                        lid,
                        pid,
                        h_norm,
                        clean_handle,
                        url.strip(),
                        name.strip(),
                        bio.strip(),
                        source,
                        now_iso,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM leads WHERE id = ?", (lid,)).fetchone()
                return {"ok": True, "added": True, "duplicate": False, "lead": dict(row)}
            finally:
                conn.close()

    # ----------------------------------------- Message Uniqueness & Caps
    def is_quiet_hours(self, now_dt: datetime.datetime | None = None) -> bool:
        st = self.get_settings()
        dt = now_dt or _now_ast(st.get("timezone_offset_hours", 3))
        start_s = st.get("quiet_hours_start", "22:00")
        end_s = st.get("quiet_hours_end", "09:00")
        try:
            sh, sm = [int(x) for x in start_s.split(":")[:2]]
            eh, em = [int(x) for x in end_s.split(":")[:2]]
        except Exception:
            return False
        cur_m = dt.hour * 60 + dt.minute
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m > end_m:
            return cur_m >= start_m or cur_m < end_m
        return start_m <= cur_m < end_m

    def check_message_uniqueness(
        self,
        body: str,
        similarity_threshold: float | None = None,
    ) -> dict[str, Any]:
        norm = _normalize_text(body)
        if len(norm) < 8:
            return {"unique": False, "reason": "message_too_short", "max_similarity": 1.0}
        st = self.get_settings()
        thresh = float(
            similarity_threshold if similarity_threshold is not None else st.get("similarity_threshold", 0.78)
        )
        h = _message_hash(body)
        toks = _text_shingles(body)

        conn = self._connect_db()
        try:
            exact = conn.execute(
                "SELECT id FROM messages WHERE body_hash = ? AND status != 'rejected' LIMIT 1",
                (h,),
            ).fetchone()
            if exact:
                return {
                    "unique": False,
                    "reason": "exact_duplicate_message",
                    "max_similarity": 1.0,
                    "matched_id": exact["id"],
                }

            rows = conn.execute(
                "SELECT id, tokens_json FROM messages WHERE status != 'rejected' ORDER BY created_at DESC LIMIT 300"
            ).fetchall()
            max_sim = 0.0
            matched_id = ""
            for r in rows:
                try:
                    other_toks = json.loads(r["tokens_json"])
                except Exception:
                    continue
                sim = _jaccard_similarity(toks, other_toks)
                if sim > max_sim:
                    max_sim = sim
                    matched_id = r["id"]
                if sim >= thresh:
                    return {
                        "unique": False,
                        "reason": "too_similar_to_past_message",
                        "max_similarity": round(sim, 3),
                        "threshold": thresh,
                        "matched_id": r["id"],
                    }
            return {
                "unique": True,
                "reason": "ok",
                "max_similarity": round(max_sim, 3),
                "matched_id": matched_id,
            }
        finally:
            conn.close()

    def generate_unique_message(
        self,
        platform: str,
        action_type: str = "dm",
        lead_name: str = "",
        topic: str = "",
        cta_url: str = "",
        lang: str = "ar",
    ) -> str:
        st = self.get_settings()
        cta = (cta_url or st.get("business_cta_url") or _brand()["website"]).strip()
        name_val = (lead_name or ("أخوي" if lang == "ar" else "there")).strip()
        kit = _kit()
        topic_val = (topic or st.get("niche") or ("مجالكم" if lang == "ar" else "your field")).strip()
        offer_val = str(kit.get("offer_ar" if lang == "ar" else "offer_en") or "").strip() or (
            "خدماتنا" if lang == "ar" else "what we offer"
        )

        for attempt in range(12):
            if action_type == "comment":
                pool = _AR_COMMENT_TEMPLATES if lang == "ar" else _EN_COMMENT_TEMPLATES
                candidate = _tidy(random.choice(pool).format(topic=topic_val, cta=cta, name=name_val))
            else:
                if lang == "ar":
                    closers = _AR_DM_CLOSERS if cta else _AR_DM_CLOSERS_NO_LINK
                    candidate = " ".join(
                        [
                            random.choice(_AR_DM_OPENERS).format(name=name_val),
                            random.choice(_AR_DM_BODIES).format(topic=topic_val, offer=offer_val),
                            random.choice(closers).format(cta=cta),
                        ]
                    )
                else:
                    closers = _EN_DM_CLOSERS if cta else _EN_DM_CLOSERS_NO_LINK
                    candidate = " ".join(
                        [
                            random.choice(_EN_DM_OPENERS).format(name=name_val),
                            random.choice(_EN_DM_BODIES).format(topic=topic_val, offer=offer_val),
                            random.choice(closers).format(cta=cta),
                        ]
                    )
            if attempt >= 4:
                suffix = f" ({PLATFORM_CATALOG.get(platform, {}).get('label_en', platform)} #{random.randint(10, 99)})"
                candidate = candidate + suffix
            _hkt = _load_human_kb_tone()
            if _hkt is not None:
                _kb = _hkt.load_active_kb(
                    self.data_dir,
                    {"domain": cta.replace("https://", "").replace("http://", "").strip("/")},
                )
                if attempt in (0, 2) and action_type == "comment":
                    candidate = _hkt.generate_kb_fallback(
                        _kb, lang=lang, channel="comment", contact_name=name_val, topic=topic_val
                    )
                candidate = _hkt.normalize_human_tone(
                    candidate,
                    lang=lang,
                    channel="comment" if action_type == "comment" else "dm",
                    kb=_kb,
                )
            if self.check_message_uniqueness(candidate)["unique"]:
                return candidate
        _hkt = _load_human_kb_tone()
        if _hkt is not None:
            candidate = _hkt.normalize_human_tone(
                candidate, lang=lang, channel="comment" if action_type == "comment" else "dm"
            )
        return candidate

    def _daily_counts(self, conn: sqlite3.Connection, day_key: str, platform: str) -> tuple[int, int]:
        row = conn.execute(
            "SELECT dm_count, comment_count FROM daily_counters WHERE day_key = ? AND platform = ?",
            (day_key, platform),
        ).fetchone()
        if not row:
            return 0, 0
        return int(row["dm_count"]), int(row["comment_count"])

    def enqueue_action(
        self,
        platform: str,
        action_type: str,
        handle: str,
        body: str = "",
        lead_name: str = "",
        target_url: str = "",
        topic: str = "",
        lang: str = "",
        day_key: str | None = None,
    ) -> dict[str, Any]:
        """
        Safely enqueue a unique DM or auto-comment with full guards:
        1. Valid platform & action_type ('dm' | 'comment')
        2. Lead deduplication (never contact the same handle/target twice)
        3. Strict daily cap enforcement (blocks once daily_dm_cap or daily_comment_cap is reached)
        4. Message uniqueness guard (blocks exact or near-duplicate copy)
        """
        pid = (platform or "").strip().lower()
        if pid not in PLATFORM_CATALOG:
            return {"ok": False, "error": f"unknown_platform:{pid}"}
        atype = (action_type or "dm").strip().lower()
        if atype not in ("dm", "comment"):
            return {"ok": False, "error": f"invalid_action_type:{atype}"}

        st = self.get_settings()
        pconf = st["platforms"][pid]
        dk = day_key or _today_key(st.get("timezone_offset_hours", 3))
        h_norm = _normalize_handle(pid, handle, target_url)
        if not h_norm:
            return {"ok": False, "error": "missing_handle_or_url"}

        # For comments on distinct posts of the same creator, deduplicate by (platform, target_url) if given, else handle_norm
        dedupe_key = (
            f"{pid}:url:{target_url.strip().lower()}"
            if (atype == "comment" and target_url.strip())
            else h_norm
        )

        with self._lock:
            conn = self._connect_db()
            try:
                # 1. Strict Daily Cap Check
                dm_used, cm_used = self._daily_counts(conn, dk, pid)
                cap = int(pconf["daily_dm_cap"] if atype == "dm" else pconf["daily_comment_cap"])
                used = dm_used if atype == "dm" else cm_used
                if used >= cap:
                    return {
                        "ok": False,
                        "blocked": True,
                        "error": f"daily_{atype}_cap_reached",
                        "platform": pid,
                        "used_today": used,
                        "daily_cap": cap,
                    }

                # 2. Strict Lead / Target Deduplication Check
                already = conn.execute(
                    "SELECT id, status FROM messages WHERE platform = ? AND action_type = ? AND lead_handle_norm = ? AND status != 'rejected' LIMIT 1",
                    (pid, atype, dedupe_key),
                ).fetchone()
                if already:
                    return {
                        "ok": False,
                        "blocked": True,
                        "error": "duplicate_lead_already_contacted",
                        "platform": pid,
                        "handle": handle,
                        "existing_message_id": already["id"],
                    }

                # 3. Auto-generate unique message if body not provided
                msg_body = (body or "").strip()
                if not msg_body:
                    msg_body = self.generate_unique_message(
                        platform=pid,
                        action_type=atype,
                        lead_name=lead_name,
                        topic=topic,
                        lang=lang or st.get("default_language", "ar"),
                    )

                # 4. Strict Message Uniqueness Guard
                uniq = self.check_message_uniqueness(msg_body)
                if not uniq["unique"]:
                    return {
                        "ok": False,
                        "blocked": True,
                        "error": uniq["reason"],
                        "max_similarity": uniq.get("max_similarity"),
                        "matched_id": uniq.get("matched_id"),
                    }

                # 5. Register lead in CRM & reserve daily counter atomically
                self.register_lead(pid, handle, url=target_url, name=lead_name, bio=topic, source="outreach")
                mid = uuid.uuid4().hex[:12]
                now_iso = _now_ast(st.get("timezone_offset_hours", 3)).isoformat()
                status = (
                    "pending_approval" if st.get("mode", "approve_first") == "approve_first" else "approved"
                )

                conn.execute(
                    """
                    INSERT INTO messages(
                        id, platform, action_type, lead_handle_norm, lead_handle, lead_name,
                        target_url, body, body_hash, tokens_json, status, day_key, created_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid,
                        pid,
                        atype,
                        dedupe_key,
                        handle.strip(),
                        lead_name.strip(),
                        target_url.strip(),
                        msg_body,
                        _message_hash(msg_body),
                        json.dumps(_text_shingles(msg_body), ensure_ascii=False),
                        status,
                        dk,
                        now_iso,
                    ),
                )
                if atype == "dm":
                    conn.execute(
                        """
                        INSERT INTO daily_counters(day_key, platform, dm_count, comment_count, dork_queries, last_dork_ts)
                        VALUES(?, ?, 1, 0, 0, 0)
                        ON CONFLICT(day_key, platform) DO UPDATE SET dm_count = dm_count + 1
                        """,
                        (dk, pid),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO daily_counters(day_key, platform, dm_count, comment_count, dork_queries, last_dork_ts)
                        VALUES(?, ?, 0, 1, 0, 0)
                        ON CONFLICT(day_key, platform) DO UPDATE SET comment_count = comment_count + 1
                        """,
                        (dk, pid),
                    )
                conn.commit()
                return {
                    "ok": True,
                    "id": mid,
                    "platform": pid,
                    "action_type": atype,
                    "status": status,
                    "body": msg_body,
                    "used_today": used + 1,
                    "daily_cap": cap,
                    "remaining_today": max(0, cap - (used + 1)),
                    "human_delay_sec": random.randint(
                        int(st.get("human_delay_min_sec", 45)),
                        int(st.get("human_delay_max_sec", 180)),
                    ),
                }
            finally:
                conn.close()

    def get_queue(
        self, status: str | None = None, platform: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        conn = self._connect_db()
        try:
            sql = "SELECT id, platform, action_type, lead_handle, lead_name, target_url, body, status, day_key, created_at, sent_at, error FROM messages WHERE 1=1"
            params: list[Any] = []
            if status:
                sql += " AND status = ?"
                params.append(status)
            if platform:
                sql += " AND platform = ?"
                params.append(platform)
            sql += " ORDER BY created_at DESC LIMIT ?"
            params.append(max(1, min(500, int(limit))))
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            return {"ok": True, "count": len(rows), "items": rows}
        finally:
            conn.close()

    def get_stats(self) -> dict[str, Any]:
        st = self.get_settings()
        dk = _today_key(st.get("timezone_offset_hours", 3))
        conn = self._connect_db()
        try:
            per_platform: dict[str, dict[str, Any]] = {}
            total_dm_today = 0
            total_cm_today = 0
            for pid in PLATFORM_ORDER:
                dm_u, cm_u = self._daily_counts(conn, dk, pid)
                pconf = st["platforms"][pid]
                total_dm_today += dm_u
                total_cm_today += cm_u
                per_platform[pid] = {
                    "enabled": pconf["enabled"],
                    "dm_enabled": pconf["dm_enabled"],
                    "comment_enabled": pconf["comment_enabled"],
                    "connected": pconf["connected"],
                    "dm_used_today": dm_u,
                    "daily_dm_cap": pconf["daily_dm_cap"],
                    "dm_remaining_today": max(0, pconf["daily_dm_cap"] - dm_u),
                    "comment_used_today": cm_u,
                    "daily_comment_cap": pconf["daily_comment_cap"],
                    "comment_remaining_today": max(0, pconf["daily_comment_cap"] - cm_u),
                }

            dork_used, _ = self._dork_usage_today(conn, dk)
            leads_total = conn.execute("SELECT COUNT(*) AS c FROM leads").fetchone()["c"]
            q_counts = {
                r["status"]: r["c"]
                for r in conn.execute("SELECT status, COUNT(*) AS c FROM messages GROUP BY status").fetchall()
            }
            return {
                "ok": True,
                "day_key": dk,
                "master_enabled": st["master_enabled"],
                "mode": st["mode"],
                "quiet_hours_active": self.is_quiet_hours(),
                "platforms_count": len(PLATFORM_ORDER),
                "connected_count": sum(1 for p in st["platforms"].values() if p["connected"]),
                "enabled_count": sum(1 for p in st["platforms"].values() if p["enabled"]),
                "leads_total": int(leads_total),
                "dm_used_today": total_dm_today,
                "comment_used_today": total_cm_today,
                "dork_used_today": dork_used,
                "dork_max_per_day": int(st["dorking"]["max_queries_per_day"]),
                "queue_counts": q_counts,
                "backend_health": {
                    "sqlite_ok": True,
                    "playwright_installed": _playwright_available(),
                    "system_browser_fallback": _detect_system_browser() is not None,
                },
                "platforms": per_platform,
            }
        finally:
            conn.close()
