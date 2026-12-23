"""Universal Live Call Monitor, Transfer, 3-Way Merge & Fast-Forward Skip module.
Works across all 5 systems (AI Caller, Hark Call, Noura, Nida AI, AI Sales OS)
with zero paid APIs and pure Python stdlib.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "live_listen_enabled": False,
    "human_handoff_enabled": True,
    "manager_number": "",
    "secondary_contact_number": "",
    "auto_merge_on_human_request": True,
    "auto_skip_voicemail_ivr": False,
    "handoff_announce_ar": "ثانية وحدة أربطك مع المسؤول مباشرة.",
}

HUMAN_REQUEST_PATTERNS = [
    r"موظف",
    r"بشري",
    r"إنسان",
    r"انسان",
    r"شخص حقيقي",
    r"حولني",
    r"حولنى",
    r"المدير",
    r"مدير",
    r"المسؤول",
    r"المسئول",
    r"خدمة العملاء",
    r"اكلم شخص",
    r"أكلم شخص",
    r"\bhuman\b",
    r"\breal person\b",
    r"\bmanager\b",
    r"\bsupervisor\b",
    r"\btransfer\b",
    r"\blive agent\b",
]
_HUMAN_RE = re.compile("|".join(HUMAN_REQUEST_PATTERNS), re.IGNORECASE)


def normalize_dial_number(raw: str) -> str:
    """Normalize a phone number for GSM AT dialing (Saudi local 05/01 or +E.164)."""
    s = re.sub(r"[^0-9+]", "", str(raw or "").strip())
    if not s:
        return ""
    if s.startswith("00"):
        s = "+" + s[2:]
    if s.startswith("+966") and len(s) >= 12:
        return "0" + s[4:]
    if s.startswith("966") and len(s) >= 11:
        return "0" + s[3:]
    return s


def build_transfer_commands(target_number: str) -> list[str]:
    """Build GSM AT explicit call transfer (ECT) sequence:
    1. AT+CHLD=2  -> hold active call
    2. ATD<num>;  -> dial human agent / manager
    3. AT+CHLD=4  -> explicit call transfer (connect both parties & release modem)
    """
    num = normalize_dial_number(target_number)
    if not num:
        raise ValueError("Missing target phone number for transfer")
    return ["AT+CHLD=2", f"ATD{num};", "AT+CHLD=4"]


def build_merge_commands(target_number: str) -> list[str]:
    """Build GSM AT 3-way multiparty conference merge sequence:
    1. AT+CHLD=2  -> hold active call
    2. ATD<num>;  -> dial manager / secondary contact
    3. AT+CHLD=3  -> merge held & active call into 3-way conference
    """
    num = normalize_dial_number(target_number)
    if not num:
        raise ValueError("Missing target phone number for 3-way merge")
    return ["AT+CHLD=2", f"ATD{num};", "AT+CHLD=3"]


def detect_human_request(text: str) -> bool:
    """Return True if caller transcript asks for a human agent or manager."""
    if not text:
        return False
    return bool(_HUMAN_RE.search(str(text)))


class LiveCallController:
    """Thread-safe controller for live listen, transfer, 3-way merge, and fast-forward skip."""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        send_at: Callable[[str], tuple[bool, str]] | None = None,
        hangup_fn: Callable[[], Any] | None = None,
        skip_next_fn: Callable[[], Any] | None = None,
        listen_toggle_fn: Callable[[bool], Any] | None = None,
        signal_reader_fn: Callable[[], dict[str, Any]] | None = None,
        callback_enqueue_fn: Callable[[str, str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.data_dir / "call_controls_settings.json"
        self.callbacks_path = self.data_dir / "warm_callbacks.jsonl"
        self._lock = threading.RLock()

        self.send_at = send_at
        self.hangup_fn = hangup_fn
        self.skip_next_fn = skip_next_fn
        self.listen_toggle_fn = listen_toggle_fn
        self.signal_reader_fn = signal_reader_fn
        self.callback_enqueue_fn = callback_enqueue_fn

        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._load_settings()

        self.active_call: dict[str, Any] | None = None
        self.skip_event = threading.Event()
        self.skip_seq: int = 0
        self.events: list[dict[str, Any]] = []
        self.at_chld_supported: bool | None = None

    def _load_settings(self) -> None:
        if self.settings_path.exists():
            try:
                saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self.settings.update(saved)
            except Exception:
                pass

    def _save_settings(self) -> None:
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.settings_path)

    def _log_event(self, kind: str, detail: dict[str, Any]) -> dict[str, Any]:
        ev = {
            "id": uuid.uuid4().hex[:10],
            "ts": round(time.time(), 3),
            "kind": kind,
            **detail,
        }
        self.events.append(ev)
        if len(self.events) > 50:
            self.events = self.events[-50:]
        return ev

    # ---- Active call lifecycle hooks ----
    def set_active_call(self, phone: str, call_id: str = "", campaign_id: str = "") -> dict[str, Any]:
        with self._lock:
            self.skip_event.clear()
            self.active_call = {
                "call_id": call_id or uuid.uuid4().hex[:10],
                "phone": normalize_dial_number(phone) or str(phone),
                "campaign_id": str(campaign_id or ""),
                "started_at": round(time.time(), 3),
                "state": "active",
                "on_hold": False,
                "merged_with": "",
                "listen_active": bool(self.settings.get("live_listen_enabled", False)),
            }
            self._log_event(
                "call_started",
                {"call_id": self.active_call["call_id"], "phone": self.active_call["phone"]},
            )
            return dict(self.active_call)

    def clear_active_call(self, reason: str = "ended") -> None:
        with self._lock:
            if self.active_call:
                cid = self.active_call.get("call_id", "")
                self._log_event("call_ended", {"call_id": cid, "reason": reason})
            self.active_call = None

    def is_call_active(self) -> bool:
        with self._lock:
            return self.active_call is not None

    # ---- Settings ----
    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for k in DEFAULT_SETTINGS:
                if k in patch:
                    if isinstance(DEFAULT_SETTINGS[k], bool):
                        self.settings[k] = bool(patch[k])
                    else:
                        self.settings[k] = str(patch[k] or "").strip()
            if self.active_call is not None and "live_listen_enabled" in patch:
                self.active_call["listen_active"] = bool(self.settings["live_listen_enabled"])
            self._save_settings()
            self._log_event("settings_updated", {"keys": [k for k in DEFAULT_SETTINGS if k in patch]})
            return {"ok": True, "settings": dict(self.settings)}

    # ---- Live Listen ON/OFF ----
    def toggle_listen(self, enabled: bool | None = None) -> dict[str, Any]:
        with self._lock:
            new_val = (
                (not bool(self.settings.get("live_listen_enabled"))) if enabled is None else bool(enabled)
            )
            self.settings["live_listen_enabled"] = new_val
            if self.active_call is not None:
                self.active_call["listen_active"] = new_val
            self._save_settings()
            hook_ok = True
            hook_note = "state_saved"
            if self.listen_toggle_fn:
                try:
                    self.listen_toggle_fn(new_val)
                    hook_note = "audio_monitor_updated"
                except Exception as exc:
                    hook_ok = False
                    hook_note = f"hook_error:{type(exc).__name__}"
            self._log_event("listen_toggle", {"enabled": new_val, "note": hook_note})
            return {
                "ok": True,
                "live_listen_enabled": new_val,
                "hook_ok": hook_ok,
                "note": hook_note,
            }

    # ---- Warm Callback / Bridge Fallback ----
    def _enqueue_warm_callback(self, target: str, mode: str, reason: str, note: str = "") -> dict[str, Any]:
        record = {
            "id": uuid.uuid4().hex[:10],
            "ts": round(time.time(), 3),
            "mode": mode,
            "target_number": target,
            "caller_number": (self.active_call or {}).get("phone", ""),
            "call_id": (self.active_call or {}).get("call_id", ""),
            "reason": reason,
            "note": note,
            "status": "queued_warm_callback",
        }
        try:
            with self.callbacks_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass
        if self.callback_enqueue_fn:
            try:
                self.callback_enqueue_fn(target, mode, record)
            except Exception:
                pass
        self._log_event("warm_callback_queued", {"target": target, "mode": mode, "reason": reason})
        return record

    def _run_at_sequence(
        self, cmds: list[str], step_delay_s: float = 0.35
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Run GSM AT multiparty commands safely via send_at."""
        if not self.send_at:
            return False, [{"cmd": c, "ok": False, "resp": "no_modem_hook"} for c in cmds]
        results: list[dict[str, Any]] = []
        for idx, cmd in enumerate(cmds):
            try:
                ok, resp = self.send_at(cmd)
            except Exception as exc:
                ok, resp = False, f"exception:{type(exc).__name__}"
            resp_s = str(resp or "").strip()
            rejected = (not ok) or any(
                tok in resp_s.upper() for tok in ("ERROR", "NO CARRIER", "BUSY", "NO ANSWER")
            )
            results.append({"cmd": cmd, "ok": not rejected, "resp": resp_s[:160]})
            if rejected:
                if "CHLD" in cmd:
                    self.at_chld_supported = False
                return False, results
            if idx < len(cmds) - 1 and step_delay_s > 0:
                time.sleep(step_delay_s)
        self.at_chld_supported = True
        return True, results

    # ---- Transfer ----
    def transfer_call(
        self,
        target_number: str | None = None,
        *,
        note: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            if not self.settings.get("human_handoff_enabled", True):
                return {
                    "ok": False,
                    "error": "human_handoff_disabled",
                    "message": "التحويل للموظف مطفي الحين",
                }
            target = normalize_dial_number(
                target_number
                or self.settings.get("manager_number")
                or self.settings.get("secondary_contact_number")
                or ""
            )
            if not target:
                return {
                    "ok": False,
                    "error": "missing_target_number",
                    "message": "أضف رقم المدير أو الموظف أول",
                }

            cmds = build_transfer_commands(target)
            if dry_run:
                return {"ok": True, "mode": "dry_run_transfer", "target": target, "commands": cmds}

            if self.send_at and self.active_call:
                ok, trace = self._run_at_sequence(cmds)
                if ok:
                    self.active_call["state"] = "transferred"
                    self.active_call["merged_with"] = target
                    self._log_event("call_transferred", {"target": target, "method": "at_chld_4"})
                    return {"ok": True, "method": "at_chld_4", "target": target, "trace": trace}
                fb = self._enqueue_warm_callback(target, "transfer", "carrier_chld_rejected", note)
                return {
                    "ok": True,
                    "method": "warm_callback_fallback",
                    "target": target,
                    "trace": trace,
                    "fallback": fb,
                    "message": "المشغّل رفض التحويل المباشر — تم جدولة ربط فوري مع المدير",
                }

            fb = self._enqueue_warm_callback(target, "transfer", "no_active_modem_call", note)
            return {
                "ok": True,
                "method": "warm_callback_fallback",
                "target": target,
                "commands_planned": cmds,
                "fallback": fb,
                "message": "تم حفظ طلب التحويل كربط فوري (لا توجد مكالمة نشطة على المودم)",
            }

    # ---- 3-Way Call Merge ----
    def merge_call(
        self,
        target_number: str | None = None,
        *,
        fallback_to_secondary: bool = True,
        note: str = "",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            if not self.settings.get("human_handoff_enabled", True):
                return {
                    "ok": False,
                    "error": "human_handoff_disabled",
                    "message": "دمج المكالمة مع الموظف مطفي الحين",
                }
            candidates: list[str] = []
            for raw in (
                target_number,
                self.settings.get("manager_number"),
                self.settings.get("secondary_contact_number") if fallback_to_secondary else None,
            ):
                n = normalize_dial_number(raw or "")
                if n and n not in candidates:
                    candidates.append(n)
            if not candidates:
                return {
                    "ok": False,
                    "error": "missing_target_number",
                    "message": "أضف رقم المدير أو الرقم البديل أول",
                }

            primary = candidates[0]
            cmds = build_merge_commands(primary)
            if dry_run:
                return {
                    "ok": True,
                    "mode": "dry_run_merge",
                    "target": primary,
                    "candidates": candidates,
                    "commands": cmds,
                }

            if self.send_at and self.active_call:
                all_traces: list[dict[str, Any]] = []
                for cand in candidates:
                    c_cmds = build_merge_commands(cand)
                    ok, trace = self._run_at_sequence(c_cmds)
                    all_traces.append({"target": cand, "ok": ok, "trace": trace})
                    if ok:
                        self.active_call["state"] = "merged_3way"
                        self.active_call["merged_with"] = cand
                        self._log_event("call_merged_3way", {"target": cand, "method": "at_chld_3"})
                        return {
                            "ok": True,
                            "method": "at_chld_3",
                            "target": cand,
                            "attempts": all_traces,
                        }
                fb = self._enqueue_warm_callback(primary, "merge_3way", "carrier_chld_rejected", note)
                return {
                    "ok": True,
                    "method": "warm_callback_fallback",
                    "target": primary,
                    "attempts": all_traces,
                    "fallback": fb,
                    "message": "المشغّل رفض الدمج الثلاثي — تم تفعيل الربط البديل مع المدير",
                }

            fb = self._enqueue_warm_callback(primary, "merge_3way", "no_active_modem_call", note)
            return {
                "ok": True,
                "method": "warm_callback_fallback",
                "target": primary,
                "commands_planned": cmds,
                "fallback": fb,
                "message": "تم جدولة الدمج/الربط الفوري مع المدير",
            }

    def maybe_auto_handoff(self, caller_text: str) -> dict[str, Any] | None:
        """Auto-merge or queue warm handoff if caller asks for a human and setting is ON."""
        if not self.settings.get("human_handoff_enabled", True):
            return None
        if not self.settings.get("auto_merge_on_human_request", True):
            return None
        if not detect_human_request(caller_text):
            return None
        return self.merge_call(note=f"auto_human_request:{caller_text[:120]}")

    # ---- Fast-Forward / Skip Next ----
    def skip_next(self, reason: str = "user_fast_forward") -> dict[str, Any]:
        with self._lock:
            self.skip_seq += 1
            self.skip_event.set()
            prev_call = dict(self.active_call) if self.active_call else None
            self.active_call = None

            hangup_ok = True
            skip_ok = True
            if self.hangup_fn:
                try:
                    self.hangup_fn()
                except Exception:
                    hangup_ok = False
            if self.skip_next_fn:
                try:
                    self.skip_next_fn()
                except Exception:
                    skip_ok = False

            self._log_event(
                "skip_next",
                {
                    "skip_seq": self.skip_seq,
                    "reason": reason,
                    "prev_phone": (prev_call or {}).get("phone", ""),
                },
            )
            return {
                "ok": True,
                "skipped": True,
                "skip_seq": self.skip_seq,
                "reason": reason,
                "prev_call": prev_call,
                "hangup_ok": hangup_ok,
                "queue_advanced": skip_ok,
            }

    # ---- Status ----
    def get_status(self) -> dict[str, Any]:
        with self._lock:
            sig: dict[str, Any] = {
                "bars": 0,
                "dbm": None,
                "operator": "",
                "rat": "",
                "quality": "unknown",
            }
            if self.signal_reader_fn:
                try:
                    s = self.signal_reader_fn()
                    if isinstance(s, dict):
                        sig.update(s)
                except Exception:
                    pass
            return {
                "ok": True,
                "settings": dict(self.settings),
                "active_call": dict(self.active_call) if self.active_call else None,
                "skip_seq": self.skip_seq,
                "signal": sig,
                "capabilities": {
                    "at_chld_supported": self.at_chld_supported,
                    "warm_callback_fallback": True,
                    "live_listen": True,
                    "fast_forward_skip": True,
                },
                "recent_events": self.events[-15:],
            }


def register_call_controls_routes(
    app: Any, controller: LiveCallController, prefix: str = "/api/call-controls"
) -> None:
    """Register all /api/call-controls/* routes on a FastAPI app or APIRouter."""

    @app.get(f"{prefix}/status")
    def _cc_status():
        return controller.get_status()

    @app.post(f"{prefix}/settings")
    def _cc_settings(body: dict):
        return controller.update_settings(body or {})

    @app.post(f"{prefix}/listen-toggle")
    def _cc_listen_toggle(body: dict | None = None):
        b = body or {}
        enabled = b.get("enabled") if "enabled" in b else None
        return controller.toggle_listen(enabled=enabled)

    @app.post(f"{prefix}/transfer")
    def _cc_transfer(body: dict | None = None):
        b = body or {}
        return controller.transfer_call(
            target_number=b.get("target_number") or b.get("number"),
            note=str(b.get("note") or ""),
            dry_run=bool(b.get("dry_run", False)),
        )

    @app.post(f"{prefix}/merge")
    def _cc_merge(body: dict | None = None):
        b = body or {}
        return controller.merge_call(
            target_number=b.get("target_number") or b.get("number"),
            fallback_to_secondary=bool(b.get("fallback_to_secondary", True)),
            note=str(b.get("note") or ""),
            dry_run=bool(b.get("dry_run", False)),
        )

    @app.post(f"{prefix}/skip-next")
    def _cc_skip_next(body: dict | None = None):
        b = body or {}
        return controller.skip_next(reason=str(b.get("reason") or "user_fast_forward"))
