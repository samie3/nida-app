"""Multi-modem / multi-SIM registry & read-only Quectel EC25 USB COM-port auto-discovery.

HARD SAFETY RULE:
This module NEVER opens any COM/serial port. All hardware discovery is strictly
read-only via OS metadata (pyserial list_ports metadata, Windows WMI/PnP, or
Linux sysfs), so it can run safely alongside an active voice call on any port.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import threading
import time
from datetime import UTC, datetime
from typing import Any

_BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_COM_RE = re.compile(r"\b(COM\d+)\b", re.IGNORECASE)
_QUECTEL_VID = "2C7C"
_EC25_PID = "0125"

_LOCK = threading.RLock()


def _clean_text(val: Any) -> str:
    if val is None:
        return ""
    return _BIDI_RE.sub("", str(val)).strip()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _classify_quectel_port(name: str, hwid: str) -> dict[str, Any]:
    """Classify a detected serial port into role & priority without opening it."""
    n = _clean_text(name)
    h = _clean_text(hwid).upper()
    nl = n.lower()

    is_quectel = (_QUECTEL_VID in h) or ("quectel" in nl)
    is_ec25 = is_quectel and ((_EC25_PID in h) or ("ec25" in nl) or ("quectel" in nl))

    role = "other"
    priority = 0

    if is_quectel:
        if "mi_02" in h.lower() or "at port" in nl:
            role = "at_port"
            priority = 100
        elif "mi_03" in h.lower() or "usb modem" in nl or "modem port" in nl:
            role = "modem_port"
            priority = 80
        elif "mi_01" in h.lower() or "nmea" in nl:
            role = "nmea_port"
            priority = 10
        elif "mi_00" in h.lower() or "dm port" in nl or "diag" in nl:
            role = "dm_port"
            priority = 5
        else:
            role = "quectel_unknown"
            priority = 40

    return {
        "is_quectel": is_quectel,
        "is_ec25": is_ec25,
        "role": role,
        "priority": priority,
        "usable_for_at": role in ("at_port", "modem_port"),
    }


def _discover_via_pyserial() -> list[dict[str, Any]]:
    """Read-only port metadata via pyserial.tools.list_ports (never opens ports)."""
    results: list[dict[str, Any]] = []
    try:
        from serial.tools import list_ports  # type: ignore
    except Exception:
        return results

    try:
        for p in list_ports.comports():
            dev = _clean_text(getattr(p, "device", ""))
            desc = _clean_text(getattr(p, "description", ""))
            hwid = _clean_text(getattr(p, "hwid", ""))
            mfg = _clean_text(getattr(p, "manufacturer", ""))
            if not dev:
                continue
            cls = _classify_quectel_port(desc, hwid)
            results.append(
                {
                    "port": dev.upper() if dev.upper().startswith("COM") else dev,
                    "name": desc or dev,
                    "hwid": hwid,
                    "manufacturer": mfg,
                    "status": "OK",
                    "source": "pyserial_metadata",
                    **cls,
                }
            )
    except Exception:
        return results
    return results


def _discover_windows_wmi() -> dict[str, list[dict[str, Any]]]:
    """Read-only Windows PnP & SoundDevice enumeration via PowerShell CIM."""
    out: dict[str, list[dict[str, Any]]] = {"ports": [], "audio": []}
    if platform.system().lower() != "windows":
        return out

    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$pnp=@(Get-CimInstance Win32_PnPEntity -Filter \"PNPClass='Ports' OR Name LIKE '%Quectel%' OR Name LIKE '%EC25%'\" | "
        "Select-Object Name,DeviceID,Status,Manufacturer);"
        "$modems=@(Get-CimInstance Win32_POTSModem | Select-Object Name,AttachedTo,DeviceID,Status);"
        "$audio=@(Get-CimInstance Win32_SoundDevice | Select-Object Name,DeviceID,Status);"
        "@{pnp=$pnp;modems=$modems;audio=$audio} | ConvertTo-Json -Depth 4 -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return out
        data = json.loads(raw)
    except Exception:
        return out

    def _as_list(x: Any) -> list[dict[str, Any]]:
        if not x:
            return []
        if isinstance(x, list):
            return [i for i in x if isinstance(i, dict)]
        if isinstance(x, dict):
            return [x]
        return []

    seen_ports: dict[str, dict[str, Any]] = {}

    for item in _as_list(data.get("pnp")):
        name = _clean_text(item.get("Name"))
        dev_id = _clean_text(item.get("DeviceID"))
        status = _clean_text(item.get("Status")) or "OK"
        mfg = _clean_text(item.get("Manufacturer"))
        m = _COM_RE.search(name)
        if not m:
            continue
        port = m.group(1).upper()
        cls = _classify_quectel_port(name, dev_id)
        seen_ports[port] = {
            "port": port,
            "name": name,
            "hwid": dev_id,
            "manufacturer": mfg,
            "status": status,
            "source": "windows_wmi",
            **cls,
        }

    for item in _as_list(data.get("modems")):
        name = _clean_text(item.get("Name"))
        port = _clean_text(item.get("AttachedTo")).upper()
        dev_id = _clean_text(item.get("DeviceID"))
        status = _clean_text(item.get("Status")) or "OK"
        if not port or not port.startswith("COM"):
            continue
        if port not in seen_ports:
            cls = _classify_quectel_port(name, dev_id)
            seen_ports[port] = {
                "port": port,
                "name": name,
                "hwid": dev_id,
                "manufacturer": "Quectel" if cls["is_quectel"] else "",
                "status": status,
                "source": "windows_pots_modem",
                **cls,
            }

    for item in _as_list(data.get("audio")):
        name = _clean_text(item.get("Name"))
        dev_id = _clean_text(item.get("DeviceID"))
        status = _clean_text(item.get("Status")) or "OK"
        is_ec25_audio = (_QUECTEL_VID in dev_id.upper()) or (
            "mi_05" in dev_id.lower() and "usb audio" in name.lower()
        )
        out["audio"].append(
            {
                "name": name,
                "device_id": dev_id,
                "status": status,
                "is_ec25_audio": is_ec25_audio,
            }
        )

    out["ports"] = list(seen_ports.values())
    return out


def _discover_linux_sysfs() -> list[dict[str, Any]]:
    """Read-only Linux /sys/class/tty discovery (never opens /dev/ttyUSB*)."""
    results: list[dict[str, Any]] = []
    if platform.system().lower() == "windows":
        return results
    tty_root = "/sys/class/tty"
    if not os.path.isdir(tty_root):
        return results
    try:
        for entry in sorted(os.listdir(tty_root)):
            if not (entry.startswith("ttyUSB") or entry.startswith("ttyACM")):
                continue
            dev_path = f"/dev/{entry}"
            iface_dir = os.path.realpath(os.path.join(tty_root, entry, "device"))
            vid = ""
            pid = ""
            iface_num = ""
            try:
                cur = iface_dir
                for _ in range(4):
                    if not iface_num and os.path.isfile(os.path.join(cur, "bInterfaceNumber")):
                        iface_num = (
                            open(os.path.join(cur, "bInterfaceNumber"), encoding="utf-8").read().strip()
                        )
                    if os.path.isfile(os.path.join(cur, "idVendor")):
                        vid = open(os.path.join(cur, "idVendor"), encoding="utf-8").read().strip().upper()
                        pid = open(os.path.join(cur, "idProduct"), encoding="utf-8").read().strip().upper()
                        break
                    cur = os.path.dirname(cur)
            except Exception:
                pass
            hwid = f"USB\\VID_{vid}&PID_{pid}&MI_{iface_num}" if vid else entry
            cls = _classify_quectel_port(entry, hwid)
            results.append(
                {
                    "port": dev_path,
                    "name": f"Quectel {entry} (MI_{iface_num})" if cls["is_quectel"] else entry,
                    "hwid": hwid,
                    "manufacturer": "Quectel" if cls["is_quectel"] else "",
                    "status": "OK",
                    "source": "linux_sysfs",
                    **cls,
                }
            )
    except Exception:
        return results
    return results


_HW_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def discover_ec25_hardware(force_refresh: bool = False) -> dict[str, Any]:
    """Enumerate Quectel EC25 serial ports & audio devices read-only (zero port opens)."""
    now = time.time()
    if not force_refresh and _HW_CACHE["data"] is not None and (now - _HW_CACHE["ts"]) < 8.0:
        return dict(_HW_CACHE["data"])
    by_port: dict[str, dict[str, Any]] = {}

    for item in _discover_via_pyserial():
        by_port[item["port"]] = item

    audio_endpoints: list[dict[str, Any]] = []
    if platform.system().lower() == "windows":
        wmi = _discover_windows_wmi()
        audio_endpoints = wmi["audio"]
        for item in wmi["ports"]:
            existing = by_port.get(item["port"])
            if not existing or item["priority"] >= existing.get("priority", 0):
                by_port[item["port"]] = item
    else:
        for item in _discover_linux_sysfs():
            by_port.setdefault(item["port"], item)

    all_ports = sorted(by_port.values(), key=lambda x: (-int(x.get("priority", 0)), str(x.get("port", ""))))
    quectel_ports = [p for p in all_ports if p.get("is_quectel")]
    at_ports = [
        p for p in quectel_ports if p.get("usable_for_at") and str(p.get("status", "OK")).upper() != "ERROR"
    ]
    ec25_audio = [a for a in audio_endpoints if a.get("is_ec25_audio")]

    auto_port = at_ports[0]["port"] if at_ports else ""
    auto_audio = ec25_audio[0]["name"] if ec25_audio else ""

    res = {
        "discovered_at": _utc_now(),
        "read_only": True,
        "found": bool(auto_port),
        "auto_selected_port": auto_port,
        "auto_selected_audio": auto_audio,
        "ec25_at_ports": at_ports,
        "quectel_ports": quectel_ports,
        "all_serial_ports": all_ports,
        "audio_endpoints": audio_endpoints,
        "ec25_audio_endpoints": ec25_audio,
    }
    _HW_CACHE["ts"] = time.time()
    _HW_CACHE["data"] = dict(res)
    return res


def auto_select_ec25_at_port(
    preferred_port: str | None = None,
    fallback_port: str = "",
) -> dict[str, Any]:
    """Return the best live EC25 AT port without opening any serial port.

    If preferred_port is still present and usable as a Quectel AT/Modem port,
    it is preserved. Otherwise the highest-priority detected EC25 AT port is returned.
    """
    hw = discover_ec25_hardware()
    pref = _clean_text(preferred_port).upper()
    if pref and not pref.startswith("COM") and not pref.startswith("/DEV/"):
        pref = ""

    at_ports = hw["ec25_at_ports"]
    at_map = {p["port"].upper(): p for p in at_ports}

    if pref and pref in at_map:
        return {
            "port": at_map[pref]["port"],
            "source": "preferred_live",
            "found": True,
            "changed": False,
            "audio": hw["auto_selected_audio"],
            "candidates": [p["port"] for p in at_ports],
        }

    if hw["auto_selected_port"]:
        selected = hw["auto_selected_port"]
        return {
            "port": selected,
            "source": "auto_discovered_ec25",
            "found": True,
            "changed": bool(pref and pref != selected.upper()),
            "previous_port": pref,
            "audio": hw["auto_selected_audio"],
            "candidates": [p["port"] for p in at_ports],
        }

    fb = _clean_text(preferred_port or fallback_port)
    return {
        "port": fb,
        "source": "fallback_no_hardware",
        "found": False,
        "changed": False,
        "audio": "",
        "candidates": [],
    }


def resolve_ec25_port(preferred_port: str | None = None, default_port: str = "") -> str:
    """Drop-in helper for any of the 5 systems to resolve the live EC25 AT port."""
    env_override = _clean_text(os.environ.get("EC25_AT_PORT") or os.environ.get("MODEM_PORT"))
    res = auto_select_ec25_at_port(preferred_port=preferred_port or env_override, fallback_port=default_port)
    return res["port"] or default_port


class MultiModemRegistry:
    """Isolated per-modem instance registry with strict single-owner COM lock checks."""

    def __init__(self, data_dir: str, system_name: str = "ai-caller") -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.system_name = system_name
        self.file_path = os.path.join(self.data_dir, "modem_instances.json")
        os.makedirs(self.data_dir, exist_ok=True)
        self._ensure_initialized()

    def _default_state(self) -> dict[str, Any]:
        hw = discover_ec25_hardware()
        detected_port = hw.get("auto_selected_port") or ""
        detected_audio = hw.get("auto_selected_audio") or "USB Audio Device"
        return {
            "version": 1,
            "multi_modem_enabled": False,
            "auto_discover_on_startup": True,
            "updated_at": _utc_now(),
            "slots": [
                {
                    "id": "modem-1",
                    "label": "Primary EC25 Modem",
                    "com_port": detected_port or "AUTO",
                    "audio_in": detected_audio,
                    "audio_out": detected_audio,
                    "sim_carrier": "STC / Mobily / Zain",
                    "sim_number": "",
                    "assigned_system": self.system_name,
                    "enabled": True,
                    "daily_cap": 150,
                    "usb_instance_id": (hw["ec25_at_ports"][0]["hwid"] if hw["ec25_at_ports"] else ""),
                }
            ],
        }

    def _write_atomic(self, state: dict[str, Any]) -> None:
        state["updated_at"] = _utc_now()
        tmp = self.file_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.file_path)

    def _ensure_initialized(self) -> None:
        with _LOCK:
            if not os.path.isfile(self.file_path):
                self._write_atomic(self._default_state())

    def load_state(self) -> dict[str, Any]:
        with _LOCK:
            self._ensure_initialized()
            try:
                with open(self.file_path, encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, dict) or not isinstance(data.get("slots"), list):
                    raise ValueError("Invalid registry")
                return data
            except Exception:
                state = self._default_state()
                self._write_atomic(state)
                return state

    @staticmethod
    def check_lock_conflicts(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Enforce single-owner exclusivity: no two enabled slots may share one COM port."""
        owners: dict[str, dict[str, Any]] = {}
        conflicts: list[dict[str, Any]] = []
        for slot in slots:
            if not slot.get("enabled", False):
                continue
            port = _clean_text(slot.get("com_port")).upper()
            if not port or port == "AUTO":
                continue
            if port in owners:
                prev = owners[port]
                conflicts.append(
                    {
                        "com_port": port,
                        "existing_slot_id": prev.get("id"),
                        "existing_system": prev.get("assigned_system"),
                        "conflicting_slot_id": slot.get("id"),
                        "conflicting_system": slot.get("assigned_system"),
                        "reason": f"COM port {port} is already owned by slot '{prev.get('id')}' ({prev.get('assigned_system')})",
                    }
                )
            else:
                owners[port] = slot
        return conflicts

    def get_state(self, include_discovery: bool = True) -> dict[str, Any]:
        state = self.load_state()
        out = dict(state)
        out["conflicts"] = self.check_lock_conflicts(state.get("slots", []))
        if include_discovery:
            hw = discover_ec25_hardware()
            out["discovery"] = {
                "found": hw["found"],
                "auto_selected_port": hw["auto_selected_port"],
                "auto_selected_audio": hw["auto_selected_audio"],
                "ec25_at_ports": hw["ec25_at_ports"],
                "ec25_audio_endpoints": hw["ec25_audio_endpoints"],
            }
        return out

    def save_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            state = self.load_state()
            if "multi_modem_enabled" in payload:
                state["multi_modem_enabled"] = bool(payload["multi_modem_enabled"])
            if "auto_discover_on_startup" in payload:
                state["auto_discover_on_startup"] = bool(payload["auto_discover_on_startup"])

            if "slots" in payload:
                raw_slots = payload["slots"]
                if not isinstance(raw_slots, list):
                    raise ValueError("slots must be a list")
                normalized: list[dict[str, Any]] = []
                seen_ids = set()
                for idx, raw in enumerate(raw_slots):
                    if not isinstance(raw, dict):
                        continue
                    sid = _clean_text(raw.get("id")) or f"modem-{idx + 1}"
                    if sid in seen_ids:
                        raise ValueError(f"Duplicate modem slot id: {sid}")
                    seen_ids.add(sid)
                    normalized.append(
                        {
                            "id": sid,
                            "label": _clean_text(raw.get("label")) or f"EC25 Modem {idx + 1}",
                            "com_port": _clean_text(raw.get("com_port")).upper() or "AUTO",
                            "audio_in": _clean_text(raw.get("audio_in")),
                            "audio_out": _clean_text(raw.get("audio_out")),
                            "sim_carrier": _clean_text(raw.get("sim_carrier")),
                            "sim_number": _clean_text(raw.get("sim_number")),
                            "assigned_system": _clean_text(raw.get("assigned_system")) or self.system_name,
                            "enabled": bool(raw.get("enabled", False)),
                            "daily_cap": max(0, int(raw.get("daily_cap", 150) or 0)),
                            "usb_instance_id": _clean_text(raw.get("usb_instance_id")),
                        }
                    )
                conflicts = self.check_lock_conflicts(normalized)
                if conflicts:
                    raise ValueError(conflicts[0]["reason"])
                state["slots"] = normalized

            if "upsert_slot" in payload and isinstance(payload["upsert_slot"], dict):
                slot = payload["upsert_slot"]
                sid = _clean_text(slot.get("id")) or f"modem-{len(state['slots']) + 1}"
                updated = [dict(s) for s in state["slots"] if s.get("id") != sid]
                updated.append(
                    {
                        "id": sid,
                        "label": _clean_text(slot.get("label")) or sid,
                        "com_port": _clean_text(slot.get("com_port")).upper() or "AUTO",
                        "audio_in": _clean_text(slot.get("audio_in")),
                        "audio_out": _clean_text(slot.get("audio_out")),
                        "sim_carrier": _clean_text(slot.get("sim_carrier")),
                        "sim_number": _clean_text(slot.get("sim_number")),
                        "assigned_system": _clean_text(slot.get("assigned_system")) or self.system_name,
                        "enabled": bool(slot.get("enabled", False)),
                        "daily_cap": max(0, int(slot.get("daily_cap", 150) or 0)),
                        "usb_instance_id": _clean_text(slot.get("usb_instance_id")),
                    }
                )
                conflicts = self.check_lock_conflicts(updated)
                if conflicts:
                    raise ValueError(conflicts[0]["reason"])
                state["slots"] = updated

            self._write_atomic(state)
            return self.get_state(include_discovery=True)

    def discover(self) -> dict[str, Any]:
        hw = discover_ec25_hardware()
        state = self.load_state()
        hw["registry_slots"] = state.get("slots", [])
        hw["multi_modem_enabled"] = bool(state.get("multi_modem_enabled", False))
        hw["conflicts"] = self.check_lock_conflicts(state.get("slots", []))
        return hw
