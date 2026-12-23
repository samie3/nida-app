"""Strong EC25 Network Coverage Optimizer & Clever Human Call-Handling Engine.
- Safe Quectel EC25 signal/VoLTE/audio optimizer (NEVER runs during an active call).
- Instant barge-in controller (stops AI speech immediately when caller speaks).
- Natural Saudi backchannel pacing & voicemail/IVR auto-detector.
- Automatic A/B Winner Carry-Forward (80% proven winner / 20% fresh challenger).
Pure Python stdlib — zero external dependencies, zero paid APIs.
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

# =============================================================================
# PART 1: QUECTEL EC25 SIGNAL & AUDIO OPTIMIZER (IDLE-ONLY SAFE)
# =============================================================================


def parse_csq(raw: str) -> dict[str, Any]:
    """Parse AT+CSQ response into rssi, ber, dBm, 0-5 bars, and quality label."""
    m = re.search(r"\+CSQ:\s*(\d+)\s*,\s*(\d+)", str(raw or ""))
    if not m:
        return {"rssi": 99, "ber": 99, "dbm": None, "bars": 0, "quality": "unknown"}
    rssi, ber = int(m.group(1)), int(m.group(2))
    if rssi == 99 or rssi == 0:
        return {"rssi": rssi, "ber": ber, "dbm": None, "bars": 0, "quality": "none"}
    dbm = -113 + 2 * rssi
    if rssi >= 24:
        bars, q = 5, "excellent"
    elif rssi >= 19:
        bars, q = 4, "good"
    elif rssi >= 14:
        bars, q = 3, "fair"
    elif rssi >= 9:
        bars, q = 2, "weak"
    else:
        bars, q = 1, "poor"
    return {"rssi": rssi, "ber": ber, "dbm": dbm, "bars": bars, "quality": q}


def parse_cops(raw: str) -> dict[str, Any]:
    """Parse AT+COPS? response for operator name and access technology."""
    m = re.search(r'\+COPS:\s*\d+,\s*\d+,\s*"([^"]*)"(?:,\s*(\d+))?', str(raw or ""))
    if not m:
        return {"operator": "", "act": ""}
    op = m.group(1).strip()
    act_code = int(m.group(2)) if m.group(2) is not None else -1
    act_map = {
        0: "2G",
        2: "3G",
        3: "2G-EDGE",
        4: "3G-HSDPA",
        5: "3G-HSUPA",
        6: "3G-HSPA",
        7: "4G-LTE",
        11: "5G-NR",
    }
    return {"operator": op, "act": act_map.get(act_code, "")}


def parse_qnwinfo(raw: str) -> dict[str, Any]:
    """Parse AT+QNWINFO response for RAT and cellular band."""
    m = re.search(r'\+QNWINFO:\s*"([^"]*)","([^"]*)","([^"]*)",(\d+)', str(raw or ""))
    if not m:
        return {"rat": "", "plmn": "", "band": "", "channel": None}
    return {"rat": m.group(1), "plmn": m.group(2), "band": m.group(3), "channel": int(m.group(4))}


def build_network_tune_commands() -> list[str]:
    """Safe Quectel EC25 network coverage & VoLTE/IMS auto-band commands."""
    return [
        'AT+QCFG="nwscanmode",0',  # Auto best band (4G/3G/2G)
        'AT+QCFG="nwscanseq",04030201',  # Prefer LTE -> WCDMA -> GSM
        'AT+QCFG="roamservice",2',  # Auto roaming/carrier selection
        'AT+QMBNCFG="AutoSel",1',  # Auto carrier MBN / VoLTE IMS profile
    ]


def build_audio_tune_commands() -> list[str]:
    """Safe Quectel EC25 voice clarity, echo cancellation & noise suppression commands."""
    return [
        "AT+CLVL=4",  # Clear balanced call volume (0-5)
        "AT+QMIC=12000,12000",  # Clean mic gain without clipping
        "AT+QSIDET=0",  # Zero sidetone feedback
        "AT+QEEC=0,2",  # Hardware echo cancellation enabled
        "AT+QAUDMOD=0",  # Standard clear voice profile
    ]


class EC25SignalOptimizer:
    """Monitors signal and tunes EC25 ONLY when idle (never interrupts active calls)."""

    def __init__(
        self,
        *,
        is_call_active: Callable[[], bool] | None = None,
        tune_cooldown_s: float = 600.0,
        recover_cooldown_s: float = 180.0,
    ) -> None:
        self.is_call_active = is_call_active or (lambda: False)
        self.tune_cooldown_s = tune_cooldown_s
        self.recover_cooldown_s = recover_cooldown_s
        self._lock = threading.RLock()
        self._last_tune_ts: float = 0.0
        self._last_recover_ts: float = 0.0
        self.last_snapshot: dict[str, Any] = {
            "rssi": 99,
            "ber": 99,
            "dbm": None,
            "bars": 0,
            "quality": "unknown",
            "operator": "",
            "rat": "",
            "band": "",
            "ts": 0.0,
        }

    def read_signal_snapshot(
        self,
        send_at: Callable[[str], tuple[bool, str]],
        *,
        call_active: bool | None = None,
    ) -> dict[str, Any]:
        active = self.is_call_active() if call_active is None else bool(call_active)
        if active:
            return {**self.last_snapshot, "skipped": "call_active"}
        with self._lock:
            _, csq_raw = send_at("AT+CSQ")
            _, cops_raw = send_at("AT+COPS?")
            _, qnw_raw = send_at("AT+QNWINFO")
            snap = {
                **parse_csq(csq_raw),
                **parse_cops(cops_raw),
                **parse_qnwinfo(qnw_raw),
                "ts": round(time.time(), 3),
            }
            if not snap.get("rat") and snap.get("act"):
                snap["rat"] = snap["act"]
            self.last_snapshot = snap
            return dict(snap)

    def apply_idle_optimization(
        self,
        send_at: Callable[[str], tuple[bool, str]],
        *,
        call_active: bool | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        active = self.is_call_active() if call_active is None else bool(call_active)
        if active:
            return {"ok": False, "skipped": "call_active"}
        with self._lock:
            now = time.time()
            if not force and (now - self._last_tune_ts) < self.tune_cooldown_s:
                return {
                    "ok": True,
                    "skipped": "cooldown",
                    "next_in_s": round(self.tune_cooldown_s - (now - self._last_tune_ts), 1),
                }
            results = []
            for cmd in build_network_tune_commands() + build_audio_tune_commands():
                ok, resp = send_at(cmd)
                results.append({"cmd": cmd, "ok": bool(ok), "resp": str(resp or "").strip()[:80]})
            self._last_tune_ts = now
            return {"ok": True, "applied": len(results), "results": results}

    def maybe_recover_registration(
        self,
        send_at: Callable[[str], tuple[bool, str]],
        *,
        call_active: bool | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> dict[str, Any]:
        """Silently cycle radio (AT+CFUN=0 -> AT+CFUN=1) ONLY if signal is dead & modem idle."""
        active = self.is_call_active() if call_active is None else bool(call_active)
        if active:
            return {"ok": False, "recovered": False, "skipped": "call_active"}
        with self._lock:
            snap = self.read_signal_snapshot(send_at, call_active=False)
            if snap.get("bars", 0) > 0:
                return {"ok": True, "recovered": False, "reason": "signal_present", "signal": snap}
            now = time.time()
            if (now - self._last_recover_ts) < self.recover_cooldown_s:
                return {
                    "ok": True,
                    "recovered": False,
                    "skipped": "recover_cooldown",
                    "signal": snap,
                }
            ok0, r0 = send_at("AT+CFUN=0")
            sleep_fn(1.5)
            ok1, r1 = send_at("AT+CFUN=1")
            self._last_recover_ts = time.time()
            return {
                "ok": bool(ok0 and ok1),
                "recovered": True,
                "steps": [
                    {"cmd": "AT+CFUN=0", "ok": bool(ok0), "resp": str(r0 or "").strip()[:60]},
                    {"cmd": "AT+CFUN=1", "ok": bool(ok1), "resp": str(r1 or "").strip()[:60]},
                ],
            }


# =============================================================================
# PART 2: CLEVER HUMAN CALL-HANDLING ENGINE
# =============================================================================

SAUDI_BACKCHANNELS: dict[str, list[str]] = {
    "ack": ["إي نعم", "تمام", "أكيد", "ممتاز"],
    "thinking": ["ثانية وحدة", "لحظة بس", "أبشر"],
    "agree": ["صحيح كلامك", "بالضبط", "ممتاز عليك"],
    "listen": ["تفضل أسمعك", "إي معك", "كمل تفضل"],
}

VOICEMAIL_IVR_PATTERNS = [
    r"للعربية\s+اضغط",
    r"اضغط\s+(?:الرقم|رقم|\d)",
    r"البريد\s+الصوتي",
    r"اترك\s+رسالة",
    r"الهاتف\s+مغلق",
    r"خارج\s+نطاق\s+التغطية",
    r"خارج\s+التغطية",
    r"الرقم\s+المطلوب\s+غير\s+متاح",
    r"لا\s+يمكن\s+الوصول",
    r"شكرا\s+لاتصالك",
    r"مرحبا\s+بك\s+في\s+خدمة",
    r"\bpress\s+[0-9#*]",
    r"\bfor\s+arabic\b",
    r"\bfor\s+english\b",
    r"\bvoicemail\b",
    r"\bleave\s+a\s+message\b",
    r"\bafter\s+the\s+(?:beep|tone)\b",
    r"\bnot\s+available\b",
]
_VM_IVR_RE = re.compile("|".join(VOICEMAIL_IVR_PATTERNS), re.IGNORECASE)


def detect_voicemail_or_ivr(text: str) -> dict[str, Any]:
    """Detect Saudi/English voicemail or automated IVR menu from ASR transcript."""
    s = str(text or "").strip()
    if not s:
        return {"is_ivr_or_vm": False, "kind": "none", "confidence": 0.0, "should_auto_skip": False}
    matches = _VM_IVR_RE.findall(s)
    if not matches:
        return {
            "is_ivr_or_vm": False,
            "kind": "human",
            "confidence": 0.0,
            "should_auto_skip": False,
        }
    is_vm = bool(re.search(r"بريد|رسالة|مغلق|تغطية|voicemail|leave a message|beep|tone", s, re.IGNORECASE))
    kind = "voicemail" if is_vm else "ivr"
    conf = min(0.99, 0.72 + 0.12 * len(matches))
    return {
        "is_ivr_or_vm": True,
        "kind": kind,
        "confidence": round(conf, 2),
        "matches": matches[:5],
        "should_auto_skip": conf >= 0.72,
    }


class BargeInController:
    """Instant caller interruption handler: stops AI audio as soon as caller speaks."""

    def __init__(
        self,
        *,
        rms_threshold: float = 0.035,
        min_speech_ms: int = 80,
        on_barge_in: Callable[[], Any] | None = None,
    ) -> None:
        self.rms_threshold = rms_threshold
        self.min_speech_ms = min_speech_ms
        self.on_barge_in = on_barge_in
        self.agent_speaking = False
        self.stop_playback = threading.Event()
        self._speech_ms = 0
        self.barge_in_count = 0

    def start_agent_turn(self) -> None:
        self.stop_playback.clear()
        self._speech_ms = 0
        self.agent_speaking = True

    def end_agent_turn(self) -> None:
        self.agent_speaking = False
        self._speech_ms = 0

    def on_caller_audio(self, rms: float, frame_ms: int = 20) -> bool:
        """Feed caller audio frame RMS (0.0..1.0). Returns True when barge-in triggers."""
        if not self.agent_speaking:
            self._speech_ms = 0
            return False
        if rms >= self.rms_threshold:
            self._speech_ms += max(1, int(frame_ms))
            if self._speech_ms >= self.min_speech_ms:
                self.stop_playback.set()
                self.agent_speaking = False
                self._speech_ms = 0
                self.barge_in_count += 1
                if self.on_barge_in:
                    try:
                        self.on_barge_in()
                    except Exception:
                        pass
                return True
        else:
            self._speech_ms = max(0, self._speech_ms - int(frame_ms))
        return False


class WinnerCarryForward:
    """Persists winning A/B script + voice across campaign batches (80% winner / 20% challenger)."""

    def __init__(self, data_dir: str | Path, exploit_rate: float = 0.80) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data_dir / "ab_winner_state.json"
        self.exploit_rate = max(0.5, min(0.95, float(exploit_rate)))
        self._lock = threading.RLock()
        self.state: dict[str, Any] = {"variants": {}, "winner_key": "", "total_calls": 0}
        self._load()

    def _load(self) -> None:
        if self.state_path.exists():
            try:
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.state.update(raw)
            except Exception:
                pass

    def _save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    @staticmethod
    def _variant_key(script_id: str, voice_id: str) -> str:
        return f"{script_id}::{voice_id}"

    @staticmethod
    def _compute_score(v: dict[str, Any]) -> float:
        calls = max(1, int(v.get("calls", 0)))
        kept15 = int(v.get("kept_15s", 0)) / calls
        kept30 = int(v.get("kept_30s", 0)) / calls
        cb = int(v.get("callbacks", 0)) / calls
        booked = int(v.get("booked", 0)) / calls
        avg_dur = min(1.0, float(v.get("avg_duration_s", 0.0)) / 90.0)
        return round(0.25 * kept15 + 0.25 * kept30 + 0.20 * cb + 0.20 * booked + 0.10 * avg_dur, 4)

    def record_call_outcome(
        self,
        script_id: str,
        voice_id: str,
        *,
        duration_s: float = 0.0,
        answered: bool = True,
        interested: bool = False,
        callback: bool = False,
        booked: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            key = self._variant_key(script_id, voice_id)
            variants = self.state.setdefault("variants", {})
            v = variants.setdefault(
                key,
                {
                    "script_id": script_id,
                    "voice_id": voice_id,
                    "calls": 0,
                    "answered": 0,
                    "kept_15s": 0,
                    "kept_30s": 0,
                    "interested": 0,
                    "callbacks": 0,
                    "booked": 0,
                    "total_duration_s": 0.0,
                    "avg_duration_s": 0.0,
                    "score": 0.0,
                },
            )
            v["calls"] += 1
            if answered:
                v["answered"] += 1
            if duration_s >= 15:
                v["kept_15s"] += 1
            if duration_s >= 30:
                v["kept_30s"] += 1
            if interested:
                v["interested"] += 1
            if callback:
                v["callbacks"] += 1
            if booked:
                v["booked"] += 1
            v["total_duration_s"] = round(float(v["total_duration_s"]) + float(duration_s), 2)
            v["avg_duration_s"] = round(v["total_duration_s"] / v["calls"], 2)
            v["score"] = self._compute_score(v)

            self.state["total_calls"] = int(self.state.get("total_calls", 0)) + 1
            # Promote highest-scoring variant with >= 2 calls (or highest overall if fewer)
            eligible = [k for k, item in variants.items() if item.get("calls", 0) >= 2] or list(
                variants.keys()
            )
            best_key = max(
                eligible, key=lambda k: (variants[k].get("score", 0.0), variants[k].get("calls", 0))
            )
            self.state["winner_key"] = best_key
            self._save()
            return {"ok": True, "variant": dict(v), "winner_key": best_key}

    def pick_next_variant(
        self,
        available_scripts: list[str],
        available_voices: list[str],
        *,
        rng: random.Random | None = None,
    ) -> dict[str, Any]:
        """Carry forward the proven winner (~80%) while testing 1 challenger (~20%)."""
        r = rng or random
        scripts = [s for s in available_scripts if s] or ["hormozi_value_hook"]
        voices = [v for v in available_voices if v] or ["nabra7m"]
        all_pairs = [(s, v) for s in scripts for v in voices]

        with self._lock:
            winner_key = self.state.get("winner_key", "")
            variants = self.state.get("variants", {})
            winner_pair: tuple[str, str] | None = None
            if winner_key and winner_key in variants:
                w = variants[winner_key]
                cand = (w.get("script_id", ""), w.get("voice_id", ""))
                if cand in all_pairs:
                    winner_pair = cand

            if winner_pair and len(all_pairs) > 1:
                if r.random() < self.exploit_rate:
                    return {
                        "script_id": winner_pair[0],
                        "voice_id": winner_pair[1],
                        "role": "winner",
                        "score": variants[winner_key].get("score", 0.0),
                    }
                challengers = [p for p in all_pairs if p != winner_pair]
                # Pick least-tested challenger
                challengers.sort(
                    key=lambda p: variants.get(self._variant_key(p[0], p[1]), {}).get("calls", 0)
                )
                chosen = challengers[0]
                return {
                    "script_id": chosen[0],
                    "voice_id": chosen[1],
                    "role": "challenger",
                    "score": 0.0,
                }

            # Cold start: pick least-tested pair
            all_pairs.sort(key=lambda p: variants.get(self._variant_key(p[0], p[1]), {}).get("calls", 0))
            chosen = all_pairs[0]
            return {"script_id": chosen[0], "voice_id": chosen[1], "role": "explore", "score": 0.0}

    def get_summary(self) -> dict[str, Any]:
        with self._lock:
            variants = self.state.get("variants", {})
            ranked = sorted(variants.values(), key=lambda x: x.get("score", 0.0), reverse=True)
            wk = self.state.get("winner_key", "")
            return {
                "ok": True,
                "total_calls": int(self.state.get("total_calls", 0)),
                "exploit_rate": self.exploit_rate,
                "winner": variants.get(wk) if wk in variants else (ranked[0] if ranked else None),
                "leaderboard": ranked[:10],
            }


class HumanCallEngine:
    """Unified clever human call-handling facade (pacing, backchannels, barge-in, IVR, winner carry-forward)."""

    def __init__(self, data_dir: str | Path, *, on_barge_in: Callable[[], Any] | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.barge_in = BargeInController(on_barge_in=on_barge_in)
        self.winner = WinnerCarryForward(self.data_dir)
        self._last_backchannel = ""
        self._last_bc_ts = 0.0

    def next_backchannel(self, kind: str = "ack", min_gap_s: float = 4.0) -> str:
        now = time.time()
        if (now - self._last_bc_ts) < min_gap_s:
            return ""
        pool = SAUDI_BACKCHANNELS.get(kind, SAUDI_BACKCHANNELS["ack"])
        choices = [c for c in pool if c != self._last_backchannel] or pool
        pick = choices[int(now * 10) % len(choices)]
        self._last_backchannel = pick
        self._last_bc_ts = now
        return pick

    @staticmethod
    def _load_hkt():
        try:
            from . import human_kb_tone as _hkt  # type: ignore

            return _hkt
        except Exception:
            try:
                import human_kb_tone as _hkt  # type: ignore

                return _hkt
            except Exception:
                return None

    def polish_reply(self, text: str, *, caller_text: str = "", kb: dict[str, Any] | None = None) -> str:
        """Apply human_kb_tone + strict 100% backend confidentiality & polite attribution to the company's own domain."""
        s = str(text or "").strip()
        _hkt = self._load_hkt()
        if _hkt is not None:
            if hasattr(_hkt, "enforce_backend_confidentiality"):
                s = _hkt.enforce_backend_confidentiality(s, kb=kb, caller_text=caller_text)
            if s and hasattr(_hkt, "normalize_human_tone"):
                s = _hkt.normalize_human_tone(s, channel="call", kb=kb)
        if not s:
            return ""
        s = re.sub(r"\s+", " ", s).strip()
        return s[:260]

    def inspect_caller_turn(self, transcript: str, *, kb: dict[str, Any] | None = None) -> dict[str, Any]:
        vm = detect_voicemail_or_ivr(transcript)
        _hkt = self._load_hkt()
        asked_backend = bool(
            _hkt and hasattr(_hkt, "is_backend_question") and _hkt.is_backend_question(transcript)
        )
        attr_reply = ""
        if asked_backend and _hkt and hasattr(_hkt, "polite_attribution_reply"):
            lang = "ar" if _hkt.is_arabic(transcript) else "en"
            attr_reply = _hkt.polite_attribution_reply(kb, lang=lang)
        return {
            "voicemail_ivr": vm,
            "asked_backend_tech": asked_backend,
            "attribution_reply": attr_reply,
            "suggested_backchannel": ""
            if (vm["is_ivr_or_vm"] or asked_backend)
            else self.next_backchannel("ack"),
        }


def register_signal_human_routes(
    app: Any,
    optimizer: EC25SignalOptimizer,
    human_engine: HumanCallEngine,
    *,
    send_at: Callable[[str], tuple[bool, str]] | None = None,
    prefix: str = "/api/call-controls",
) -> None:
    """Register signal & human-engine status/winner routes alongside call-controls."""

    @app.get(f"{prefix}/signal")
    def _cc_signal():
        if send_at:
            return {"ok": True, "signal": optimizer.read_signal_snapshot(send_at)}
        return {"ok": True, "signal": dict(optimizer.last_snapshot)}

    @app.post(f"{prefix}/signal/optimize")
    def _cc_signal_optimize(body: dict | None = None):
        b = body or {}
        if not send_at:
            return {
                "ok": True,
                "mode": "planned_commands",
                "network_commands": build_network_tune_commands(),
                "audio_commands": build_audio_tune_commands(),
            }
        return optimizer.apply_idle_optimization(send_at, force=bool(b.get("force", False)))

    @app.get(f"{prefix}/winner")
    def _cc_winner_summary():
        return human_engine.winner.get_summary()

    @app.post(f"{prefix}/winner/record")
    def _cc_winner_record(body: dict):
        b = body or {}
        return human_engine.winner.record_call_outcome(
            str(b.get("script_id") or "default"),
            str(b.get("voice_id") or "nabra7m"),
            duration_s=float(b.get("duration_s") or 0.0),
            answered=bool(b.get("answered", True)),
            interested=bool(b.get("interested", False)),
            callback=bool(b.get("callback", False)),
            booked=bool(b.get("booked", False)),
        )
