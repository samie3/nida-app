"""Hormozi-Style Persuasion & Auto-Winning A/B Testing Engine.

Zero external dependencies (stdlib only: sqlite3 WAL + atomic JSON).
Works across calls, WhatsApp, SMS, email, and social DMs/comments.
Automatically promotes the highest-scoring attention & conversion variant
(80% exploit winning variant / 20% explore challengers via Thompson Sampling).
"""

from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import threading
import time
import uuid
from typing import Any

# Empty = the company's own data (app/addon_brand.py): name, website, first Agent Studio agent, products.
DEFAULT_KB = {
    "company": "",  # empty = the company's own name from its workspace profile
    "product": "",  # empty = the company's own website
    "agent": "",  # empty = the company's own agent (Agent Studio)
    "offer": "",  # empty = the company's own products/services (names + "from" price)
}

# Neutral words used only when the company has no products/agent yet (no prices, no business names).
_GENERIC_OFFER_AR = "خدمات تناسب احتياجك"


def _brand() -> dict[str, str]:
    """The company's own name/website (workspace profile, then brand config); empty outside the API."""
    try:
        from app.addon_brand import current_brand

        return current_brand()
    except Exception:
        return {"name": "", "name_en": "", "website": "", "domain": ""}


def _kit() -> dict[str, Any]:
    """The company's own products/agent/profile; neutral (empty) outside the API."""
    try:
        from app.addon_brand import safe_kit

        return safe_kit()
    except Exception:
        return {
            "products": [],
            "has_products": False,
            "agent_name": "",
            "offer_ar": "",
            "has_agent": False,
        }


def _own(value: Any) -> str:
    """A value the company typed (old sample text saved as a default counts as empty)."""
    try:
        from app.addon_brand import is_legacy_sample
    except Exception:  # pragma: no cover
        return str(value or "").strip()
    v = str(value or "").strip()
    return "" if is_legacy_sample(v) else v


def _clean_kb(kb: Any) -> dict[str, str]:
    src = kb if isinstance(kb, dict) else {}
    return {k: _own(src.get(k)) for k in DEFAULT_KB}


DEFAULT_SETTINGS = {
    "enabled": True,
    "explore_rate": 0.20,
    "min_samples_per_arm": 3,
    "algorithm": "hybrid_thompson_epsilon",
    "locked_variant_id": "",
    "kb": dict(DEFAULT_KB),
}

# Natural, warm, everyday spoken Saudi Arabic hooks (strictly ريال never ريالاً, zero robotic/AI phrasing).
# No business-specific claim: {company}/{agent}/{offer} come from the company's own data.
BUILTIN_VARIANTS: list[dict[str, Any]] = [
    {
        "id": "hormozi_pattern_interrupt",
        "name": "خطف الانتباه بالمشكلة",
        "angle": "pattern_interrupt",
        "label_en": "Pattern-Interrupt Problem Hook",
        "call_script": "هلا والله {name}، معك {agent} من {company}.. سؤال سريع: وش أكثر شي شاغلك هالفترة وتتمنى أحد يحله لك؟",
        "msg_script": "هلا {name}، سؤال سريع: وش أكثر شي شاغلك هالفترة؟ يمكن نقدر نساعدك فيه في {company}.",
        "channels": ["call", "whatsapp", "sms", "email", "social_dm", "social_comment"],
        "active": True,
        "builtin": True,
    },
    {
        "id": "hormozi_grand_slam",
        "name": "عرض القيمة الكاملة",
        "angle": "grand_slam_value",
        "label_en": "Grand Slam Value Equation",
        "call_script": "السلام عليكم {name}، معك {agent} من {company}.. عندنا {offer}، وحبيت أعطيك الفكرة بدقيقة وتشوف إذا تناسبك.",
        "msg_script": "حياك {name}، عندنا في {company} {offer}. تحب أرسل لك التفاصيل؟",
        "channels": ["call", "whatsapp", "sms", "email", "social_dm", "social_comment"],
        "active": True,
        "builtin": True,
    },
    {
        "id": "hormozi_zero_risk",
        "name": "بدون أي التزام",
        "angle": "zero_risk_trial",
        "label_en": "Zero-Risk / Risk-Reversal",
        "call_script": "هلا وغلا {name}، معك {agent} من {company}.. ما أبي منك تشتري شي اليوم، بس أعطيك الفكرة كاملة وتقرر براحتك، وإذا ما ناسبتك ما عليك أي التزام.",
        "msg_script": "هلا {name}، وش رأيك تتعرف على {company} بدون أي التزام؟ تشوف التفاصيل بنفسك وبعدها تقرر.",
        "channels": ["call", "whatsapp", "sms", "email", "social_dm", "social_comment"],
        "active": True,
        "builtin": True,
    },
    {
        "id": "hormozi_social_proof",
        "name": "تجارب عملاء مثلك",
        "angle": "local_social_proof",
        "label_en": "Customer Social Proof",
        "call_script": "السلام عليكم {name}، معك {agent} من {company}.. عملاء كثير مثلكم يتعاملون معنا ومبسوطين، وحبيت أشاركك نفس الفكرة.",
        "msg_script": "حياك {name}، عملاء كثير مثلك يتعاملون مع {company} ومبسوطين. تحب تعرف أكثر؟",
        "channels": ["call", "whatsapp", "sms", "email", "social_dm", "social_comment"],
        "active": True,
        "builtin": True,
    },
    {
        "id": "hormozi_direct_ask",
        "name": "سؤال مباشر وخفيف",
        "angle": "ultra_short_direct",
        "label_en": "Ultra-Short Direct Ask",
        "call_script": "هلا {name}، معك {agent} من {company}.. عندك دقيقة وحدة بس أعرفك وش نقدر نقدم لك؟",
        "msg_script": "هلا {name}، عندك دقيقة أعرفك على {company} ووش نقدر نقدم لك؟",
        "channels": ["call", "whatsapp", "sms", "email", "social_dm", "social_comment"],
        "active": True,
        "builtin": True,
    },
]

# Fingerprints (app.addon_brand.fingerprint) of the built-in call/message texts shipped before 2026-12-23,
# which pitched another business's offer. A company whose built-in row still holds one of them, unedited,
# gets the neutral text above on start-up; a row the company edited is left alone.
_LEGACY_BUILTINS: dict[str, tuple] = {
    "hormozi_pattern_interrupt": ("25e4256fc2e828eb5dc2385e", "e05061ee6a6ac38e2eac7fbb"),
    "hormozi_grand_slam": ("12fc01bca17508784325576f", "557cc71575a9c4928830edf8"),
    "hormozi_zero_risk": ("cf2b722e8c21f7421840dd4d", "03eea6d050d4b5d79eb56ce6"),
    "hormozi_social_proof": ("39a07b24d3c74e61945b7a95", "aea91ed21e9758803f853043"),
    "hormozi_direct_ask": ("490288a080c2b53188b42526", "195458d0c8179392ea1af5f1"),
}


def _fingerprint(text: str) -> str:
    import hashlib

    return hashlib.sha256(re.sub(r"\s+", " ", str(text or "").strip()).encode()).hexdigest()[:24]


def _normalize_saudi_text(text: str) -> str:
    if not text:
        return ""
    # Strictly enforce everyday Saudi ريال (never ريالاً / ريالا)
    t = re.sub(r"ريالاً|ريالا\b", "ريال", text)
    return re.sub(r"\s{2,}", " ", t).strip()


def _atomic_write_json(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class ABHormoziEngine:
    """Thread-safe Hormozi Persuasion + Auto-Winning A/B Testing Engine."""

    def __init__(self, data_dir: str):
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "ab_hormozi.db")
        self.settings_path = os.path.join(self.data_dir, "ab_hormozi_settings.json")
        self._lock = threading.RLock()
        self._init_db()
        self._load_or_init_settings()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS variants (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        angle TEXT NOT NULL,
                        label_en TEXT DEFAULT '',
                        call_script TEXT NOT NULL,
                        msg_script TEXT NOT NULL,
                        channels_json TEXT NOT NULL,
                        active INTEGER DEFAULT 1,
                        builtin INTEGER DEFAULT 0,
                        impressions INTEGER DEFAULT 0,
                        answered INTEGER DEFAULT 0,
                        held_15s INTEGER DEFAULT 0,
                        held_30s INTEGER DEFAULT 0,
                        held_60s INTEGER DEFAULT 0,
                        positive_reply INTEGER DEFAULT 0,
                        callback INTEGER DEFAULT 0,
                        meeting_booked INTEGER DEFAULT 0,
                        quick_hangup INTEGER DEFAULT 0,
                        total_duration_sec REAL DEFAULT 0.0,
                        updated_at REAL DEFAULT 0.0
                    );
                    CREATE TABLE IF NOT EXISTS events (
                        id TEXT PRIMARY KEY,
                        pick_id TEXT DEFAULT '',
                        variant_id TEXT NOT NULL,
                        channel TEXT NOT NULL,
                        phone TEXT DEFAULT '',
                        outcome TEXT DEFAULT '',
                        duration_sec REAL DEFAULT 0.0,
                        answered INTEGER DEFAULT 0,
                        held_15s INTEGER DEFAULT 0,
                        held_30s INTEGER DEFAULT 0,
                        held_60s INTEGER DEFAULT 0,
                        positive_reply INTEGER DEFAULT 0,
                        callback INTEGER DEFAULT 0,
                        meeting_booked INTEGER DEFAULT 0,
                        quick_hangup INTEGER DEFAULT 0,
                        voice_used TEXT DEFAULT '',
                        notes TEXT DEFAULT '',
                        created_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_events_variant ON events(variant_id);
                    CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at DESC);
                    """
                )
                now = time.time()
                for v in BUILTIN_VARIANTS:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO variants
                        (id, name, angle, label_en, call_script, msg_script, channels_json, active, builtin, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            v["id"],
                            v["name"],
                            v["angle"],
                            v["label_en"],
                            _normalize_saudi_text(v["call_script"]),
                            _normalize_saudi_text(v["msg_script"]),
                            json.dumps(v["channels"]),
                            1 if v.get("active", True) else 0,
                            1,
                            now,
                        ),
                    )
                self._refresh_legacy_builtins(conn, now)
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _refresh_legacy_builtins(conn: sqlite3.Connection, now: float) -> None:
        """Swap unedited built-in rows that still carry the old sample texts for the neutral ones."""
        by_id = {v["id"]: v for v in BUILTIN_VARIANTS}
        for vid, (old_call, old_msg) in _LEGACY_BUILTINS.items():
            row = conn.execute("SELECT call_script, msg_script FROM variants WHERE id = ?", (vid,)).fetchone()
            if not row:
                continue
            if _fingerprint(row["call_script"]) != old_call or _fingerprint(row["msg_script"]) != old_msg:
                continue
            v = by_id[vid]
            conn.execute(
                "UPDATE variants SET name=?, label_en=?, call_script=?, msg_script=?, updated_at=? WHERE id=?",
                (
                    v["name"],
                    v["label_en"],
                    _normalize_saudi_text(v["call_script"]),
                    _normalize_saudi_text(v["msg_script"]),
                    now,
                    vid,
                ),
            )

    def _discover_host_kb(self) -> dict[str, str]:
        kb = dict(DEFAULT_KB)
        host_settings = os.path.join(self.data_dir, "settings.json")
        if os.path.isfile(host_settings):
            try:
                with open(host_settings, encoding="utf-8", errors="ignore") as f:
                    s = json.load(f)
                if isinstance(s, dict):
                    if s.get("company"):
                        kb["company"] = str(s["company"]).strip()
                    if s.get("product"):
                        kb["product"] = str(s["product"]).strip()
                    if s.get("agent_name"):
                        kb["agent"] = str(s["agent_name"]).strip()
                    if s.get("offer"):
                        kb["offer"] = _normalize_saudi_text(str(s["offer"]).strip()[:200])
            except Exception:
                pass
        return kb

    def _load_or_init_settings(self) -> dict[str, Any]:
        with self._lock:
            if os.path.isfile(self.settings_path):
                try:
                    with open(self.settings_path, encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        merged = dict(DEFAULT_SETTINGS)
                        merged.update(data)
                        if not isinstance(merged.get("kb"), dict):
                            merged["kb"] = self._discover_host_kb()
                        return merged
                except Exception:
                    pass
            s = dict(DEFAULT_SETTINGS)
            s["kb"] = self._discover_host_kb()
            _atomic_write_json(self.settings_path, s)
            return s

    def get_settings(self) -> dict[str, Any]:
        return self._load_or_init_settings()

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            s = self._load_or_init_settings()
            if "enabled" in patch:
                s["enabled"] = bool(patch["enabled"])
            if "explore_rate" in patch:
                try:
                    s["explore_rate"] = max(0.05, min(0.50, float(patch["explore_rate"])))
                except (TypeError, ValueError):
                    pass
            if "min_samples_per_arm" in patch:
                try:
                    s["min_samples_per_arm"] = max(1, min(50, int(patch["min_samples_per_arm"])))
                except (TypeError, ValueError):
                    pass
            if "locked_variant_id" in patch:
                s["locked_variant_id"] = str(patch["locked_variant_id"] or "").strip()
            if isinstance(patch.get("kb"), dict):
                kb = _clean_kb(s.get("kb"))
                for k in ("company", "product", "agent", "offer"):
                    if k in patch["kb"] and patch["kb"][k] is not None:
                        kb[k] = _normalize_saudi_text(str(patch["kb"][k]).strip()[:240])
                s["kb"] = kb
            _atomic_write_json(self.settings_path, s)
            return s

    @staticmethod
    def _compute_metrics(row: dict[str, Any]) -> dict[str, Any]:
        imp = int(row.get("impressions") or 0)
        ans = int(row.get("answered") or 0)
        h15 = int(row.get("held_15s") or 0)
        h30 = int(row.get("held_30s") or 0)
        h60 = int(row.get("held_60s") or 0)
        pos = int(row.get("positive_reply") or 0)
        cb = int(row.get("callback") or 0)
        mtg = int(row.get("meeting_booked") or 0)
        qh = int(row.get("quick_hangup") or 0)
        dur = float(row.get("total_duration_sec") or 0.0)

        denom = max(1, imp)
        # Attention hold %: held >=15s or positive_reply over answered (or impressions if messaging)
        att_denom = max(1, ans if ans > 0 else imp)
        att_hits = max(h15, h30, h60) + pos
        attention_hold_pct = round(min(100.0, (att_hits / att_denom) * 100.0), 1) if imp > 0 else 0.0

        # Conversion %: positive_reply + callback + meeting_booked over impressions
        conv_hits = pos + cb + mtg
        conversion_pct = round(min(100.0, (conv_hits / denom) * 100.0), 1) if imp > 0 else 0.0
        answer_rate_pct = round(min(100.0, (ans / denom) * 100.0), 1) if imp > 0 else 0.0
        quick_hangup_pct = round(min(100.0, (qh / denom) * 100.0), 1) if imp > 0 else 0.0
        avg_duration_sec = round(dur / max(1, ans if ans > 0 else imp), 1) if imp > 0 else 0.0

        if imp == 0:
            score = 50.0
        else:
            # Weighted Attention & Conversion Score (0-100) with gentle Laplace smoothing
            smooth_denom = imp + 2.0
            att_signal = (0.35 * ans + 0.65 * h15 + 0.85 * h30 + 1.0 * h60) / (smooth_denom * 1.45)
            conv_signal = (0.7 * pos + 0.85 * cb + 1.3 * mtg) / (smooth_denom * 0.85)
            qh_penalty = (qh / smooth_denom) * 28.0
            raw = (min(1.0, att_signal) * 58.0) + (min(1.0, conv_signal) * 42.0) - qh_penalty + 12.0
            score = round(max(0.0, min(100.0, raw)), 1)

        # Beta posterior parameters for Thompson Sampling
        successes = 1.0 + 0.4 * ans + 0.8 * h15 + 1.2 * h30 + 1.6 * h60 + 2.0 * pos + 2.5 * cb + 4.0 * mtg
        failures = 1.0 + max(0.0, imp - (ans * 0.5 + pos + cb + mtg)) + 1.5 * qh

        return {
            **row,
            "channels": json.loads(row.get("channels_json") or '["call"]'),
            "active": bool(row.get("active", 1)),
            "builtin": bool(row.get("builtin", 0)),
            "attention_hold_pct": attention_hold_pct,
            "conversion_pct": conversion_pct,
            "answer_rate_pct": answer_rate_pct,
            "quick_hangup_pct": quick_hangup_pct,
            "avg_duration_sec": avg_duration_sec,
            "score": score,
            "_alpha": round(successes, 2),
            "_beta": round(failures, 2),
        }

    def list_variants(self, channel: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM variants ORDER BY builtin DESC, id ASC").fetchall()
                ]
            finally:
                conn.close()
        out = [self._compute_metrics(r) for r in rows]
        if channel:
            out = [v for v in out if channel in v["channels"] or "all" in v["channels"]]
        return out

    def _determine_winner(
        self, variants: list[dict[str, Any]], settings: dict[str, Any]
    ) -> dict[str, Any] | None:
        active = [v for v in variants if v["active"]]
        if not active:
            return None
        locked = settings.get("locked_variant_id") or ""
        if locked:
            for v in active:
                if v["id"] == locked:
                    return v
        # Highest score among tested variants (or highest score overall)
        tested = [v for v in active if v["impressions"] > 0]
        pool = tested if tested else active
        return max(
            pool,
            key=lambda v: (
                v["score"],
                v["conversion_pct"],
                v["attention_hold_pct"],
                v["impressions"],
            ),
        )

    def company_values(self, context: dict[str, Any] | None = None) -> dict[str, str]:
        """What {agent}/{company}/{product}/{offer} become: request context, then what the company typed
        in this add-on, then the company's own data (agent, name, website, products), then neutral words."""
        s = self._load_or_init_settings()
        kb = _clean_kb(s.get("kb"))
        ctx = context or {}
        kit = _kit()
        b = _brand()
        return {
            "agent": str(ctx.get("agent_name") or kb["agent"] or kit.get("agent_name") or "").strip(),
            "company": str(ctx.get("company") or kb["company"] or b["name"]).strip(),
            "product": str(ctx.get("product") or kb["product"] or b["domain"] or b["name"]).strip(),
            "offer": str(ctx.get("offer") or kb["offer"] or kit.get("offer_ar") or _GENERIC_OFFER_AR).strip(),
        }

    def render_script(
        self, variant: dict[str, Any], channel: str = "call", context: dict[str, Any] | None = None
    ) -> str:
        ctx = context or {}
        name_raw = str(ctx.get("lead_name") or ctx.get("name") or "").strip()
        vals = {"name": name_raw if name_raw else "يا غالي", **self.company_values(ctx)}
        tpl = variant["call_script"] if channel == "call" else variant["msg_script"]
        if not vals["agent"]:
            # No agent yet: "معك {agent} من {company}" reads "معك {company}".
            tpl = tpl.replace("{agent} من ", "").replace("{agent}", "")
        if not vals["company"]:
            tpl = tpl.replace(" من {company}", "").replace(" في {company}", "").replace(" مع {company}", "")
        for k, val in vals.items():
            tpl = tpl.replace("{" + k + "}", val)
        return _normalize_saudi_text(tpl)

    def pick_variant(
        self,
        channel: str = "call",
        context: dict[str, Any] | None = None,
        count_impression: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            settings = self._load_or_init_settings()
            variants = [v for v in self.list_variants(channel=channel) if v["active"]]
            if not variants:
                variants = [v for v in self.list_variants() if v["active"]]
            if not variants:
                raise ValueError("No active A/B variants available")

            locked = settings.get("locked_variant_id") or ""
            min_samples = int(settings.get("min_samples_per_arm") or 3)
            explore_rate = float(settings.get("explore_rate") or 0.20)
            winner = self._determine_winner(variants, settings)

            mode = "exploit_winner"
            chosen = winner or variants[0]

            if not settings.get("enabled", True):
                chosen = variants[0]
                mode = "disabled_default"
            elif locked and any(v["id"] == locked for v in variants):
                chosen = next(v for v in variants if v["id"] == locked)
                mode = "locked_winner"
            else:
                under_sampled = [v for v in variants if v["impressions"] < min_samples]
                if under_sampled:
                    # Round-robin warmup: pick least sampled arm
                    chosen = min(under_sampled, key=lambda v: (v["impressions"], v["id"]))
                    mode = "warmup_explore"
                else:
                    # Auto-winning 80/20 exploit/explore with Thompson Sampling for challengers
                    if random.random() < (1.0 - explore_rate) or len(variants) == 1:
                        chosen = winner or variants[0]
                        mode = "exploit_winner"
                    else:
                        challengers = [v for v in variants if v["id"] != (winner["id"] if winner else "")]
                        best_c = None
                        best_draw = -1.0
                        for c in challengers:
                            draw = random.betavariate(max(0.5, c["_alpha"]), max(0.5, c["_beta"]))
                            # Throttle persistently weak variants automatically
                            if c["impressions"] >= max(5, min_samples) and c["score"] < 25.0:
                                draw *= 0.45
                            if draw > best_draw:
                                best_draw = draw
                                best_c = c
                        chosen = best_c or challengers[0]
                        mode = "explore_challenger"

            pick_id = "ab_" + uuid.uuid4().hex[:10]
            if count_impression:
                conn = self._connect()
                try:
                    conn.execute(
                        "UPDATE variants SET impressions = impressions + 1, updated_at = ? WHERE id = ?",
                        (time.time(), chosen["id"]),
                    )
                    conn.commit()
                finally:
                    conn.close()

            script = self.render_script(chosen, channel=channel, context=context)
            return {
                "ok": True,
                "pick_id": pick_id,
                "channel": channel,
                "mode": mode,
                "is_winner": bool(winner and chosen["id"] == winner["id"]),
                "variant_id": chosen["id"],
                "variant_name": chosen["name"],
                "angle": chosen["angle"],
                "score": chosen["score"],
                "script": script,
            }

    def record_outcome(self, payload: dict[str, Any]) -> dict[str, Any]:
        variant_id = str(payload.get("variant_id") or "").strip()
        if not variant_id:
            return {"ok": False, "error": "variant_id is required"}

        channel = str(payload.get("channel") or "call").strip().lower()
        phone = str(payload.get("phone") or "").strip()[:32]
        duration_sec = float(payload.get("duration_sec") or 0.0)
        answered = 1 if payload.get("answered") else 0
        held_15s = 1 if (payload.get("held_15s") or (answered and duration_sec >= 15.0)) else 0
        held_30s = 1 if (payload.get("held_30s") or (answered and duration_sec >= 30.0)) else 0
        held_60s = 1 if (payload.get("held_60s") or (answered and duration_sec >= 60.0)) else 0
        positive_reply = 1 if payload.get("positive_reply") else 0
        callback = 1 if payload.get("callback") else 0
        meeting_booked = 1 if payload.get("meeting_booked") else 0
        quick_hangup = (
            1
            if (
                payload.get("quick_hangup")
                or (
                    answered
                    and 0 < duration_sec < 10.0
                    and not positive_reply
                    and not callback
                    and not meeting_booked
                )
            )
            else 0
        )
        outcome = str(payload.get("outcome") or ("answered" if answered else "no_answer")).strip()[:40]
        voice_used = str(payload.get("voice_used") or "").strip()[:80]
        notes = str(payload.get("notes") or "").strip()[:240]
        pick_id = str(payload.get("pick_id") or "").strip()[:40]
        increment_impression = 0 if payload.get("already_counted_impression") else 1

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("SELECT id FROM variants WHERE id = ?", (variant_id,)).fetchone()
                if not cur:
                    return {"ok": False, "error": f"Unknown variant_id: {variant_id}"}
                now = time.time()
                conn.execute(
                    """
                    UPDATE variants SET
                        impressions = impressions + ?,
                        answered = answered + ?,
                        held_15s = held_15s + ?,
                        held_30s = held_30s + ?,
                        held_60s = held_60s + ?,
                        positive_reply = positive_reply + ?,
                        callback = callback + ?,
                        meeting_booked = meeting_booked + ?,
                        quick_hangup = quick_hangup + ?,
                        total_duration_sec = total_duration_sec + ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        increment_impression,
                        answered,
                        held_15s,
                        held_30s,
                        held_60s,
                        positive_reply,
                        callback,
                        meeting_booked,
                        quick_hangup,
                        max(0.0, duration_sec),
                        now,
                        variant_id,
                    ),
                )
                ev_id = "ev_" + uuid.uuid4().hex[:10]
                conn.execute(
                    """
                    INSERT INTO events
                    (id, pick_id, variant_id, channel, phone, outcome, duration_sec, answered,
                     held_15s, held_30s, held_60s, positive_reply, callback, meeting_booked,
                     quick_hangup, voice_used, notes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev_id,
                        pick_id,
                        variant_id,
                        channel,
                        phone,
                        outcome,
                        max(0.0, duration_sec),
                        answered,
                        held_15s,
                        held_30s,
                        held_60s,
                        positive_reply,
                        callback,
                        meeting_booked,
                        quick_hangup,
                        voice_used,
                        notes,
                        now,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

        st = self.get_status()
        updated = next((v for v in st["variants"] if v["id"] == variant_id), None)
        return {
            "ok": True,
            "event_id": ev_id,
            "variant": updated,
            "winner": st["winner"],
        }

    def upsert_variant(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action") or "upsert").strip().lower()
        vid = str(payload.get("id") or "").strip()

        with self._lock:
            conn = self._connect()
            try:
                if action == "delete" and vid:
                    row = conn.execute("SELECT builtin FROM variants WHERE id = ?", (vid,)).fetchone()
                    if not row:
                        return {"ok": False, "error": "Variant not found"}
                    if row["builtin"]:
                        conn.execute(
                            "UPDATE variants SET active = 0, updated_at = ? WHERE id = ?",
                            (time.time(), vid),
                        )
                    else:
                        conn.execute("DELETE FROM variants WHERE id = ?", (vid,))
                    conn.commit()
                    return {"ok": True, "deleted": vid}

                if action == "toggle_active" and vid:
                    active = 1 if payload.get("active", True) else 0
                    conn.execute(
                        "UPDATE variants SET active = ?, updated_at = ? WHERE id = ?",
                        (active, time.time(), vid),
                    )
                    conn.commit()
                    return {"ok": True, "id": vid, "active": bool(active)}

                name = str(payload.get("name") or "").strip()[:80]
                call_script = _normalize_saudi_text(str(payload.get("call_script") or "").strip()[:500])
                msg_script = _normalize_saudi_text(
                    str(payload.get("msg_script") or call_script).strip()[:500]
                )
                if not name or not call_script:
                    return {"ok": False, "error": "name and call_script are required"}

                if not vid:
                    vid = "custom_" + uuid.uuid4().hex[:8]
                angle = str(payload.get("angle") or "custom").strip()[:40]
                label_en = str(payload.get("label_en") or name).strip()[:80]
                channels = payload.get("channels") or [
                    "call",
                    "whatsapp",
                    "sms",
                    "email",
                    "social_dm",
                    "social_comment",
                ]
                if not isinstance(channels, list):
                    channels = ["call"]
                active = 1 if payload.get("active", True) else 0
                now = time.time()

                existing = conn.execute("SELECT id FROM variants WHERE id = ?", (vid,)).fetchone()
                if existing:
                    conn.execute(
                        """
                        UPDATE variants SET name=?, angle=?, label_en=?, call_script=?, msg_script=?,
                        channels_json=?, active=?, updated_at=? WHERE id=?
                        """,
                        (
                            name,
                            angle,
                            label_en,
                            call_script,
                            msg_script,
                            json.dumps(channels),
                            active,
                            now,
                            vid,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO variants
                        (id, name, angle, label_en, call_script, msg_script, channels_json, active, builtin, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            vid,
                            name,
                            angle,
                            label_en,
                            call_script,
                            msg_script,
                            json.dumps(channels),
                            active,
                            now,
                        ),
                    )
                conn.commit()
            finally:
                conn.close()
        return {"ok": True, "id": vid, "status": self.get_status()}

    def reset_metrics(self, variant_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                if variant_id:
                    conn.execute(
                        """
                        UPDATE variants SET impressions=0, answered=0, held_15s=0, held_30s=0, held_60s=0,
                        positive_reply=0, callback=0, meeting_booked=0, quick_hangup=0, total_duration_sec=0.0,
                        updated_at=? WHERE id=?
                        """,
                        (time.time(), variant_id),
                    )
                    conn.execute("DELETE FROM events WHERE variant_id = ?", (variant_id,))
                else:
                    conn.execute(
                        """
                        UPDATE variants SET impressions=0, answered=0, held_15s=0, held_30s=0, held_60s=0,
                        positive_reply=0, callback=0, meeting_booked=0, quick_hangup=0, total_duration_sec=0.0,
                        updated_at=?
                        """,
                        (time.time(),),
                    )
                    conn.execute("DELETE FROM events")
                conn.commit()
            finally:
                conn.close()
        return {"ok": True, "status": self.get_status()}

    def _company_status(self) -> dict[str, Any]:
        """What the scripts use when the A/B settings are left empty, and where to fill what is missing."""
        kit = _kit()
        vals = self.company_values()
        return {
            "has_products": bool(kit.get("has_products")),
            "has_agent": bool(kit.get("has_agent")),
            "setup_href": kit.get("setup_href") or "/workspace",
            "agent_href": kit.get("agent_href") or "/agent-studio",
            "effective": vals,
        }

    def get_status(self) -> dict[str, Any]:
        settings = self._load_or_init_settings()
        variants = self.list_variants()
        winner = self._determine_winner(variants, settings)
        winner_id = winner["id"] if winner else ""

        ranked = sorted(
            variants,
            key=lambda v: (
                1 if v["id"] == winner_id else 0,
                v["active"],
                v["score"],
                v["impressions"],
            ),
            reverse=True,
        )
        total_impressions = sum(v["impressions"] for v in variants)
        total_answered = sum(v["answered"] for v in variants)
        total_conversions = sum(v["positive_reply"] + v["callback"] + v["meeting_booked"] for v in variants)

        for v in ranked:
            v["is_winner"] = v["id"] == winner_id
            v["is_locked"] = v["id"] == (settings.get("locked_variant_id") or "")
            v.pop("_alpha", None)
            v.pop("_beta", None)

        with self._lock:
            conn = self._connect()
            try:
                recent = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id, variant_id, channel, phone, outcome, duration_sec, answered, held_15s, positive_reply, callback, meeting_booked, voice_used, created_at FROM events ORDER BY created_at DESC LIMIT 20"
                    ).fetchall()
                ]
            finally:
                conn.close()

        return {
            "ok": True,
            "enabled": bool(settings.get("enabled", True)),
            "explore_rate": float(settings.get("explore_rate", 0.20)),
            "exploit_rate": round(1.0 - float(settings.get("explore_rate", 0.20)), 2),
            "min_samples_per_arm": int(settings.get("min_samples_per_arm", 3)),
            "locked_variant_id": settings.get("locked_variant_id") or "",
            "kb": _clean_kb(settings.get("kb")),
            "company": self._company_status(),
            "winner": {
                "id": winner["id"],
                "name": winner["name"],
                "angle": winner["angle"],
                "score": winner["score"],
                "attention_hold_pct": winner["attention_hold_pct"],
                "conversion_pct": winner["conversion_pct"],
                "locked": bool(settings.get("locked_variant_id") == winner["id"]),
            }
            if winner
            else None,
            "totals": {
                "impressions": total_impressions,
                "answered": total_answered,
                "conversions": total_conversions,
                "active_variants": sum(1 for v in variants if v["active"]),
            },
            "variants": ranked,
            "recent_events": recent,
        }
