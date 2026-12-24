"""SIM Box gateway: a tiny HTTP server the Nida API calls to send an SMS from a modem, and (3.14) the
watchdog calls to restart a stuck modem.

    POST /sms/send   {"device": "quectel0", "to": "+9665...", "text": "..."}   X-Internal-Token: <token>
         -> {"ok": true, "id": "<chan_quectel id>", "parts": 2}
    POST /modem/restart  {"device": "quectel0", "mode": "restart" | "reset"}  X-Internal-Token: <token>
         restart = `quectel restart now <dev>` (chan_quectel re-opens the device, drops a stuck channel)
         reset   = `quectel reset <dev>` (the modem reboots: AT+CFUN=1,1; back in ~30 s)
         -> {"ok": true, "detail": "..."}
    GET  /health     -> {"ok": true}

It runs chan_quectel's CLI command `quectel sms <device> <number> "<text>"` (no shell; the text is
passed as one quoted CLI argument). Incoming SMS do not come through here: the dialplan
([quectel-incoming], exten "sms") posts them to the API. Standard library only.

Env: INTERNAL_API_TOKEN, SMS_GATEWAY_PORT (default 8089), SMS_GATEWAY_BIND (default 0.0.0.0).
STATUS: written from the chan_quectel README; NOT yet tested on a real modem (docs/SIMBOX_SETUP.md).
"""

import hmac
import json
import logging
import os
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("nida.sms")
DEVICE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
NUMBER_RE = re.compile(r"^\+?\d{6,15}$")
MAX_TEXT = 1530  # 10 GSM parts / ~22 UCS-2 parts; longer texts are refused


def sms_parts(text: str) -> int:
    ucs2 = any(ord(ch) > 127 for ch in text)
    single, multi = (70, 67) if ucs2 else (160, 153)
    return 1 if len(text) <= single else -(-len(text) // multi)


def cli_quote(text: str) -> str:
    """One Asterisk CLI argument: no newlines, no double quotes or backslashes inside."""
    clean = text.replace("\r", " ").replace("\n", " ").replace('"', "”").replace("\\", "/")
    return f'"{clean}"'


def build_command(device: str, to: str, text: str) -> str:
    return f"quectel sms {device} {to} {cli_quote(text)}"


def run_cli(command: str) -> tuple[bool, str]:
    try:
        out = subprocess.run(  # noqa: S603 - fixed binary, command is one argument, no shell
            ["asterisk", "-rx", command], capture_output=True, text=True, timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"asterisk CLI failed: {exc}"
    text = (out.stdout or "") + (out.stderr or "")
    return out.returncode == 0, text.strip()


_ID_RE = re.compile(r"id\s+([0-9a-fx]+)", re.IGNORECASE)


def parse_result(ok: bool, output: str) -> tuple[bool, str | None, str]:
    """chan_quectel answers e.g. "[quectel0] SMS queued for send with id 0x5562..." on success."""
    low = output.lower()
    if not ok or "error" in low or "not found" in low or "no such" in low or "can't" in low:
        return False, None, output[:300]
    m = _ID_RE.search(output)
    return True, (m.group(1) if m else None), output[:300]


def handle_send(body: dict, cli=run_cli) -> tuple[int, dict]:
    device = str(body.get("device") or "")
    to = str(body.get("to") or "").replace(" ", "")
    text = body.get("text") if isinstance(body.get("text"), str) else ""
    if not DEVICE_RE.match(device):
        return 400, {"ok": False, "error": "bad_device"}
    if not NUMBER_RE.match(to):
        return 400, {"ok": False, "error": "bad_number"}
    if not text.strip() or len(text) > MAX_TEXT:
        return 400, {"ok": False, "error": "bad_text"}
    ok, out = cli(build_command(device, to, text))
    ok, sms_id, detail = parse_result(ok, out)
    if not ok:
        log.warning("SMS to %s on %s failed: %s", to[-4:], device, detail)
        return 502, {"ok": False, "error": "modem_refused", "detail": detail}
    return 200, {"ok": True, "id": sms_id, "parts": sms_parts(text)}


MODEM_COMMANDS = {"restart": "quectel restart now {device}", "reset": "quectel reset {device}"}


def handle_restart(body: dict, cli=run_cli) -> tuple[int, dict]:
    """3.14 self-healing: the Nida watchdog asks for a modem restart (UNVERIFIED on a real EC25)."""
    device = str(body.get("device") or "")
    mode = str(body.get("mode") or "restart")
    if not DEVICE_RE.match(device):
        return 400, {"ok": False, "error": "bad_device"}
    if mode not in MODEM_COMMANDS:
        return 400, {"ok": False, "error": "bad_mode"}
    ok, out = cli(MODEM_COMMANDS[mode].format(device=device))
    low = out.lower()
    if not ok or "not found" in low or "no such" in low or "error" in low or "unknown" in low:
        log.warning("modem %s on %s failed: %s", mode, device, out[:200])
        return 502, {"ok": False, "error": "modem_refused", "detail": out[:300]}
    log.info("modem %s requested on %s", mode, device)
    return 200, {"ok": True, "detail": out[:300] or "ok"}


ROUTES = {"/sms/send": handle_send, "/modem/restart": handle_restart}


class Handler(BaseHTTPRequestHandler):
    server_version = "nida-sms/1"
    token = ""
    timeout = 15  # a client that never finishes sending its body frees the thread

    def log_message(self, fmt, *args):  # no request logs (phone numbers)
        return

    def _reply(self, code: int, data: dict) -> None:
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            self._reply(200, {"ok": True})
        else:
            self._reply(404, {"ok": False})

    def do_POST(self):  # noqa: N802
        route = ROUTES.get(self.path)
        if route is None:
            return self._reply(404, {"ok": False})
        got = self.headers.get("X-Internal-Token", "")
        if not self.token or not hmac.compare_digest(got.encode(), self.token.encode()):
            return self._reply(401, {"ok": False, "error": "bad_token"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0 or length > 20_000:
            return self._reply(400, {"ok": False, "error": "bad_body"})
        try:
            body = json.loads(self.rfile.read(length))
        except (ValueError, TimeoutError, OSError):
            return self._reply(400, {"ok": False, "error": "bad_json"})
        code, data = route(body if isinstance(body, dict) else {}, run_cli)
        return self._reply(code, data)


def make_server(token: str, port: int = 8089, bind: str = "0.0.0.0") -> ThreadingHTTPServer:  # noqa: S104
    handler = type("BoundHandler", (Handler,), {"token": token})
    return ThreadingHTTPServer((bind, port), handler)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("INTERNAL_API_TOKEN", "")
    if not token:
        raise SystemExit("INTERNAL_API_TOKEN is required")
    try:
        port = int(os.environ.get("SMS_GATEWAY_PORT", "") or 8089)
    except ValueError:
        raise SystemExit("SMS_GATEWAY_PORT must be a port number") from None
    srv = make_server(token, port, os.environ.get("SMS_GATEWAY_BIND", "0.0.0.0"))  # noqa: S104
    log.info("SMS gateway listening on %s", port)
    srv.serve_forever()


if __name__ == "__main__":
    main()
