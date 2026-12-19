"""SIM Box health reporter: every 30 s, tell the Nida API how each modem is doing.

Reads `asterisk -rx "quectel show devices"` (+ "quectel show device state <dev>" for the network
type) and POSTs {box, devices:[{device, status, signal, volte, operator, phone_number}]} to
API /internal/lines/heartbeat with the shared X-Internal-Token. Standard library only.

Env: API_INTERNAL_URL, INTERNAL_API_TOKEN, SIMBOX_BOX_NAME, HEARTBEAT_SECONDS (default 30).
"""

import json
import logging
import os
import subprocess
import time
import urllib.error
import urllib.request

log = logging.getLogger("nida.simbox")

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
    devices = []
    for row in parse_devices(run_cli("quectel show devices")):
        dev = row["ID"]
        details = parse_state_details(run_cli(f"quectel show device state {dev}"))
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


def post(url: str, token: str, body: dict) -> dict:
    req = urllib.request.Request(  # noqa: S310 - URL comes from our own config
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Internal-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
        return json.loads(r.read() or b"{}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    api = os.environ.get("API_INTERNAL_URL", "http://api:8000").rstrip("/")
    token = os.environ.get("INTERNAL_API_TOKEN", "")
    box = os.environ.get("SIMBOX_BOX_NAME", "main")
    every = int(os.environ.get("HEARTBEAT_SECONDS", "30"))
    time.sleep(10)  # let Asterisk load the modems
    while True:
        body = {"box": box, "devices": collect()}
        try:
            res = post(f"{api}/internal/lines/heartbeat", token, body)
            if res.get("unknown"):
                log.warning("add these devices on the Phones screen: %s", ", ".join(res["unknown"]))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("heartbeat failed: %s", exc)
        time.sleep(every)


if __name__ == "__main__":
    main()
