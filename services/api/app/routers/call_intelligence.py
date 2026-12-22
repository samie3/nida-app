from __future__ import annotations

import os

from fastapi import APIRouter
from sqlalchemy import func, select

from app.addon_scope import OrgEngines, load_addon_data
from app.call_intelligence_ava import (
    CallIntelligenceStore,
    evaluate_dial_skip,
    evaluate_one_ring_cutoff,
    parse_ec25_disconnect_state,
    settings_from_saved,
)
from app.deps import CanView, TenantContext

router = APIRouter(tags=["call-intelligence"])
_DATA_DIR = os.environ.get(
    "NIDA_DATA_DIR",
    "/data/uploads/call_intel" if os.path.isdir("/data/uploads") else "/tmp/nida_call_intel",
)
ADDON = "call_intelligence"
STATE_FILE = "call_intelligence_ava.json"
# One store per company (settings in Postgres `org_addon_settings`, see app/addon_scope.py).
_STORE = OrgEngines(
    ADDON, _DATA_DIR, lambda d: CallIntelligenceStore(d, app_name="nida-ai"), files=(STATE_FILE,)
)

# Where each Quick Launch step is fixed (web routes, locale added by the web app).
READINESS_LINKS = {"hardware": "/phones", "ai_voice": "/agent-studio", "kb_leads": "/leads"}


def get_call_intelligence_settings() -> dict:
    """Call Intelligence settings of the company of the current request."""
    return _STORE.get_settings()


def call_intelligence_settings_for(db, org_id) -> dict:
    """Saved Call Intelligence settings of one company (defaults when it never changed them).

    Read straight from Postgres, so the voice worker gets the call's own company settings."""
    saved = load_addon_data(db, org_id, ADDON) or {}
    return settings_from_saved(saved.get(STATE_FILE))


def _probe_onboarding_readiness(db=None) -> dict:
    """Real readiness of this company: a phone line, an AI caller, and customers to call.

    `db` is the caller's org-scoped session, so the counts are this company's only."""
    transport = os.environ.get("CALL_TRANSPORT", "fake")
    agents_count = 0
    contacts_count = 0
    lines_count = 0
    try:
        from app.models import Agent, Contact, SimLine

        if db is not None:
            agents_count = int(db.execute(select(func.count()).select_from(Agent)).scalar() or 0)
            contacts_count = int(db.execute(select(func.count()).select_from(Contact)).scalar() or 0)
            lines_count = int(db.execute(select(func.count()).select_from(SimLine)).scalar() or 0)
    except Exception:  # noqa: S110 (readiness is a hint; zero counts mean "not ready yet")
        pass
    return {
        "hardware_ready": lines_count > 0,
        "hardware_detail": f"lines:{lines_count}",
        "ai_ready": agents_count > 0,
        "ai_detail": f"agents:{agents_count}",
        "kb_ready": contacts_count > 0,
        "kb_detail": f"contacts:{contacts_count}",
        "links": READINESS_LINKS,
        "counts": {
            "agents": agents_count,
            "contacts": contacts_count,
            "lines": lines_count,
            "transport": transport,
        },
    }


@router.get("/call-intelligence/status")
@router.get("/api/call-intelligence/status")
def get_status():
    return _STORE.get_status()


@router.get("/call-intelligence/settings")
@router.get("/api/call-intelligence/settings")
def get_settings():
    return {"ok": True, "settings": _STORE.get_settings()}


@router.post("/call-intelligence/settings")
@router.post("/api/call-intelligence/settings")
def update_settings(body: dict):
    return {"ok": True, "settings": _STORE.update_settings(body or {}), "status": _STORE.get_status()}


@router.post("/call-intelligence/analyze")
@router.post("/api/call-intelligence/analyze")
def analyze_turn(body: dict):
    b = body or {}
    res = _STORE.analyze_turn(
        str(b.get("user_text", "")),
        assistant_text=str(b.get("assistant_text", "")),
        turn_index=int(b.get("turn_index", 1)),
        current_lang=str(b.get("current_lang", "ar-SA")),
        offtopic_strikes=int(b.get("offtopic_strikes", 0)),
    )
    if b.get("ec25_line"):
        res["ec25"] = parse_ec25_disconnect_state(str(b.get("ec25_line")))
    return {"ok": True, **res}


@router.post("/call-intelligence/dial-eval")
@router.post("/api/call-intelligence/dial-eval")
def dial_eval(body: dict):
    b = body or {}
    cfg = _STORE.get_settings()
    return {
        "ok": True,
        "instant_skip": evaluate_dial_skip(
            modem_event=str(b.get("modem_event", "")),
            ring_elapsed_s=float(b.get("ring_elapsed_s", 0.0)),
            is_voicemail=bool(b.get("is_voicemail", False)),
            settings=cfg,
        ),
        "one_ring": evaluate_one_ring_cutoff(
            dial_elapsed_s=float(b.get("dial_elapsed_s", b.get("ring_elapsed_s", 0.0))),
            clcc_state=b.get("clcc_state"),
            settings=cfg,
            alert_elapsed_s=b.get("alert_elapsed_s"),
        ),
    }


@router.get("/call-intelligence/onboarding/status")
@router.get("/api/call-intelligence/onboarding/status")
def onboarding_status(ctx: TenantContext = CanView):
    probe = _probe_onboarding_readiness(ctx.db)
    res = _STORE.get_onboarding_status(probe)
    res["counts"] = probe["counts"]
    return res


@router.post("/call-intelligence/onboarding/dismiss")
@router.post("/api/call-intelligence/onboarding/dismiss")
def onboarding_dismiss(body: dict = None):
    b = body or {}
    return {"ok": True, "dismissed": _STORE.set_onboarding_dismissed(bool(b.get("dismissed", True)))}
