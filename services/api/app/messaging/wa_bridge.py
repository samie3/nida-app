"""Client for the WhatsApp-by-QR sidecar (`services/wa-bridge`, like WhatsApp Web).

The bridge keeps one linked WhatsApp session per company. The API only proxies it:
start (returns a QR to scan), status, send text, log out. Inbound messages and link changes come back
to `/internal/wa-bridge/*` with the shared internal token.

WA_BRIDGE_URL empty = the feature is off (the web app hides the QR option).
"""

from __future__ import annotations

import uuid

import httpx

from app.config import get_settings
from app.key_manager.errors import ProviderError

# Tests swap this for an httpx.MockTransport (no real bridge, no real WhatsApp).
transport: httpx.BaseTransport | None = None


def available() -> bool:
    return bool(get_settings().wa_bridge_url)


def _client() -> httpx.Client:
    s = get_settings()
    return httpx.Client(
        base_url=s.wa_bridge_url.rstrip("/"),
        timeout=s.wa_bridge_timeout_seconds,
        headers={"X-Internal-Token": s.internal_api_token},
        transport=transport,
        trust_env=False,
    )


def _call(method: str, path: str, json: dict | None = None) -> dict:
    if not available():
        raise ProviderError("bad_request", "wa_bridge_off")
    try:
        with _client() as c:
            r = c.request(method, path, json=json)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "wa_bridge_timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("network", "wa_bridge_unreachable") from exc
    if r.status_code == 409:
        raise ProviderError("bad_request", "wa_qr_not_linked")
    if r.status_code >= 400:
        raise ProviderError.from_status(r.status_code, f"wa_bridge_http_{r.status_code}")
    return r.json() if r.content else {}


def _norm(data: dict) -> dict:
    return {
        "status": str(data.get("status") or "disconnected"),  # qr | connecting | connected | disconnected
        "qr": data.get("qr") or None,  # data:image/png;base64,...
        "phone": str(data.get("phone") or ""),
        "name": str(data.get("name") or ""),
    }


def start(org_id: uuid.UUID) -> dict:
    return _norm(_call("POST", f"/sessions/{org_id}/start"))


def status(org_id: uuid.UUID) -> dict:
    return _norm(_call("GET", f"/sessions/{org_id}"))


def logout(org_id: uuid.UUID) -> None:
    _call("DELETE", f"/sessions/{org_id}")


def send_text(org_id: uuid.UUID, to: str, text: str) -> str:
    """Send a text through the linked phone. Returns the WhatsApp message id."""
    data = _call("POST", f"/sessions/{org_id}/send", {"to": to.lstrip("+"), "text": text[:4096]})
    return str(data.get("id") or "")
