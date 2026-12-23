"""Inbound DTMF keypad routing menu & fast direct call forwarding (default OFF).

HARD SAFETY RULES:
- Default OFF (enabled=false, direct_forwarding.enabled=false, dtmf_menu.enabled=false).
- NEVER opens COM12 or any serial port! Generates safe GSM AT+CCFC / AT+CHLD
  command plans to hand to the active system's modem layer ONLY when enabled,
  and supports safe dry-run simulation via POST /api/addons/dtmf/simulate.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import UTC, datetime
from typing import Any

_LOCK = threading.RLock()

_CCFC_REASONS = {
    "unconditional": 0,
    "busy": 1,
    "no_answer": 2,
    "not_reachable": 3,
}

_DEFAULT_GREETING = (
    "أهلا وسهلا، حيّاك الله! "
    "اضغط 1 للمبيعات والمساعد الذكي، "
    "اضغط 2 لخدمة العملاء والتحويل المباشر، "
    "اضغط 3 لترك طلب معاودة اتصال، "
    "أو 0 لإعادة القائمة."
)


def _greeting(dm: dict[str, Any]) -> str:
    """The menu greeting; the built-in one welcomes the caller to the company by its own name."""
    text = str(dm.get("greeting_text") or _DEFAULT_GREETING)
    if text.strip() != _DEFAULT_GREETING.strip():
        return text  # the company's own greeting wins
    try:
        from app.addon_brand import current_brand

        name = str(current_brand().get("name") or "").strip()
    except Exception:
        name = ""
    return text.replace("أهلا وسهلا،", f"أهلا وسهلا في {name}،", 1) if name else text


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def normalize_phone(phone: str) -> str:
    raw = str(phone or "").strip()
    if not raw:
        return ""
    keep_plus = raw.startswith("+")
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
        keep_plus = True
    if digits.startswith("05") and len(digits) == 10:
        return "+966" + digits[1:]
    if digits.startswith("5") and len(digits) == 9:
        return "+966" + digits
    if digits.startswith("966") and len(digits) == 12:
        return "+" + digits
    return ("+" if keep_plus else "") + digits


def build_at_ccfc_commands(enabled: bool, mode: str = "unconditional", target_number: str = "") -> list[str]:
    """Build standard 3GPP TS 27.007 AT+CCFC call-forwarding commands (never opens serial)."""
    reason = _CCFC_REASONS.get(str(mode or "unconditional").lower(), 0)
    if not enabled:
        # Mode 4 = erase forwarding for voice class (1)
        return [f"AT+CCFC={reason},4,,,1"]
    norm = normalize_phone(target_number)
    if not norm:
        raise ValueError("target_number is required when direct forwarding is enabled")
    num_type = 145 if norm.startswith("+") else 129
    # Mode 3 = register & activate forwarding for voice class (1)
    return [f'AT+CCFC={reason},3,"{norm}",{num_type},1']


def build_human_transfer_plan(
    target_number: str, caller_number: str = "", strategy: str = "chld_merge_with_bridge_fallback"
) -> dict[str, Any]:
    """Build the fastest EC25 + Saudi carrier human transfer/merge execution plan."""
    norm_target = normalize_phone(target_number)
    norm_caller = normalize_phone(caller_number)
    if not norm_target:
        return {
            "ready": False,
            "error": "No human support phone number configured yet. Set human_support_number in DTMF settings.",
            "at_sequence": [],
            "fallback": "callback_queue",
        }
    return {
        "ready": True,
        "strategy": strategy,
        "target_number": norm_target,
        "caller_number": norm_caller,
        "primary_method": "ec25_at_chld_conference_merge",
        "at_sequence": [
            {"step": 1, "cmd": "AT+CHLD=2", "purpose": "Place inbound caller on hold"},
            {
                "step": 2,
                "cmd": f"ATD{norm_target};",
                "purpose": "Dial Veo / human support agent fast",
            },
            {
                "step": 3,
                "cmd": "AT+CHLD=3",
                "purpose": "Merge caller + human support into 3-way live conference",
            },
            {
                "step": 4,
                "cmd": "AT+CHLD=4",
                "purpose": "Optional ECT handoff (if carrier supports explicit call transfer)",
            },
        ],
        "fallback_method": "software_audio_bridge_or_fast_callback",
        "fallback_steps": [
            "If Saudi carrier returns +CME ERROR on AT+CHLD=3 (multiparty not provisioned on SIM),",
            "immediately bridge audio via live_call_controls / USB Audio loopback or trigger instant callback + Telegram alert.",
        ],
    }


class InboundDTMFRouter:
    """Manages inbound DTMF keypad menu & direct call forwarding settings (default OFF)."""

    def __init__(self, data_dir: str) -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.file_path = os.path.join(self.data_dir, "inbound_dtmf_settings.json")
        self.callbacks_path = os.path.join(self.data_dir, "inbound_callback_requests.jsonl")
        os.makedirs(self.data_dir, exist_ok=True)
        self._ensure_initialized()

    @staticmethod
    def _default_settings() -> dict[str, Any]:
        return {
            "enabled": False,
            "direct_forwarding": {
                "enabled": False,
                "mode": "unconditional",
                "target_number": "",
                "software_bridge_fallback": True,
                "last_at_commands": [],
            },
            "dtmf_menu": {
                "enabled": False,
                "greeting_text": _DEFAULT_GREETING,
                "human_support_number": "",
                "timeout_sec": 8,
                "max_retries": 2,
                "invalid_fallback": "repeat_then_ai",
                "digit_map": {
                    "1": {
                        "action": "ai_agent",
                        "label": "المبيعات / المساعد الذكي",
                        "target": "",
                        "announce": "حاضر، بحولك الحين للمبيعات.",
                    },
                    "2": {
                        "action": "human_transfer_merge",
                        "label": "خدمة العملاء (تحويل فوري ومكالمة جماعية)",
                        "target": "",
                        "strategy": "chld_merge_with_bridge_fallback",
                        "announce": "ثواني بس وأشبكك مباشرة مع خدمة العملاء.",
                    },
                    "3": {
                        "action": "callback_request",
                        "label": "ترك طلب معاودة اتصال",
                        "target": "",
                        "announce": "تم تسجيل رقمك، بنتواصل معك بأقرب وقت بإذن الله.",
                    },
                    "0": {
                        "action": "repeat_menu",
                        "label": "إعادة القائمة",
                        "target": "",
                        "announce": "",
                    },
                },
            },
            "updated_at": _utc_now(),
        }

    def _write_atomic(self, cfg: dict[str, Any]) -> None:
        cfg["updated_at"] = _utc_now()
        tmp = self.file_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.file_path)

    def _ensure_initialized(self) -> None:
        with _LOCK:
            if not os.path.isfile(self.file_path):
                self._write_atomic(self._default_settings())

    def get_settings(self) -> dict[str, Any]:
        with _LOCK:
            self._ensure_initialized()
            try:
                with open(self.file_path, encoding="utf-8") as f:
                    raw = json.load(f)
                base = self._default_settings()
                if isinstance(raw, dict):
                    base["enabled"] = bool(raw.get("enabled", False))
                    if isinstance(raw.get("direct_forwarding"), dict):
                        base["direct_forwarding"].update(raw["direct_forwarding"])
                    if isinstance(raw.get("dtmf_menu"), dict):
                        dm = dict(base["dtmf_menu"])
                        dm.update(raw["dtmf_menu"])
                        if isinstance(raw["dtmf_menu"].get("digit_map"), dict):
                            merged_map = dict(base["dtmf_menu"]["digit_map"])
                            merged_map.update(raw["dtmf_menu"]["digit_map"])
                            dm["digit_map"] = merged_map
                        base["dtmf_menu"] = dm
                    if raw.get("updated_at"):
                        base["updated_at"] = raw["updated_at"]
                return base
            except Exception:
                return self._default_settings()

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            cfg = self.get_settings()
            if "enabled" in payload:
                cfg["enabled"] = bool(payload["enabled"])

            if isinstance(payload.get("direct_forwarding"), dict):
                df_in = payload["direct_forwarding"]
                df = cfg["direct_forwarding"]
                if "enabled" in df_in:
                    df["enabled"] = bool(df_in["enabled"])
                if "mode" in df_in:
                    mode = str(df_in["mode"]).lower()
                    if mode not in _CCFC_REASONS:
                        raise ValueError(f"Invalid forwarding mode: {mode}")
                    df["mode"] = mode
                if "target_number" in df_in:
                    df["target_number"] = normalize_phone(df_in["target_number"])
                if "software_bridge_fallback" in df_in:
                    df["software_bridge_fallback"] = bool(df_in["software_bridge_fallback"])
                if df["enabled"] and df["target_number"]:
                    df["last_at_commands"] = build_at_ccfc_commands(True, df["mode"], df["target_number"])
                else:
                    df["last_at_commands"] = build_at_ccfc_commands(False, df["mode"], "")

            if isinstance(payload.get("dtmf_menu"), dict):
                dm_in = payload["dtmf_menu"]
                dm = cfg["dtmf_menu"]
                if "enabled" in dm_in:
                    dm["enabled"] = bool(dm_in["enabled"])
                if "greeting_text" in dm_in:
                    dm["greeting_text"] = str(dm_in["greeting_text"] or _DEFAULT_GREETING).strip()
                if "human_support_number" in dm_in:
                    dm["human_support_number"] = normalize_phone(dm_in["human_support_number"])
                if "timeout_sec" in dm_in:
                    dm["timeout_sec"] = max(3, min(30, int(dm_in["timeout_sec"])))
                if "max_retries" in dm_in:
                    dm["max_retries"] = max(0, min(5, int(dm_in["max_retries"])))
                if "invalid_fallback" in dm_in:
                    dm["invalid_fallback"] = str(dm_in["invalid_fallback"] or "repeat_then_ai").strip()
                if isinstance(dm_in.get("digit_map"), dict):
                    clean_map: dict[str, dict[str, Any]] = {}
                    for k, v in dm_in["digit_map"].items():
                        digit = str(k).strip()
                        if digit not in (
                            "0",
                            "1",
                            "2",
                            "3",
                            "4",
                            "5",
                            "6",
                            "7",
                            "8",
                            "9",
                            "*",
                            "#",
                        ):
                            continue
                        if not isinstance(v, dict):
                            continue
                        clean_map[digit] = {
                            "action": str(v.get("action") or "ai_agent").strip(),
                            "label": str(v.get("label") or f"Option {digit}").strip(),
                            "target": normalize_phone(v.get("target") or ""),
                            "strategy": str(v.get("strategy") or "chld_merge_with_bridge_fallback").strip(),
                            "announce": str(v.get("announce") or "").strip(),
                        }
                    if clean_map:
                        dm["digit_map"] = clean_map

            self._write_atomic(cfg)
            return cfg

    def simulate_digit(
        self,
        digit: str,
        caller_number: str = "+966500000000",
        override_target: str = "",
        dry_run: bool = True,
        live_controls: Any = None,
    ) -> dict[str, Any]:
        """Safely evaluate a DTMF keypad press (dry-run by default; zero COM12 access)."""
        cfg = self.get_settings()
        d = str(digit or "").strip()
        dm = cfg["dtmf_menu"]
        df = cfg["direct_forwarding"]
        entry = dm["digit_map"].get(d)

        result: dict[str, Any] = {
            "ok": True,
            "dry_run": bool(dry_run),
            "master_enabled": bool(cfg["enabled"]),
            "dtmf_menu_enabled": bool(dm["enabled"]),
            "direct_forwarding_enabled": bool(df["enabled"]),
            "digit": d,
            "caller_number": normalize_phone(caller_number),
            "timestamp": _utc_now(),
        }

        if not entry:
            result["matched"] = False
            result["action"] = dm.get("invalid_fallback", "repeat_then_ai")
            result["announce"] = "المعذرة، الاختيار مو صحيح. " + _greeting(dm)
            return result

        action = entry.get("action", "ai_agent")
        result["matched"] = True
        result["label"] = entry.get("label", "")
        result["action"] = action
        result["announce"] = entry.get("announce", "")

        if action == "human_transfer_merge":
            target = normalize_phone(
                override_target or entry.get("target") or dm.get("human_support_number") or ""
            )
            plan = build_human_transfer_plan(
                target_number=target,
                caller_number=caller_number,
                strategy=entry.get("strategy", "chld_merge_with_bridge_fallback"),
            )
            result["transfer_plan"] = plan
            result["event_to_emit"] = {
                "event_type": "human_transfer_requested",
                "caller_number": result["caller_number"],
                "target_number": target,
                "digit": d,
            }
            if (
                not dry_run
                and cfg["enabled"]
                and dm["enabled"]
                and live_controls is not None
                and plan.get("ready")
            ):
                # Delegate strictly to live_call_controls (never open COM port here)
                if hasattr(live_controls, "request_transfer"):
                    result["delegated"] = live_controls.request_transfer(target)
        elif action == "callback_request":
            rec = {
                "ts": _utc_now(),
                "caller_number": result["caller_number"],
                "digit": d,
                "dry_run": bool(dry_run),
            }
            if not dry_run and cfg["enabled"]:
                with _LOCK:
                    with open(self.callbacks_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            result["callback_record"] = rec
        elif action == "repeat_menu":
            result["announce"] = _greeting(dm)
        elif action == "ai_agent":
            result["route_to"] = "active_ai_voice_agent"

        if df.get("enabled") and df.get("target_number"):
            result["direct_forwarding_at_commands"] = build_at_ccfc_commands(
                True, df["mode"], df["target_number"]
            )
        else:
            result["direct_forwarding_at_commands"] = []

        return result
