"""SIM Box health reporter: every 30 s, tell the Nida API how each modem is doing.

Reads `asterisk -rx "quectel show devices"` (+ "quectel show device state <dev>" for the network
type) and POSTs {box, devices:[{device, status, signal, volte, operator, phone_number}]} to
API /internal/lines/heartbeat with the shared X-Internal-Token. Standard library only.

Paired boxes (SIMBOX_TOKEN set by the install script) post to API /simbox/report with X-Box-Token
instead, adding a diagnostics checklist per modem (modem, AT, SIM, network, signal, VoLTE, audio)
and running self-heal (re-detect ports, re-run the AT setup, reboot the modem) when a modem stays
offline, or when someone presses a fix button in the web app (the API returns it as "action").

Env: API_INTERNAL_URL, INTERNAL_API_TOKEN, SIMBOX_TOKEN, SIMBOX_BOX_NAME, HEARTBEAT_SECONDS (default 30).
"""

import contextlib
import json
import logging
import os
import platform
import subprocess
import time
import urllib.error
import urllib.request

log = logging.getLogger("nida.simbox")
VERSION = "2026.12.20"

BUSY = {"ring", "dialing", "dial", "outgoing", "incoming", "active", "held", "waiting", "busy", "released"}
OFFLINE = {"not connected", "stopped", "not initialized", "gsm not registered", "sim not inserted"}


def run_cli(command: str) -> str:
    try:
        out = subprocess.run(  # noqa: S603 - fixed command, no shell
            ["asterisk", "-rx", command], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("asterisk CLI failed: %s", exc)
        return ""
    return out.stdout


def _columns(header: str) -> list[tuple[str, int, int]]:
    """Column names and character spans from the header line (names may contain one space)."""
    names = [
        "ID",
        "Group",
        "State",
        "RSSI",
        "Mode",
        "Submode",
        "Provider Name",
        "Model",
        "Firmware",
        "IMEI",
        "IMSI",
        "Number",
    ]
    found = [(n, header.find(n)) for n in names if header.find(n) >= 0]
    found.sort(key=lambda x: x[1])
    spans = []
    for i, (name, start) in enumerate(found):
        end = found[i + 1][1] if i + 1 < len(found) else 10_000
        spans.append((name, start, end))
    return spans


def parse_devices(text: str) -> list[dict]:
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    header_i = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("ID") and "State" in ln), None)
    if header_i is None:
        return []
    spans = _columns(lines[header_i])
    rows = []
    for ln in lines[header_i + 1 :]:
        row = {name: ln[start:end].strip() for name, start, end in spans}
        if row.get("ID"):
            rows.append(row)
    return rows


def rssi_to_percent(value: str) -> int | None:
    try:
        rssi = int(value)
    except (TypeError, ValueError):
        return None
    if rssi < 0 or rssi >= 99:
        return None
    return min(100, round(rssi * 100 / 31))


def map_state(state: str) -> str:
    s = (state or "").strip().lower()
    if s == "free":
        return "online"
    if s in BUSY:
        return "busy"
    # the table cuts long states ("Not connec"), so match on the start
    if not s or s.startswith("not ") or any(o.startswith(s) for o in OFFLINE):
        return "offline"
    return "unknown"


def parse_state_details(text: str) -> dict:
    """`quectel show device state X` prints "Key : value" lines."""
    out = {}
    for ln in text.splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def volte_from(details: dict) -> bool | None:
    """Best effort (UNVERIFIED on hardware): LTE access technology while registered = VoLTE path."""
    for key in ("access technology", "act", "mode", "submode"):
        v = details.get(key, "")
        if v:
            return "lte" in v.lower() or v.strip() == "7"
    return None


def collect() -> list[dict]:
    rows = parse_devices(run_cli("quectel show devices"))
    return collect_from(
        rows, {r["ID"]: parse_state_details(run_cli(f"quectel show device state {r['ID']}")) for r in rows}
    )


def collect_from(rows: list[dict], all_details: dict[str, dict]) -> list[dict]:
    devices = []
    for row in rows:
        dev = row["ID"]
        details = all_details.get(dev, {})
        number = row.get("Number", "")
        devices.append(
            {
                "device": dev,
                "status": map_state(row.get("State", "")),
                "signal": rssi_to_percent(row.get("RSSI", "")),
                "volte": volte_from(details),
                "operator": (row.get("Provider Name") or "")[:64] or None,
                "phone_number": number if number and number.lower() != "unknown" else None,
                "error": None if map_state(row.get("State", "")) != "offline" else row.get("State"),
            }
        )
    return devices


def post(url: str, token: str, body: dict, header: str = "X-Internal-Token") -> dict:
    req = urllib.request.Request(  # noqa: S310 - URL comes from our own config
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", header: token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
        data = json.loads(r.read() or b"{}")
    return data if isinstance(data, dict) else {}  # a proxy page or a list never breaks the loop


def env_int(name: str, default: int, low: int = 1) -> int:
    """A whole-number setting; missing or unreadable uses the default, never below `low`."""
    raw = os.environ.get(name, "").strip()
    try:
        value = int(float(raw)) if raw else default
    except ValueError:
        log.warning("%s=%r is not a number; using %s", name, raw, default)
        value = default
    return max(low, value)


# ---------------------------------------------------------------------------- diagnostics
def cli_checks(row: dict, details: dict, setup: dict | None) -> list[dict]:
    """The checklist for one modem from what chan_quectel shows (+ the last AT setup facts)."""
    state = (row.get("State") or "").strip().lower()
    connected = bool(state) and not state.startswith("not ")
    no_sim = "sim" in state and "not" in state
    reg = (details.get("gsm registration status") or "").lower()
    rssi = details.get("rssi", row.get("RSSI", "")).split(",")[0].strip()
    signal = rssi_to_percent(rssi)
    setup = setup or {}
    volte = setup.get("volte")
    lte = volte_from(details)
    voice = (details.get("voice") or "").lower()
    provider = (row.get("Provider Name") or "").strip().lower()
    checks = [
        {"id": "modem", "ok": True, "detail": ""},
        {"id": "at", "ok": connected, "detail": "" if connected else row.get("State", "")},
        {"id": "sim", "ok": None if not connected else not no_sim, "detail": "no_sim" if no_sim else ""},
        {
            "id": "network",
            "ok": None if not connected else ("registered" in reg or provider not in ("", "none")),
            "detail": (row.get("Provider Name") or "").strip(),
        },
        {
            "id": "signal",
            "ok": None if signal is None else signal >= 32,
            "detail": "" if signal is None else str(signal),
        },
        {
            "id": "volte",
            "ok": volte if volte is not None else (None if lte is None else lte),
            "detail": "reboot_needed" if setup.get("reboot_needed") else "",
        },
        {"id": "audio", "ok": None if not voice else voice == "yes", "detail": details.get("audio", "")},
    ]
    return checks


def load_setup(path: str) -> dict:
    """Facts the AT setup saved at start (entrypoint) or during a self-heal, keyed by device."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {m["device"]: m for m in data.get("modems", []) if isinstance(m, dict) and m.get("device")}


def diagnostics(rows: list[dict], details: dict[str, dict], setup_path: str, sys_root: str = "/sys") -> dict:
    import modem

    setup = load_setup(setup_path)
    usb = modem.usb_present(sys_root)
    modems = []
    for row in rows:
        dev = row["ID"]
        s = setup.get(dev, {})
        facts = {"volte": s.get("volte"), "reboot_needed": s.get("reboot_needed")}
        checks = cli_checks(row, details.get(dev, {}), facts)
        if not usb:
            checks[0] = {"id": "modem", "ok": False, "detail": "not_on_usb"}
        modems.append(
            {
                "device": dev,
                "model": s.get("model") or row.get("Model") or None,
                "imei": s.get("imei") or row.get("IMEI") or None,
                "firmware": s.get("firmware") or row.get("Firmware") or None,
                "at_port": s.get("at_port"),
                "audio_port": s.get("audio_port"),
                "checks": checks,
            }
        )
    if not rows:
        modems = [
            {
                "device": m["device"],
                "model": m.get("model"),
                "imei": m.get("imei"),
                "checks": m.get("checks", []),
            }
            for m in setup.values()
        ]
    return {"usb_found": usb, "modems": modems}


class Healer:
    """Self-heal: a modem that stays offline gets its ports re-detected, then its AT setup re-run,
    then a modem reboot, with growing pauses so a missing SIM never causes a restart loop."""

    STEPS = ("reprobe", "reinit", "restart_modem")

    def __init__(self, cli=None, offline_cycles: int = 3, max_backoff: int = 20):
        self.cli = cli or run_cli
        self.offline_cycles, self.max_backoff = offline_cycles, max_backoff
        self.offline: dict[str, int] = {}
        self.step: dict[str, int] = {}
        self.wait: dict[str, int] = {}
        self.events: list[dict] = []

    def observe(self, devices: list[dict]) -> list[tuple[str, str]]:
        """Called every cycle with collect()'s devices: returns (device, action) to run now."""
        todo = []
        for d in devices:
            dev = d["device"]
            if d["status"] != "offline":
                self.offline.pop(dev, None)
                self.step.pop(dev, None)
                self.wait.pop(dev, None)
                continue
            self.offline[dev] = self.offline.get(dev, 0) + 1
            if self.wait.get(dev, 0) > 0:
                self.wait[dev] -= 1
                continue
            if self.offline[dev] >= self.offline_cycles:
                i = self.step.get(dev, 0)
                todo.append((dev, self.STEPS[min(i, len(self.STEPS) - 1)]))
                self.step[dev] = i + 1
                self.wait[dev] = min(self.max_backoff, 2 ** min(i + 1, 5))
        return todo

    def run(self, device: str, action: str, rewrite_conf=None) -> str:
        if action == "reprobe":
            changed = rewrite_conf() if rewrite_conf else False
            out = self.cli("quectel reload now" if changed else f"quectel restart now {device}")
            detail = "ports_changed" if changed else "restarted"
        elif action == "reinit":
            self.cli(f"quectel stop now {device}")
            detail = "reinit_ok" if rewrite_conf and rewrite_conf(apply=True) is not None else "reinit"
            out = self.cli(f"quectel start {device}")
        else:
            out = self.cli(f"quectel reset {device}")
            detail = "modem_reset"
        self.events.append({"device": device, "action": action, "detail": detail, "at": int(time.time())})
        self.events = self.events[-20:]
        log.info("self-heal %s on %s: %s %s", action, device, detail, (out or "").strip()[:200])
        return detail


def make_conf_rewriter(conf_path: str, template_path: str, setup_path: str):
    """Re-detect the modems; rewrite quectel.conf when their ports changed. Returns True if changed."""
    import modem

    def rewrite(apply: bool = False):
        try:
            result = modem.diagnose(apply=apply)
        except Exception as exc:  # noqa: BLE001 - never kill the reporter
            log.warning("modem probe failed: %s", exc)
            return None
        reports = result["modems"]
        with contextlib.suppress(OSError):
            with open(setup_path, "w", encoding="utf-8") as f:
                json.dump(result, f)
        try:
            with open(conf_path, encoding="utf-8") as f:
                current = f.read()
            with open(template_path, encoding="utf-8") as f:
                template = f.read()
        except OSError:
            return False
        fb = (
            os.environ.get("QUECTEL_DATA_PORT", "/dev/ttyUSB2"),
            os.environ.get("QUECTEL_AUDIO_PORT", "/dev/ttyUSB1"),
        )
        new = modem.write_conf(template, reports, fb)
        if new.strip() == current.strip():
            return False
        with open(conf_path, "w", encoding="utf-8") as f:
            f.write(new)
        return True

    return rewrite


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    api = os.environ.get("API_INTERNAL_URL", "http://api:8000").rstrip("/")
    box_api = os.environ.get("SIMBOX_API_URL", "").rstrip("/") or api
    box_token = os.environ.get("SIMBOX_TOKEN", "")
    token = os.environ.get("INTERNAL_API_TOKEN", "")
    box = os.environ.get("SIMBOX_BOX_NAME", "main")
    every = env_int("HEARTBEAT_SECONDS", 30, low=5)  # 0 would hammer the API
    if not box_token and not token:
        log.warning("neither SIMBOX_TOKEN nor INTERNAL_API_TOKEN is set: the API will refuse every report")
    setup_path = os.environ.get("SIMBOX_SETUP_FILE", "/var/lib/nida/setup.json")
    rewrite = make_conf_rewriter("/etc/asterisk/quectel.conf", "/opt/nida/templates/quectel.conf", setup_path)
    healer = Healer()
    meta = {
        "version": VERSION,
        "hostname": platform.node()[:64],
        "os": os.environ.get("SIMBOX_HOST_OS", "linux"),
    }
    time.sleep(10)  # let Asterisk load the modems
    while True:
        rows = parse_devices(run_cli("quectel show devices"))
        details = {
            r["ID"]: parse_state_details(run_cli(f"quectel show device state {r['ID']}")) for r in rows
        }
        devices = collect_from(rows, details)
        for dev, action in healer.observe(devices):
            healer.run(dev, action, rewrite)
        try:
            if box_token:
                diag = diagnostics(rows, details, setup_path)
                diag.update(meta, events=healer.events[-10:])
                res = post(
                    f"{box_api}/simbox/report",
                    box_token,
                    {"devices": devices, "diagnostics": diag},
                    "X-Box-Token",
                )
                action = res.get("action")
                if action in Healer.STEPS:
                    for d in devices or [{"device": "quectel0"}]:
                        healer.run(d["device"], action, rewrite)
            else:
                res = post(f"{api}/internal/lines/heartbeat", token, {"box": box, "devices": devices})
            if res.get("unknown"):
                log.warning("add these devices on the Phones screen: %s", ", ".join(res["unknown"]))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("heartbeat failed: %s", exc)
        except Exception as exc:  # noqa: BLE001 - one bad cycle must never stop the reporter
            log.warning("report cycle failed: %s: %s", type(exc).__name__, exc)
        time.sleep(every)


if __name__ == "__main__":
    main()
