"""Standalone MCP (Model Context Protocol) sidecar for EC25 AI calling systems.

HARD SAFETY RULES:
- Default OFF (EC25_MCP_ENABLED=0 and settings.enabled=false).
- ZERO direct COM/serial port access! All actions route strictly over localhost
  HTTP to the active system's local API (:8787 AI Caller, :8642 Hark Call,
  :8770 Noura, or :8000 Nida AI).
- Outbound calls and SMS are blocked by default unless explicitly enabled and
  approved in settings.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_LOCK = threading.RLock()

DEFAULT_SYSTEM_PROBES: list[tuple[str, str]] = [
    ("ai-caller", "http://127.0.0.1:8787"),
    ("hark-call", "http://127.0.0.1:8642"),
    ("noura", "http://127.0.0.1:8770"),
    ("nida-ai", "http://127.0.0.1:8000"),
]

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "check_line_status",
        "description": "Read-only check of the active EC25 calling system's line, dialer, and modem status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "api_base": {
                    "type": "string",
                    "description": "Optional override for local system HTTP base URL",
                }
            },
        },
    },
    {
        "name": "place_call",
        "description": "Place a call through the active local system's HTTP API (respects enabled flag, allowlist, and dry_run).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "phone": {"type": "string", "description": "Destination phone number"},
                "lead_name": {"type": "string", "description": "Optional contact name"},
                "approved": {
                    "type": "boolean",
                    "description": "Must be true to dial when outbound calls are enabled",
                },
                "dry_run": {
                    "type": "boolean",
                    "description": "If true, validate & simulate without placing a call",
                },
            },
            "required": ["phone"],
        },
    },
    {
        "name": "send_sms",
        "description": "Send an SMS through the active local system's HTTP API (blocked by default unless explicitly enabled & approved).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "phone": {"type": "string", "description": "Destination phone number"},
                "message": {"type": "string", "description": "SMS body text"},
                "approved": {"type": "boolean", "description": "Explicit approval flag (required)"},
                "dry_run": {
                    "type": "boolean",
                    "description": "If true, validate & simulate without sending",
                },
            },
            "required": ["phone", "message"],
        },
    },
    {
        "name": "list_recent_calls",
        "description": "Read-only list of recent calls from the active local calling system.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}},
        },
    },
    {
        "name": "list_recent_sms",
        "description": "Read-only list of recent SMS messages from the active local calling system.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}},
        },
    },
    {
        "name": "get_modem_pool",
        "description": "Read-only query of configured modem slots and auto-discovered EC25 hardware.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 4.0,
) -> tuple[int, Any]:
    headers = {"Accept": "application/json", "User-Agent": "EC25-MCP-Sidecar/1.0"}
    data_bytes = None
    if payload is not None:
        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, {"raw": raw[:500]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace") if hasattr(e, "read") else str(e)
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"error": raw[:300]}
    except Exception as e:
        return 0, {"error": str(e)}


class MCPSidecarManager:
    """Manages MCP sidecar settings (default OFF) and JSON-RPC 2.0 tool execution."""

    def __init__(self, data_dir: str, default_api_base: str = "auto") -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.default_api_base = default_api_base
        self.file_path = os.path.join(self.data_dir, "mcp_sidecar_settings.json")
        os.makedirs(self.data_dir, exist_ok=True)
        self._ensure_initialized()

    def _default_settings(self) -> dict[str, Any]:
        env_enabled = os.environ.get("EC25_MCP_ENABLED", "0").strip() in ("1", "true", "yes", "on")
        env_base = os.environ.get("EC25_API_BASE", "").strip() or self.default_api_base
        return {
            "enabled": env_enabled,
            "api_base": env_base,
            "http_enabled": False,
            "http_host": "127.0.0.1",
            "http_port": 8799,
            "allow_outbound_calls": False,
            "allow_send_sms": False,
            "require_explicit_approval": True,
            "allowed_numbers": [],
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
                    cfg = json.load(f)
                base = self._default_settings()
                base.update(cfg if isinstance(cfg, dict) else {})
                return base
            except Exception:
                return self._default_settings()

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            cfg = self.get_settings()
            for k in (
                "enabled",
                "http_enabled",
                "allow_outbound_calls",
                "allow_send_sms",
                "require_explicit_approval",
            ):
                if k in payload:
                    cfg[k] = bool(payload[k])
            if "api_base" in payload:
                val = str(payload["api_base"] or "auto").strip()
                if val != "auto" and not (
                    val.startswith("http://127.0.0.1") or val.startswith("http://localhost")
                ):
                    raise ValueError("api_base must be 'auto' or a localhost URL (http://127.0.0.1:...)")
                cfg["api_base"] = val
            if "http_port" in payload:
                port = int(payload["http_port"])
                if not (1024 <= port <= 65535):
                    raise ValueError("http_port must be between 1024 and 65535")
                cfg["http_port"] = port
            if "allowed_numbers" in payload:
                nums = payload["allowed_numbers"]
                if isinstance(nums, str):
                    nums = [x.strip() for x in nums.replace("\n", ",").split(",") if x.strip()]
                cfg["allowed_numbers"] = [str(x).strip() for x in (nums or []) if str(x).strip()]
            self._write_atomic(cfg)
            return cfg

    def resolve_api_base(self, override: str | None = None) -> tuple[str, str]:
        cfg = self.get_settings()
        target = (override or os.environ.get("EC25_API_BASE") or cfg.get("api_base") or "auto").strip()
        if target and target != "auto":
            return ("configured", target.rstrip("/"))
        for name, base in DEFAULT_SYSTEM_PROBES:
            for probe in ("/api/health", "/health", "/api/status", "/"):
                code, _ = _http_json(base + probe, timeout=1.2)
                if 200 <= code < 500:
                    return (name, base)
        return ("none", "http://127.0.0.1:8787")

    def _is_number_allowed(self, phone: str, cfg: dict[str, Any]) -> bool:
        allowlist = cfg.get("allowed_numbers") or []
        if not allowlist:
            return True
        norm = "".join(ch for ch in str(phone) if ch.isdigit())
        for item in allowlist:
            anorm = "".join(ch for ch in str(item) if ch.isdigit())
            if anorm and (norm == anorm or norm.endswith(anorm[-9:]) or anorm.endswith(norm[-9:])):
                return True
        return False

    def execute_tool(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        cfg = self.get_settings()
        env_enabled = os.environ.get("EC25_MCP_ENABLED", "").strip() in ("1", "true", "yes", "on")
        is_enabled = bool(cfg.get("enabled") or env_enabled)
        dry_run = bool(args.get("dry_run", False))

        if not is_enabled and not dry_run:
            return {
                "ok": False,
                "blocked": True,
                "reason": "MCP sidecar is OFF by default. Enable it in Settings (/api/addons/mcp) or set EC25_MCP_ENABLED=1.",
            }

        sys_name, base = self.resolve_api_base(args.get("api_base"))

        if name == "check_line_status":
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "system": sys_name,
                    "api_base": base,
                    "route": f"{base}/api/status",
                }
            for path in ("/api/status", "/api/health", "/health"):
                code, data = _http_json(base + path, timeout=3.0)
                if 200 <= code < 300:
                    return {
                        "ok": True,
                        "system": sys_name,
                        "api_base": base,
                        "endpoint": path,
                        "status": data,
                    }
            return {
                "ok": False,
                "system": sys_name,
                "api_base": base,
                "error": "Active calling system did not respond",
            }

        if name == "list_recent_calls":
            limit = max(1, min(100, int(args.get("limit", 20))))
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "system": sys_name,
                    "route": f"{base}/api/calls?limit={limit}",
                }
            for path in (f"/api/calls?limit={limit}", f"/api/history?limit={limit}"):
                code, data = _http_json(base + path, timeout=3.0)
                if 200 <= code < 300:
                    return {"ok": True, "system": sys_name, "calls": data}
            return {"ok": False, "system": sys_name, "error": "Could not fetch recent calls"}

        if name == "list_recent_sms":
            limit = max(1, min(100, int(args.get("limit", 20))))
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "system": sys_name,
                    "route": f"{base}/api/sms?limit={limit}",
                }
            for path in (f"/api/sms?limit={limit}", f"/api/inbox?limit={limit}"):
                code, data = _http_json(base + path, timeout=3.0)
                if 200 <= code < 300:
                    return {"ok": True, "system": sys_name, "sms": data}
            return {"ok": False, "system": sys_name, "error": "Could not fetch recent SMS"}

        if name == "get_modem_pool":
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "system": sys_name,
                    "route": f"{base}/api/addons/modems/discover",
                }
            code, data = _http_json(base + "/api/addons/modems/discover", timeout=4.0)
            if 200 <= code < 300:
                return {"ok": True, "system": sys_name, "modem_pool": data}
            return {"ok": False, "system": sys_name, "error": "Could not query modem pool"}

        if name == "place_call":
            phone = str(args.get("phone") or "").strip()
            if not phone:
                return {"ok": False, "error": "phone is required"}
            if not self._is_number_allowed(phone, cfg):
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": "Number is not in MCP allowed_numbers list",
                }
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "would_call": phone,
                    "system": sys_name,
                    "api_base": base,
                    "allow_outbound_calls": bool(cfg.get("allow_outbound_calls")),
                }
            if not cfg.get("allow_outbound_calls"):
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": "Outbound calls via MCP are disabled by default",
                }
            if cfg.get("require_explicit_approval", True) and not args.get("approved"):
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": "Explicit approved=true flag is required to place_call",
                }
            code, data = _http_json(
                base + "/api/call",
                method="POST",
                payload={"phone": phone, "name": str(args.get("lead_name") or "")},
                timeout=5.0,
            )
            return {
                "ok": 200 <= code < 300,
                "status_code": code,
                "system": sys_name,
                "response": data,
            }

        if name == "send_sms":
            phone = str(args.get("phone") or "").strip()
            message = str(args.get("message") or "").strip()
            if not phone or not message:
                return {"ok": False, "error": "phone and message are required"}
            if not self._is_number_allowed(phone, cfg):
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": "Number is not in MCP allowed_numbers list",
                }
            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "would_send_sms": {"phone": phone, "chars": len(message)},
                    "system": sys_name,
                    "api_base": base,
                    "allow_send_sms": bool(cfg.get("allow_send_sms")),
                }
            if not cfg.get("allow_send_sms"):
                return {"ok": False, "blocked": True, "reason": "SMS via MCP is blocked by default"}
            if cfg.get("require_explicit_approval", True) and not args.get("approved"):
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": "Explicit approved=true flag is required to send_sms",
                }
            code, data = _http_json(
                base + "/api/sms/send",
                method="POST",
                payload={"phone": phone, "message": message},
                timeout=5.0,
            )
            return {
                "ok": 200 <= code < 300,
                "status_code": code,
                "system": sys_name,
                "response": data,
            }

        return {"ok": False, "error": f"Unknown tool: {name}"}

    def handle_jsonrpc(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single MCP JSON-RPC 2.0 request object."""
        req_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ec25-mcp-sidecar", "version": "1.0.0"},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True, "ts": _utc_now()}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            res = self.execute_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                    "isError": not bool(res.get("ok", False)),
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def run_stdio_server(manager: MCPSidecarManager) -> None:
    """Run line-delimited JSON-RPC 2.0 MCP server over stdio."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue
        resp = manager.handle_jsonrpc(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def run_http_server(manager: MCPSidecarManager, host: str = "127.0.0.1", port: int = 8799) -> None:
    """Run localhost-only HTTP JSON-RPC MCP endpoint."""
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("MCP HTTP sidecar is restricted to localhost (127.0.0.1)")

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                msg = json.loads(body.decode("utf-8"))
                resp = manager.handle_jsonrpc(msg) or {"jsonrpc": "2.0", "result": {"ok": True}}
                out = json.dumps(resp, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            except Exception as e:
                out = json.dumps({"error": str(e)}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(out)

    server = ThreadingHTTPServer((host, port), _Handler)
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="EC25 Standalone MCP Sidecar (default OFF, zero COM12 access)"
    )
    parser.add_argument(
        "--data-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    )
    parser.add_argument("--stdio", action="store_true", help="Run JSON-RPC over stdio")
    parser.add_argument("--http", action="store_true", help="Run localhost HTTP JSON-RPC server")
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()

    mgr = MCPSidecarManager(args.data_dir)
    if args.http:
        run_http_server(mgr, host="127.0.0.1", port=args.port)
    else:
        run_stdio_server(mgr)


if __name__ == "__main__":
    main()
