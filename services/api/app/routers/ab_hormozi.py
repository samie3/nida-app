"""Hormozi Persuasion & Auto-Winning A/B Testing + Curated Voice Library router for Nida AI."""

import os

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.ab_hormozi_engine import ABHormoziEngine
from app.addon_scope import OrgEngines

router = APIRouter(tags=["ab-testing"])


def _pick_dir() -> str:
    env_d = os.environ.get("AB_HORMOZI_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/ab_hormozi"
    return "/tmp/nida_ab_hormozi"


# One engine per company; settings in Postgres `org_addon_settings`, see app/addon_scope.py.
_ENGINE = OrgEngines("ab_hormozi", _pick_dir, ABHormoziEngine, files=("ab_hormozi_settings.json",))
_APPROVED_VOICES = [
    {
        "id": "gemini_sulafat",
        "name": "Sulafat",
        "name_ar": "سلفات",
        "provider": "Google Gemini Live",
        "dialect": "Saudi female · سعودية",
        "offline": False,
        "approved": True,
    },
    {
        "id": "groq_noura",
        "name": "Noura",
        "name_ar": "نورة",
        "provider": "Groq Orpheus Saudi",
        "dialect": "Saudi female · سعودية",
        "offline": False,
        "approved": True,
    },
    {
        "id": "groq_lulwa",
        "name": "Lulwa",
        "name_ar": "لولوة",
        "provider": "Groq Orpheus Saudi",
        "dialect": "Saudi female · سعودية",
        "offline": False,
        "approved": True,
    },
    {
        "id": "groq_aisha",
        "name": "Aisha",
        "name_ar": "عائشة",
        "provider": "Groq Orpheus Saudi",
        "dialect": "Saudi female · سعودية",
        "offline": False,
        "approved": True,
    },
    {
        "id": "cartesia_alia",
        "name": "Alia",
        "name_ar": "عالية",
        "provider": "Cartesia Sonic",
        "dialect": "Arabic female · عربية",
        "offline": False,
        "approved": True,
    },
    {
        "id": "cartesia_layan",
        "name": "Layan",
        "name_ar": "ليان",
        "provider": "Cartesia Sonic",
        "dialect": "Arabic female · عربية",
        "offline": False,
        "approved": True,
    },
    {
        "id": "nabra7m",
        "name": "Nabra Saudi 7M",
        "name_ar": "نبرة السعودية 7M",
        "provider": "Nabra (offline)",
        "dialect": "Saudi female · سعودية",
        "offline": True,
        "approved": True,
    },
]


@router.get("/static/ab_hormozi_ui.js")
def nida_ab_ui_js():
    return FileResponse(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ab_hormozi_ui.js"),
        media_type="application/javascript",
    )


@router.get("/api/ab-testing/status")
@router.get("/api/v1/ab-testing/status")
def ab_status():
    return _ENGINE.get_status()


@router.post("/api/ab-testing/pick")
@router.post("/api/v1/ab-testing/pick")
def ab_pick(body: dict):
    b = body or {}
    return _ENGINE.pick_variant(
        channel=str(b.get("channel") or "call"),
        context=b,
        count_impression=bool(b.get("count_impression", False)),
    )


@router.post("/api/ab-testing/record")
@router.post("/api/v1/ab-testing/record")
def ab_record(body: dict):
    return _ENGINE.record_outcome(body or {})


@router.post("/api/ab-testing/variants")
@router.post("/api/v1/ab-testing/variants")
def ab_variants(body: dict):
    return _ENGINE.upsert_variant(body or {})


@router.post("/api/ab-testing/toggle")
@router.post("/api/v1/ab-testing/toggle")
def ab_toggle(body: dict):
    return {"ok": True, "settings": _ENGINE.update_settings(body or {}), "status": _ENGINE.get_status()}


@router.post("/api/ab-testing/reset")
@router.post("/api/v1/ab-testing/reset")
def ab_reset(body: dict = None):
    b = body or {}
    return _ENGINE.reset_metrics(variant_id=b.get("variant_id"))


@router.get("/api/voices/library")
@router.get("/api/v1/voices/library")
def nida_voices_library():
    return {"ok": True, "voices": _APPROVED_VOICES}
