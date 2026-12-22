"""EC25 Additive Modules router for Nida AI.

MCP sidecar, DTMF/forwarding, alerts/webhooks, multi-modem auto-discovery."""

import os

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.ec25_mcp_sidecar import MCPSidecarManager
from app.event_alerts_webhooks import EventAlertsWebhooks
from app.inbound_dtmf_router import InboundDTMFRouter
from app.multi_modem_registry import MultiModemRegistry

router = APIRouter(tags=["ec25-addons"])


def _pick_dir() -> str:
    env_d = os.environ.get("EC25_ADDONS_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/ec25_addons"
    return "/tmp/nida_ec25_addons"


_DATA_DIR = _pick_dir()
_MCP = MCPSidecarManager(_DATA_DIR, default_api_base="http://127.0.0.1:8000")
_DTMF = InboundDTMFRouter(_DATA_DIR)
_ALERTS = EventAlertsWebhooks(_DATA_DIR)
_MODEMS = MultiModemRegistry(_DATA_DIR, system_name="nida-ai")


@router.get("/static/inbound_addons_ui.js")
def nida_inbound_addons_js():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "inbound_addons_ui.js")
    return FileResponse(p, media_type="application/javascript")


@router.get("/api/addons/mcp")
def nida_addons_mcp_get():
    return _MCP.get_settings()


@router.post("/api/addons/mcp")
def nida_addons_mcp_post(body: dict):
    try:
        return _MCP.save_settings(body or {})
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.get("/api/addons/dtmf")
def nida_addons_dtmf_get():
    return _DTMF.get_settings()


@router.post("/api/addons/dtmf")
def nida_addons_dtmf_post(body: dict):
    try:
        return _DTMF.save_settings(body or {})
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/api/addons/dtmf/simulate")
def nida_addons_dtmf_sim(body: dict):
    b = body or {}
    return _DTMF.simulate_digit(
        digit=str(b.get("digit", "2")),
        caller_number=str(b.get("caller_number", "+966500000000")),
        override_target=str(b.get("override_target", "")),
        dry_run=bool(b.get("dry_run", True)),
    )


@router.get("/api/addons/alerts")
def nida_addons_alerts_get():
    return _ALERTS.get_public_config()


@router.post("/api/addons/alerts")
def nida_addons_alerts_post(body: dict):
    try:
        return _ALERTS.save_settings(body or {})
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/api/addons/alerts/test-sign")
def nida_addons_alerts_test_sign(body: dict = None):
    b = body or {}
    return _ALERTS.test_sign(
        event_type=str(b.get("event_type", "call_completed")),
        sample_payload=b.get("sample_payload"),
    )


@router.get("/api/addons/modems")
def nida_addons_modems_get():
    return _MODEMS.get_state(include_discovery=True)


@router.post("/api/addons/modems")
def nida_addons_modems_post(body: dict):
    try:
        return _MODEMS.save_config(body or {})
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.get("/api/addons/modems/discover")
def nida_addons_modems_discover():
    return _MODEMS.discover()
