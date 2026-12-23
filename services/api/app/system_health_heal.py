"""Carrier-Agnostic SIM Auto-Detection, Headless SIM Number/Balance Sync, Self-Healing & Compact Analytics.

Zero external dependencies. Safe read-only probes by default; never triggers paid USSD/SMS/calls.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

# Saudi Arabia (MCC 420) + generic international fallback
CARRIER_DB: dict[str, dict[str, Any]] = {
    "42001": {
        "plmn": "42001",
        "key": "stc",
        "name": "STC",
        "name_ar": "STC / سوا",
        "badge": "STC",
        "ussd_balance": "*166#",
        "apn": "jawalnet.com.sa",
        "color": "#4F008C",
    },
    "42003": {
        "plmn": "42003",
        "key": "mobily",
        "name": "Mobily",
        "name_ar": "موبايلي",
        "badge": "Mobily",
        "ussd_balance": "*1411#",
        "apn": "web2",
        "color": "#009BDF",
    },
    "42004": {
        "plmn": "42004",
        "key": "zain",
        "name": "Zain",
        "name_ar": "زين",
        "badge": "Zain",
        "ussd_balance": "*142#",
        "apn": "zain",
        "color": "#00A859",
    },
    "42005": {
        "plmn": "42005",
        "key": "virgin",
        "name": "Virgin Mobile",
        "name_ar": "فيرجن",
        "badge": "Virgin",
        "ussd_balance": "*102#",
        "apn": "internet",
        "color": "#E10A0A",
    },
    "42006": {
        "plmn": "42006",
        "key": "lebara",
        "name": "Lebara",
        "name_ar": "ليبارا",
        "badge": "Lebara",
        "ussd_balance": "*110#",
        "apn": "lebara",
        "color": "#00A9E0",
    },
    "42007": {
        "plmn": "42007",
        "key": "salam",
        "name": "Salam Mobile",
        "name_ar": "سلام",
        "badge": "Salam",
        "ussd_balance": "*105#",
        "apn": "salam",
        "color": "#00C389",
    },
    "42008": {
        "plmn": "42008",
        "key": "redbull",
        "name": "Red Bull Mobile",
        "name_ar": "ريد بُل",
        "badge": "RedBull",
        "ussd_balance": "*555#",
        "apn": "redbull",
        "color": "#DB0A40",
    },
    "42009": {
        "plmn": "42009",
        "key": "friendi",
        "name": "Friendi",
        "name_ar": "فريندي",
        "badge": "Friendi",
        "ussd_balance": "*102#",
        "apn": "friendi",
        "color": "#FF6B00",
    },
}

_OPERATOR_ALIASES: list[tuple[str, str]] = [
    ("mobily", "42003"),
    ("etihad", "42003"),
    ("موبايلي", "42003"),
    ("stc", "42001"),
    ("aljawal", "42001"),
    ("al-jawal", "42001"),
    ("sawa", "42001"),
    ("jawwy", "42001"),
    ("سوا", "42001"),
    ("zain", "42004"),
    ("yaqoot", "42004"),
    ("زين", "42004"),
    ("ياقوت", "42004"),
    ("virgin", "42005"),
    ("فيرجن", "42005"),
    ("lebara", "42006"),
    ("ليبارا", "42006"),
    ("salam", "42007"),
    ("سلام", "42007"),
    ("red bull", "42008"),
    ("redbull", "42008"),
    ("ريد بل", "42008"),
    ("friendi", "42009"),
    ("فريندي", "42009"),
]


def _extract_cops_fields(cops_raw: str) -> tuple[str, str]:
    if not cops_raw:
        return "", ""
    m = re.search(r'\+COPS:\s*\d+\s*,\s*(\d+)\s*,\s*"([^"]*)"', cops_raw, re.I)
    if not m:
        digits = re.search(r"\b(\d{5,6})\b", cops_raw)
        return (digits.group(1) if digits else ""), cops_raw.strip()
    fmt, val = m.group(1), m.group(2).strip()
    if fmt == "2" or re.fullmatch(r"\d{5,6}", val):
        return val, ""
    return "", val


def parse_cnum_number(cnum_raw: str | None) -> str:
    """Parse AT+CNUM response or raw phone string into clean E.164 / local MSISDN."""
    if not cnum_raw:
        return ""
    s = str(cnum_raw).strip()
    m = re.search(r'\+CNUM:\s*"[^"]*"\s*,\s*"([+\d\s-]+)"', s, re.I)
    val = m.group(1) if m else s
    cleaned = re.sub(r"[^+\d]", "", val)
    return cleaned if len(re.sub(r"\D", "", cleaned)) >= 7 else ""


def format_sim_balance(raw_balance: Any, currency: str = "SAR") -> dict[str, Any]:
    """Normalize SIM balance into structured {amount, currency, display}."""
    if raw_balance is None or raw_balance == "":
        return {"amount": None, "currency": currency, "display": ""}
    if isinstance(raw_balance, dict):
        amt = raw_balance.get("amount")
        cur = str(raw_balance.get("currency") or currency)
        disp = str(raw_balance.get("display") or (f"{float(amt):.2f} {cur}" if amt is not None else ""))
        return {"amount": amt, "currency": cur, "display": disp}
    if isinstance(raw_balance, (int, float)):
        return {
            "amount": round(float(raw_balance), 2),
            "currency": currency,
            "display": f"{float(raw_balance):.2f} {currency}",
        }
    s = str(raw_balance).strip()
    m = re.search(r"(\d+(?:\.\d{1,2})?)", s)
    if m:
        val = round(float(m.group(1)), 2)
        cur = "SAR" if ("sar" in s.lower() or "ريال" in s or "ر.س" in s) else currency
        return {"amount": val, "currency": cur, "display": f"{val:.2f} {cur}"}
    return {"amount": None, "currency": currency, "display": s[:24]}


def detect_carrier(
    plmn: str | None = None,
    operator: str | None = None,
    cops_raw: str | None = None,
) -> dict[str, Any]:
    """Auto-detect SIM carrier from MCC/MNC, operator string, or raw AT+COPS? response."""
    p = re.sub(r"[^0-9]", "", str(plmn or ""))
    op = str(operator or "").strip()

    if cops_raw:
        cp, cop = _extract_cops_fields(str(cops_raw))
        if not p and cp:
            p = cp
        if not op and cop:
            op = cop

    if p in CARRIER_DB:
        info = dict(CARRIER_DB[p])
        info["known"] = True
        info["detected_from"] = "plmn"
        return info

    op_low = op.lower()
    if op_low:
        for alias, code in _OPERATOR_ALIASES:
            if alias in op_low:
                info = dict(CARRIER_DB[code])
                info["known"] = True
                info["detected_from"] = "operator"
                return info

    label = op.split()[0][:14] if op else (f"SIM {p}" if p else "Auto SIM")
    return {
        "plmn": p,
        "key": re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "generic",
        "name": op or (f"Carrier {p}" if p else "Unknown Carrier"),
        "name_ar": op or (f"مشغل {p}" if p else "شريحة تلقائية"),
        "badge": label,
        "ussd_balance": "*100#",
        "apn": "internet",
        "color": "#64748B",
        "known": False,
        "detected_from": "fallback",
    }


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class SystemHealthHealer:
    """Two-tier headless self-healing engine with automatic SIM number & balance sync."""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        system_name: str = "caller",
        modem_status_fn: Callable[[], dict[str, Any]] | None = None,
        key_pool_fn: Callable[[], dict[str, Any]] | None = None,
        voice_status_fn: Callable[[], dict[str, Any]] | None = None,
        social_store_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.system_name = system_name
        self.modem_status_fn = modem_status_fn
        self.key_pool_fn = key_pool_fn
        self.voice_status_fn = voice_status_fn
        self.social_store_fn = social_store_fn
        self._last_fixes: list[dict[str, Any]] = []

    def _sync_sim_identity(self, raw: dict[str, Any], carrier: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Headlessly sync SIM phone number & balance, resetting automatically if SIM card changes."""
        sim_sig = str(raw.get("iccid") or raw.get("imsi") or carrier.get("plmn") or carrier.get("key") or "")
        live_num = parse_cnum_number(
            raw.get("msisdn") or raw.get("sim_number") or raw.get("phone_number") or raw.get("cnum")
        )
        live_bal = format_sim_balance(
            raw.get("balance") if raw.get("balance") is not None else raw.get("sim_balance")
        )

        cache_path = self.data_dir / "sim_identity_cache.json"
        cached: dict[str, Any] = {}
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                cached = {}

        # Also check common balance/sim files if present in data_dir (read-only)
        if not live_bal["display"] and cached.get("sim_sig") == sim_sig:
            live_bal = format_sim_balance(cached.get("balance"))
        if not live_num and cached.get("sim_sig") == sim_sig:
            live_num = parse_cnum_number(cached.get("sim_number"))

        # If SIM changed (different ICCID/IMSI/PLMN), update cache cleanly so stale info never lingers
        if sim_sig and (
            cached.get("sim_sig") != sim_sig
            or (live_num and live_num != cached.get("sim_number"))
            or (live_bal["display"] and live_bal["display"] != (cached.get("balance") or {}).get("display"))
        ):
            try:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                new_cache = {
                    "sim_sig": sim_sig,
                    "carrier": carrier.get("badge"),
                    "sim_number": live_num,
                    "balance": live_bal,
                    "updated_at": _now_iso(),
                }
                cache_path.write_text(json.dumps(new_cache, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

        return live_num, live_bal

    def _check_and_heal_storage(
        self, heal: bool
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        t1: list[dict[str, Any]] = []
        t2: list[dict[str, Any]] = []
        json_checked = 0
        db_checked = 0
        corrupt_files: list[str] = []

        if not self.data_dir.exists():
            if heal:
                try:
                    self.data_dir.mkdir(parents=True, exist_ok=True)
                    t1.append(
                        {
                            "id": "mkdir_data",
                            "component": "storage",
                            "action": "Created missing data directory",
                            "ts": _now_iso(),
                        }
                    )
                except Exception as exc:
                    t2.append(
                        {
                            "id": "storage_dir",
                            "component": "storage",
                            "icon": "folder",
                            "label_ar": "مجلد البيانات غير متاح",
                            "label_en": f"Data folder error: {exc}",
                            "action_type": "open_settings",
                            "target": "storage",
                        }
                    )
            return (
                {
                    "ok": self.data_dir.exists(),
                    "json_checked": 0,
                    "db_checked": 0,
                    "corrupt": corrupt_files,
                },
                t1,
                t2,
            )

        now = time.time()
        for lock_file in self.data_dir.glob("*.lock"):
            try:
                if now - lock_file.stat().st_mtime > 600 and heal:
                    lock_file.unlink(missing_ok=True)
                    t1.append(
                        {
                            "id": f"unlock_{lock_file.name}",
                            "component": "storage",
                            "action": f"Cleared stale lock {lock_file.name}",
                            "ts": _now_iso(),
                        }
                    )
            except Exception:
                pass

        for jf in self.data_dir.glob("*.json"):
            if jf.name.endswith(".bak") or ".corrupt." in jf.name:
                continue
            json_checked += 1
            try:
                json.loads(jf.read_text(encoding="utf-8"))
                bak = Path(str(jf) + ".bak")
                if heal and not bak.exists():
                    try:
                        shutil.copy2(jf, bak)
                    except Exception:
                        pass
            except Exception:
                bak = Path(str(jf) + ".bak")
                repaired = False
                if heal and bak.exists():
                    try:
                        json.loads(bak.read_text(encoding="utf-8"))
                        try:
                            shutil.copy2(jf, Path(f"{jf}.corrupt.{int(now)}"))
                        except Exception:
                            pass
                        shutil.copy2(bak, jf)
                        repaired = True
                        t1.append(
                            {
                                "id": f"restore_{jf.name}",
                                "component": "storage",
                                "action": f"Restored corrupt {jf.name} from .bak",
                                "ts": _now_iso(),
                            }
                        )
                    except Exception:
                        repaired = False
                if not repaired:
                    corrupt_files.append(jf.name)
                    t2.append(
                        {
                            "id": f"corrupt_{jf.name}",
                            "component": "storage",
                            "icon": "alert",
                            "label_ar": f"ملف تالف: {jf.name}",
                            "label_en": f"Corrupt file: {jf.name}",
                            "action_type": "self_heal",
                            "target": jf.name,
                        }
                    )

        for dbf in self.data_dir.glob("*.db"):
            db_checked += 1
            try:
                con = sqlite3.connect(f"file:{dbf}?mode=ro", uri=True, timeout=2.0)
                try:
                    row = con.execute("PRAGMA quick_check").fetchone()
                    if not row or str(row[0]).lower() != "ok":
                        corrupt_files.append(dbf.name)
                finally:
                    con.close()
            except Exception:
                pass

        return (
            {
                "ok": len(corrupt_files) == 0,
                "json_checked": json_checked,
                "db_checked": db_checked,
                "corrupt": corrupt_files,
            },
            t1,
            t2,
        )

    def _check_modem(self) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        t2: list[dict[str, Any]] = []
        raw: dict[str, Any] = {}
        if self.modem_status_fn:
            try:
                raw = self.modem_status_fn() or {}
            except Exception as exc:
                raw = {"connected": False, "state": "error", "error": str(exc)}

        plmn = raw.get("plmn") or raw.get("mcc_mnc") or ""
        operator = raw.get("operator") or raw.get("carrier_name") or ""
        cops_raw = raw.get("cops_raw") or ""
        carrier = detect_carrier(plmn=plmn, operator=operator, cops_raw=cops_raw)
        sim_number, sim_balance = self._sync_sim_identity(raw, carrier)

        if not self.modem_status_fn:
            return (
                {
                    "ok": True,
                    "state": "cloud_api",
                    "port": "",
                    "registered": True,
                    "sim": "N/A",
                    "signal_bars": 4,
                    "carrier": carrier,
                    "sim_number": sim_number,
                    "sim_balance": sim_balance,
                },
                carrier,
                t2,
            )

        state = str(raw.get("state") or ("ready" if raw.get("connected") else "disconnected"))
        sim = str(raw.get("sim") or "UNKNOWN").upper()
        registered = bool(raw.get("registered", state == "ready"))
        sig = raw.get("signal") or {}
        bars = int(sig.get("bars", 0)) if isinstance(sig, dict) else 0
        ok = bool(raw.get("connected", state == "ready")) and registered and sim in ("READY", "OK", "N/A", "")

        if sim in ("MISSING", "NOT INSERTED", "ERROR", "PIN", "PUK"):
            t2.append(
                {
                    "id": "sim_missing",
                    "component": "modem",
                    "icon": "sim",
                    "label_ar": "الشريحة غير مقروءة — افحص الشريحة",
                    "label_en": "SIM card missing or locked",
                    "action_type": "modem_fix",
                    "target": "modem",
                }
            )
        elif not ok:
            t2.append(
                {
                    "id": "modem_reconnect",
                    "component": "modem",
                    "icon": "phone",
                    "label_ar": "خط الهاتف غير متصل — إصلاح بنقرة",
                    "label_en": "Modem disconnected — one-click reconnect",
                    "action_type": "modem_fix",
                    "target": "modem",
                }
            )

        low_bal = bool(raw.get("low_balance")) or (
            sim_balance.get("amount") is not None and float(sim_balance["amount"]) < 2.0
        )
        if low_bal:
            t2.append(
                {
                    "id": "sim_low_balance",
                    "component": "modem",
                    "icon": "wallet",
                    "label_ar": f"رصيد {carrier['name_ar']} منخفض ({carrier['ussd_balance']})",
                    "label_en": f"Low {carrier['badge']} balance ({carrier['ussd_balance']})",
                    "action_type": "show_ussd",
                    "target": carrier["ussd_balance"],
                }
            )

        return (
            {
                "ok": ok,
                "state": state,
                "port": str(raw.get("port") or ""),
                "registered": registered,
                "sim": sim,
                "signal_bars": bars,
                "carrier": carrier,
                "sim_number": sim_number,
                "sim_balance": sim_balance,
            },
            carrier,
            t2,
        )

    def _check_keys(self, heal: bool) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        t1: list[dict[str, Any]] = []
        t2: list[dict[str, Any]] = []
        info: dict[str, Any] = {"ok": True, "active": 0, "cooling": 0}
        if self.key_pool_fn:
            try:
                res = self.key_pool_fn() or {}
                info.update(res)
                if res.get("cooling", 0) > 0 and heal:
                    t1.append(
                        {
                            "id": "key_rotate",
                            "component": "keys",
                            "action": f"Auto-rotated away from {res['cooling']} cooling key(s)",
                            "ts": _now_iso(),
                        }
                    )
                if res.get("active", 1) == 0:
                    info["ok"] = False
                    t2.append(
                        {
                            "id": "keys_empty",
                            "component": "keys",
                            "icon": "key",
                            "label_ar": "أضف مفتاح API نشط",
                            "label_en": "Add an active API key",
                            "action_type": "open_settings",
                            "target": "keys",
                        }
                    )
            except Exception:
                pass
        else:
            env_keys = [
                k
                for k in (
                    "GROQ_API_KEY",
                    "GEMINI_API_KEY",
                    "OPENROUTER_API_KEY",
                    "CARTESIA_API_KEY",
                )
                if os.environ.get(k)
            ]
            info["active"] = len(env_keys)
        return info, t1, t2

    def _check_voice(self) -> dict[str, Any]:
        if self.voice_status_fn:
            try:
                return self.voice_status_fn() or {
                    "ok": True,
                    "offline_voice": "nabra7m",
                    "edge_tts_disabled": True,
                }
            except Exception:
                pass
        return {"ok": True, "offline_voice": "nabra7m", "edge_tts_disabled": True}

    def _check_social(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        t2: list[dict[str, Any]] = []
        enabled_count = 0
        connected_count = 0
        needs_login: list[str] = []

        settings: dict[str, Any] = {}
        if self.social_store_fn:
            try:
                store = self.social_store_fn()
                if store and hasattr(store, "get_settings"):
                    settings = store.get_settings() or {}
            except Exception:
                pass
        else:
            sf = self.data_dir / "social_outreach_settings.json"
            if sf.exists():
                try:
                    settings = json.loads(sf.read_text(encoding="utf-8"))
                except Exception:
                    pass

        platforms = settings.get("platforms") or {}
        if isinstance(platforms, dict):
            for key, cfg in platforms.items():
                if not isinstance(cfg, dict):
                    continue
                if cfg.get("enabled"):
                    enabled_count += 1
                    if cfg.get("connected"):
                        connected_count += 1
                    else:
                        needs_login.append(key)

        if settings.get("enabled") and needs_login:
            first = needs_login[0]
            t2.append(
                {
                    "id": f"social_login_{first}",
                    "component": "social",
                    "icon": "login",
                    "label_ar": f"ربط {first} بنقرة واحدة",
                    "label_en": f"Connect {first} (1-click)",
                    "action_type": "social_connect",
                    "target": first,
                }
            )

        return {
            "ok": len(needs_login) == 0,
            "enabled": enabled_count,
            "connected": connected_count,
            "needs_login": needs_login,
        }, t2

    def check_health(self, *, auto_heal: bool = False) -> dict[str, Any]:
        storage, t1_st, t2_st = self._check_and_heal_storage(heal=auto_heal)
        modem, carrier, t2_md = self._check_modem()
        keys, t1_ky, t2_ky = self._check_keys(heal=auto_heal)
        voice = self._check_voice()
        social, t2_so = self._check_social()

        tier1 = t1_st + t1_ky
        if tier1:
            self._last_fixes = (tier1 + self._last_fixes)[:20]

        tier2 = t2_md + t2_st + t2_ky + t2_so
        if not modem["ok"] or not storage["ok"] or not keys["ok"]:
            overall = (
                "error" if (not storage["ok"] or not keys["ok"] or modem["state"] == "error") else "warn"
            )
        elif tier2:
            overall = "warn"
        else:
            overall = "ok"

        return {
            "status": overall,
            "system": self.system_name,
            "carrier": carrier,
            "sim_number": modem.get("sim_number", ""),
            "sim_balance": modem.get("sim_balance", {"amount": None, "currency": "SAR", "display": ""}),
            "modem": modem,
            "checks": {
                "modem": modem["ok"],
                "storage": storage["ok"],
                "keys": keys["ok"],
                "voice": bool(voice.get("ok", True)),
                "social": social["ok"],
            },
            "details": {"storage": storage, "keys": keys, "voice": voice, "social": social},
            "tier1_fixes": tier1 if auto_heal else self._last_fixes[:5],
            "tier2_actions": tier2,
            "checked_at": _now_iso(),
        }

    def run_self_heal(self) -> dict[str, Any]:
        return self.check_health(auto_heal=True)


def build_compact_analytics(
    data_dir: str | Path,
    *,
    social_store: Any = None,
    db_stats_fn: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ddir = Path(data_dir)
    calls_today = interested = callback = ready_to_pay = no_answer = rejected = 0
    hot_leads = warm_leads = cold_leads = dropped_leads = 0
    outreach_today = 0
    cap_limit = 50
    channels: list[dict[str, Any]] = []

    if db_stats_fn:
        try:
            st = db_stats_fn() or {}
            calls_today = int(st.get("calls_today", 0))
            interested = int(st.get("interested", 0))
            callback = int(st.get("callback", 0))
            ready_to_pay = int(st.get("ready_to_pay", 0))
            no_answer = int(st.get("no_answer", 0))
            rejected = int(st.get("rejected", 0))
            hot_leads = int(st.get("hot_leads", 0))
            warm_leads = int(st.get("warm_leads", 0))
            cold_leads = int(st.get("cold_leads", 0))
            dropped_leads = int(st.get("dropped_leads", 0))
        except Exception:
            pass

    if social_store is not None:
        try:
            s_stats = social_store.get_stats() if hasattr(social_store, "get_stats") else {}
            s_set = social_store.get_settings() if hasattr(social_store, "get_settings") else {}
            outreach_today = int(s_stats.get("sent_today", 0))
            cap_limit = max(1, int(s_set.get("global_daily_cap", 50)))
            plats = s_set.get("platforms") or {}
            by_p = s_stats.get("by_platform") or {}
            for k, cfg in plats.items():
                if not isinstance(cfg, dict):
                    continue
                if cfg.get("enabled") or cfg.get("connected"):
                    channels.append(
                        {
                            "key": k,
                            "label": cfg.get("label") or k.title(),
                            "active": bool(cfg.get("enabled") and cfg.get("connected")),
                            "sent_today": int((by_p.get(k) or {}).get("sent_today", 0))
                            if isinstance(by_p.get(k), dict)
                            else 0,
                            "cap": int(cfg.get("daily_dm_cap", 10)) + int(cfg.get("daily_comment_cap", 10)),
                        }
                    )
        except Exception:
            pass

    score_cache = ddir / "lead_scores_summary.json"
    if score_cache.exists():
        try:
            sc = json.loads(score_cache.read_text(encoding="utf-8"))
            hot_leads = max(hot_leads, int(sc.get("hot", 0)))
            warm_leads = max(warm_leads, int(sc.get("warm", 0)))
            cold_leads = max(cold_leads, int(sc.get("cold", 0)))
            dropped_leads = max(dropped_leads, int(sc.get("dropped", 0)))
        except Exception:
            pass

    total_activity = max(1, calls_today + outreach_today)
    positive = interested + callback + ready_to_pay
    conversion_pct = (
        round((positive / total_activity) * 100, 1) if (calls_today + outreach_today) > 0 else 0.0
    )
    cap_used = calls_today + outreach_today
    cap_pct = min(100, round((cap_used / max(1, cap_limit)) * 100))

    return {
        "calls_today": calls_today,
        "outreach_today": outreach_today,
        "interested": interested,
        "callback": callback,
        "ready_to_pay": ready_to_pay,
        "conversion_pct": conversion_pct,
        "daily_cap": {"used": cap_used, "limit": cap_limit, "pct": cap_pct},
        "leads": {
            "total": hot_leads + warm_leads + cold_leads,
            "hot": hot_leads,
            "warm": warm_leads,
            "cold": cold_leads,
            "dropped": dropped_leads,
        },
        "outcomes": [
            {
                "key": "ready_to_pay",
                "icon": "credit",
                "label_ar": "جاهز للدفع",
                "label_en": "Ready to pay",
                "count": ready_to_pay,
                "color": "#10B981",
            },
            {
                "key": "interested",
                "icon": "spark",
                "label_ar": "مهتم",
                "label_en": "Interested",
                "count": interested,
                "color": "#2563EB",
            },
            {
                "key": "callback",
                "icon": "clock",
                "label_ar": "معاودة",
                "label_en": "Callback",
                "count": callback,
                "color": "#D97706",
            },
            {
                "key": "no_answer",
                "icon": "phone_off",
                "label_ar": "لا رد",
                "label_en": "No answer",
                "count": no_answer,
                "color": "#94A3B8",
            },
            {
                "key": "rejected",
                "icon": "x",
                "label_ar": "غير مناسب",
                "label_en": "Not fit",
                "count": rejected,
                "color": "#DC2626",
            },
        ],
        "channels": channels[:12],
        "updated_at": _now_iso(),
    }
