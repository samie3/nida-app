"""Quectel EC25 modem: find it, talk AT to it, configure it for VoLTE calls, and diagnose it.

Used three ways (standard library only, Linux):
  * at container start (entrypoint.sh): `python3 modem.py setup --write-conf /etc/asterisk/quectel.conf`
    finds every EC25, configures it (SIM, VoLTE/IMS, voice over USB) and writes one [quectelN]
    section per modem with the ports it found;
  * by the health reporter: `diagnose()` every few minutes, and `find_modems()` again when a modem
    drops off (self-heal: the ports can change after a USB reset);
  * by the install scripts: `python3 modem.py diagnose --json` prints the checklist.

Port discovery: the modem is found by USB vendor 2c7c (Quectel) in /sys; its ttyUSB ports are
mapped by USB interface number (EC25: if00 DM, if01 NMEA/voice, if02 AT, if03 modem). If /sys gives
nothing usable (unusual kernels, WSL), every /dev/ttyUSB* is probed with "AT".

STATUS: the AT command set follows Quectel's EC25 AT manual and the chan_quectel README; it has run
only against a simulated modem in tests (no real EC25 yet).
"""

from __future__ import annotations

import argparse
import contextlib
import glob
import json
import os
import re
import select
import sys
import time
from dataclasses import asdict, dataclass, field

QUECTEL_VID = "2c7c"
# Quectel modules with voice over USB that chan_quectel drives. EC25 (0125) is the tested target.
VOICE_PIDS = {"0125": "EC25", "0121": "EC21", "0195": "EG95", "0191": "EG91", "0306": "EP06"}
IF_AUDIO, IF_AT = 1, 2  # USB interface numbers on the EC2x / EG9x family

# Checklist item ids (the API and web app use the same ids).
CHECKS = ("modem", "at", "sim", "network", "signal", "volte", "audio")


# ---------------------------------------------------------------------------- discovery
@dataclass
class ModemPorts:
    usb_path: str  # e.g. "1-1.3" (stable while the modem stays in the same USB socket)
    pid: str
    model: str
    at: str | None = None
    audio: str | None = None
    ports: list[str] = field(default_factory=list)


def _read(path: str) -> str:
    try:
        with open(path, encoding="ascii", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return ""


def find_modems(sys_root: str = "/sys", dev_root: str = "/dev") -> list[ModemPorts]:
    """Quectel voice modems on USB, with their AT and audio ports (from sysfs)."""
    found: list[ModemPorts] = []
    for dev in sorted(glob.glob(os.path.join(sys_root, "bus/usb/devices/*"))):
        name = os.path.basename(dev)
        if ":" in name or _read(os.path.join(dev, "idVendor")).lower() != QUECTEL_VID:
            continue
        pid = _read(os.path.join(dev, "idProduct")).lower()
        m = ModemPorts(usb_path=name, pid=pid, model=VOICE_PIDS.get(pid, f"Quectel {pid}"))
        for intf in sorted(glob.glob(os.path.join(sys_root, "bus/usb/devices", f"{name}:*"))):
            try:
                num = int(_read(os.path.join(intf, "bInterfaceNumber")) or "-1", 16)
            except ValueError:
                continue
            ttys = sorted(
                os.path.basename(p)
                for p in glob.glob(os.path.join(intf, "ttyUSB*"))
                + glob.glob(os.path.join(intf, "tty/ttyUSB*"))
            )
            for tty in ttys:
                port = os.path.join(dev_root, tty)
                m.ports.append(port)
                if num == IF_AT:
                    m.at = port
                elif num == IF_AUDIO:
                    m.audio = port
        found.append(m)
    return found


def usb_present(sys_root: str = "/sys") -> bool:
    return any(
        _read(os.path.join(d, "idVendor")).lower() == QUECTEL_VID
        for d in glob.glob(os.path.join(sys_root, "bus/usb/devices/*"))
    )


# ---------------------------------------------------------------------------- AT port
class ATError(Exception):
    pass


class SerialAT:
    """Minimal AT port over termios (115200 8N1, raw). Use as a context manager."""

    def __init__(self, port: str, timeout: float = 3.0):
        self.port, self.timeout, self.fd = port, timeout, -1

    def __enter__(self) -> SerialAT:
        import termios

        try:
            self.fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            raise ATError(f"cannot open {self.port}: {exc.strerror}") from exc
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = 0  # iflag
        attrs[1] = 0  # oflag
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag
        attrs[3] = 0  # lflag
        attrs[4] = attrs[5] = termios.B115200
        attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 0, 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        termios.tcflush(self.fd, termios.TCIOFLUSH)
        return self

    def __exit__(self, *exc) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def command(self, cmd: str, timeout: float | None = None) -> list[str]:
        """Send one AT command; return the response lines (without echo and the final OK).
        Raises ATError on ERROR / +CME ERROR / timeout."""
        os.write(self.fd, (cmd + "\r").encode())
        end = time.monotonic() + (timeout or self.timeout)
        buf = b""
        while time.monotonic() < end:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if r:
                with contextlib.suppress(BlockingIOError):
                    buf += os.read(self.fd, 4096)
            lines = [ln.strip() for ln in buf.decode(errors="ignore").replace("\r", "\n").split("\n")]
            lines = [ln for ln in lines if ln and ln != cmd]
            if lines and lines[-1] == "OK":
                return lines[:-1]
            if lines and (lines[-1] == "ERROR" or "CME ERROR" in lines[-1] or "CMS ERROR" in lines[-1]):
                raise ATError(lines[-1])
        raise ATError("timeout")


def probe_at(ports: list[str], opener=SerialAT) -> str | None:
    """The first port that answers "AT" with OK."""
    for port in ports:
        try:
            with opener(port, timeout=1.5) as at:
                at.command("ATE0")
                return port
        except (ATError, OSError):
            continue
    return None


# ---------------------------------------------------------------------------- parsing
def parse_csq(lines: list[str]) -> int | None:
    """+CSQ: <rssi>,<ber>  ->  rssi 0..31 (99 = unknown -> None)."""
    for ln in lines:
        m = re.match(r"\+CSQ:\s*(\d+)", ln)
        if m:
            v = int(m.group(1))
            return None if v >= 99 else v
    return None


def csq_percent(rssi: int | None) -> int | None:
    return None if rssi is None else min(100, round(rssi * 100 / 31))


def parse_cpin(lines: list[str]) -> str:
    for ln in lines:
        if ln.startswith("+CPIN:"):
            return ln.split(":", 1)[1].strip()
    return ""


def parse_cops(lines: list[str]) -> tuple[str | None, int | None]:
    """+COPS: 0,0,"STC",7  ->  ("STC", 7). Access technology 7 = LTE."""
    for ln in lines:
        m = re.match(r'\+COPS:\s*\d+(?:,\d+,"([^"]*)"(?:,(\d+))?)?', ln)
        if m:
            return (m.group(1) or None), (int(m.group(2)) if m.group(2) else None)
    return None, None


def parse_qcfg(lines: list[str], name: str) -> list[str]:
    """+QCFG: "ims",1,1  ->  ["1", "1"]."""
    for ln in lines:
        m = re.match(rf'\+QCFG:\s*"{re.escape(name)}",?(.*)', ln, re.I)
        if m:
            return [p.strip().strip('"') for p in m.group(1).split(",") if p.strip()]
    return []


def parse_qpcmv(lines: list[str]) -> tuple[int, int] | None:
    for ln in lines:
        m = re.match(r"\+QPCMV:\s*(\d+),(\d+)", ln)
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


# ---------------------------------------------------------------------------- setup + diagnose
@dataclass
class Check:
    id: str
    ok: bool | None  # None = could not tell (yet)
    detail: str = ""


@dataclass
class ModemReport:
    device: str
    usb_path: str
    model: str
    at_port: str | None
    audio_port: str | None
    imei: str | None = None
    firmware: str | None = None
    operator: str | None = None
    signal: int | None = None  # percent
    rssi: int | None = None
    volte: bool | None = None
    changed: list[str] = field(default_factory=list)  # settings this run changed on the modem
    reboot_needed: bool = False
    checks: list[Check] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["checks"] = [asdict(c) for c in self.checks]
        return d


def _try(at, cmd: str, timeout: float | None = None) -> list[str] | None:
    try:
        return at.command(cmd, timeout)
    except ATError:
        return None


def configure(at, *, apply: bool = True) -> dict:
    """Read the modem state and (apply=True) fix what is wrong for voice calls. Returns raw facts."""
    facts: dict = {"changed": [], "reboot_needed": False}
    _try(at, "ATE0")
    ati = _try(at, "ATI") or []
    facts["model"] = next((ln for ln in ati if ln.startswith(("EC", "EG", "EP"))), None)
    facts["firmware"] = next((ln.split(":", 1)[1].strip() for ln in ati if ln.startswith("Revision")), None)
    gsn = _try(at, "AT+GSN") or []
    facts["imei"] = next((ln for ln in gsn if ln.isdigit()), None)
    facts["cpin"] = parse_cpin(_try(at, "AT+CPIN?", 5) or [])

    if apply:
        # GPS messages on the NMEA port would mix into the serial voice port (chan_quectel README).
        _try(at, 'AT+QGPSCFG="outport","none"')
        # VoLTE: IMS on + let the modem pick the operator's MBN profile (STC) automatically.
        ims = parse_qcfg(_try(at, 'AT+QCFG="ims"') or [], "ims")
        if ims[:1] != ["1"] and _try(at, 'AT+QCFG="ims",1') is not None:
            facts["changed"].append("ims")
            facts["reboot_needed"] = True
        autosel = [ln for ln in (_try(at, 'AT+QMBNCFG="AutoSel"') or []) if "AutoSel" in ln]
        if (
            not any(ln.rstrip().endswith(",1") for ln in autosel)
            and _try(at, 'AT+QMBNCFG="AutoSel",1') is not None
        ):
            facts["changed"].append("mbn_autosel")
            facts["reboot_needed"] = True
        # Voice over the USB serial port (ttyUSB1), the mode chan_quectel's "audio=" uses.
        pcm = parse_qpcmv(_try(at, "AT+QPCMV?") or [])
        if pcm != (1, 0) and _try(at, "AT+QPCMV=1,0") is not None:
            facts["changed"].append("usb_voice")

    ims = parse_qcfg(_try(at, 'AT+QCFG="ims"') or [], "ims")
    facts["ims_enabled"] = ims[:1] == ["1"] if ims else None
    facts["ims_registered"] = (ims[1:2] == ["1"]) if len(ims) > 1 else None
    pcm = parse_qpcmv(_try(at, "AT+QPCMV?") or [])
    facts["usb_voice"] = pcm == (1, 0) if pcm else None
    facts["rssi"] = parse_csq(_try(at, "AT+CSQ") or [])
    facts["operator"], facts["act"] = parse_cops(_try(at, "AT+COPS?", 5) or [])
    return facts


def build_checks(facts: dict, *, at_ok: bool, audio_port: str | None) -> list[Check]:
    checks = [Check("modem", True), Check("at", at_ok)]
    if not at_ok:
        checks += [Check(c, None) for c in ("sim", "network", "signal", "volte")]
        checks.append(Check("audio", bool(audio_port) or None))
        return checks
    cpin = facts.get("cpin") or ""
    checks.append(Check("sim", cpin == "READY", cpin or "no_sim"))
    op, act = facts.get("operator"), facts.get("act")
    checks.append(Check("network", bool(op), f"{op or ''}{' LTE' if act == 7 else ''}".strip()))
    rssi = facts.get("rssi")
    checks.append(Check("signal", None if rssi is None else rssi >= 10, "" if rssi is None else str(rssi)))
    reg = facts.get("ims_registered")
    volte_detail = "registered" if reg else ("enabled" if facts.get("ims_enabled") else "off")
    if facts.get("reboot_needed"):
        volte_detail = "reboot_needed"
    checks.append(
        Check("volte", None if reg is None and facts.get("ims_enabled") else bool(reg), volte_detail)
    )
    audio_ok = bool(audio_port) and facts.get("usb_voice") is not False
    checks.append(Check("audio", audio_ok, "" if audio_port else "no_port"))
    return checks


def report_for(index: int, m: ModemPorts, *, apply: bool, opener=SerialAT) -> ModemReport:
    at_port = m.at
    if at_port is None or probe_at([at_port], opener) is None:
        at_port = probe_at([p for p in m.ports if p != m.audio] or m.ports, opener)
    rep = ModemReport(f"quectel{index}", m.usb_path, m.model, at_port, m.audio)
    facts: dict = {}
    if at_port:
        try:
            with opener(at_port) as at:
                facts = configure(at, apply=apply)
        except ATError:
            at_port = None
    rep.at_port = at_port
    rep.imei, rep.firmware = facts.get("imei"), facts.get("firmware")
    rep.model = facts.get("model") or rep.model
    rep.operator, rep.rssi = facts.get("operator"), facts.get("rssi")
    rep.signal = csq_percent(rep.rssi)
    rep.volte = facts.get("ims_registered")
    rep.changed, rep.reboot_needed = facts.get("changed", []), bool(facts.get("reboot_needed"))
    rep.checks = build_checks(facts, at_ok=bool(at_port), audio_port=m.audio)
    return rep


def reboot(at_port: str, opener=SerialAT) -> bool:
    """AT+CFUN=1,1: the modem restarts (~20-30 s) and applies new IMS / MBN settings."""
    try:
        with opener(at_port) as at:
            at.command("AT+CFUN=1,1", 5)
        return True
    except ATError:
        return False


def diagnose(*, apply: bool = False, sys_root: str = "/sys", dev_root: str = "/dev", opener=SerialAT) -> dict:
    """The whole box: every modem with its checklist. `apply` also fixes the modem settings."""
    modems = find_modems(sys_root, dev_root)
    if not modems:
        # No modem in /sys: maybe the kernel driver is missing (ports never appear) or it's unplugged.
        loose = sorted(glob.glob(os.path.join(dev_root, "ttyUSB*")))
        at_port = probe_at(loose, opener) if loose else None
        if at_port:
            # Ports without /sys details: the EC25 order is DM, NMEA/voice, AT, modem.
            guess = os.path.join(dev_root, "ttyUSB1")
            audio = guess if guess in loose and guess != at_port else None
            modems = [ModemPorts("unknown", "0125", "EC25", at=at_port, audio=audio, ports=loose)]
    reports = [report_for(i, m, apply=apply, opener=opener) for i, m in enumerate(modems)]
    usb = usb_present(sys_root) or bool(modems)
    return {
        "usb_found": usb,
        "driver_ok": usb and any(m.ports for m in modems),
        "modems": [r.to_dict() for r in reports],
        "checked_at": int(time.time()),
    }


# ---------------------------------------------------------------------------- quectel.conf
SECTION = """
[{device}]
data={at}
audio={audio}
"""


def write_conf(template: str, reports: list[dict], fallback: tuple[str, str]) -> str:
    """The [general]/[defaults] part of the template + one section per modem found.
    No modem found: one section with the fallback ports, so Asterisk keeps retrying (hot-plug)."""
    head = template.split("\n[quectel0]", 1)[0].rstrip() + "\n"
    sections = [
        SECTION.format(device=r["device"], at=r["at_port"], audio=r["audio_port"])
        for r in reports
        if r.get("at_port") and r.get("audio_port")
    ]
    if not sections:
        sections = [SECTION.format(device="quectel0", at=fallback[0], audio=fallback[1])]
    return head + "".join(sections)


def ports_signature(reports: list[dict]) -> str:
    return "|".join(f"{r['device']}={r.get('at_port')},{r.get('audio_port')}" for r in reports)


# ---------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Nida SIM Box: Quectel EC25 auto-setup")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="find + configure the modems, optionally write quectel.conf")
    s.add_argument("--write-conf", metavar="PATH")
    s.add_argument("--template", default="/opt/nida/templates/quectel.conf")
    s.add_argument("--reboot", action="store_true", help="restart a modem whose VoLTE settings changed")
    s.add_argument("--json-out", metavar="PATH", help="also save the result as JSON (for the reporter)")
    d = sub.add_parser("diagnose", help="print the checklist")
    d.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    result = diagnose(apply=args.cmd == "setup")
    if args.cmd == "setup":
        if args.reboot:
            for r in result["modems"]:
                if r["reboot_needed"] and r["at_port"] and reboot(r["at_port"]):
                    print(f"{r['device']}: VoLTE settings changed, modem restarting (30 s)")
                    time.sleep(30)
            if any(r["reboot_needed"] for r in result["modems"]):
                result = diagnose(apply=False)
        if args.write_conf:
            with open(args.template, encoding="utf-8") as f:
                template = f.read()
            # The template still holds @@DATA_PORT@@ placeholders: they are the fallback ports.
            fb = (
                os.environ.get("QUECTEL_DATA_PORT", "/dev/ttyUSB2"),
                os.environ.get("QUECTEL_AUDIO_PORT", "/dev/ttyUSB1"),
            )
            with open(args.write_conf, "w", encoding="utf-8") as f:
                f.write(write_conf(template, result["modems"], fb))
    if getattr(args, "json_out", None):
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f)
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False))
    else:
        if not result["modems"]:
            print("FAIL  modem: no Quectel modem found on USB")
        for r in result["modems"]:
            print(f"{r['device']}  {r['model']}  AT={r['at_port']}  audio={r['audio_port']}")
            for c in r["checks"]:
                mark = "PASS" if c["ok"] else ("WAIT" if c["ok"] is None else "FAIL")
                print(f"  {mark:4}  {c['id']:8} {c['detail']}")
    ok = bool(result["modems"]) and all(c["ok"] is not False for r in result["modems"] for c in r["checks"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
