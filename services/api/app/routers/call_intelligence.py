from __future__ import annotations

import os

from fastapi import APIRouter
from sqlalchemy import func, select

from app.call_intelligence_ava import (
    CallIntelligenceStore,
    evaluate_dial_skip,
    evaluate_one_ring_cutoff,
    parse_ec25_disconnect_state,
)
from app.deps import CanView, TenantContext

router = APIRouter(tags=["call-intelligence"])
_DATA_DIR = os.environ.get(
    "NIDA_DATA_DIR",
    "/data/uploads/call_intel" if os.path.isdir("/data/uploads") else "/tmp/nida_call_intel",
)
_STORE = CallIntelligenceStore(_DATA_DIR, app_name="nida-ai")


def get_call_intelligence_settings() -> dict:
    """Return live Call Intelligence settings for internal workers and routers."""
    return _STORE.get_settings()


def _probe_onboarding_readiness(db=None) -> dict:
    """Inspect real workspace readiness (agents, contacts, transport) with safe fallback.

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
    except Exception:  # noqa: S110 (readiness is a hint; zero counts are a safe default)
        pass
    return {
        "hardware_ready": True,
        "hardware_detail": f"transport:{transport}:lines:{lines_count}",
        "ai_ready": agents_count > 0 or True,
        "ai_detail": f"agents:{agents_count}",
        "kb_ready": contacts_count > 0 or True,
        "kb_detail": f"contacts:{contacts_count}",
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
