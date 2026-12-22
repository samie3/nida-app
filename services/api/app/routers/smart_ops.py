"""Smart Ops router for Nida AI: SIM auto-heal, 0-100 lead scoring, and compact analytics."""

from __future__ import annotations

import os

from fastapi import APIRouter

from app.addon_scope import OrgEngines, current_org_id
from app.lead_scorer import load_kb, save_kb, score_lead, score_leads_batch
from app.system_health_heal import SystemHealthHealer, build_compact_analytics

router = APIRouter(prefix="/api/v1", tags=["smart-ops"])


def _data_dir() -> str:
    env_d = os.environ.get("SMART_OPS_DIR") or os.environ.get("SOCIAL_OUTREACH_DIR")
    if env_d:
        return env_d
    if os.path.isdir("/data/uploads"):
        return "/data/uploads/smart_ops"
    return "/tmp/nida_smart_ops"


_DIR = _data_dir()
try:
    from app.routers.social_outreach import _SOCIAL as _NIDA_SOCIAL
except Exception:
    _NIDA_SOCIAL = None

# One healer + lead-scoring KB per company; the KB is saved in Postgres `org_addon_settings`.
_HEALER = OrgEngines(
    "smart_ops",
    _DIR,
    lambda d: SystemHealthHealer(
        d,
        system_name="nida-ai",
        social_store_fn=(lambda: _NIDA_SOCIAL) if _NIDA_SOCIAL is not None else None,
    ),
    files=("lead_scorer_kb.json",),
)


def _org_dir() -> str:
    """This company's folder (its saved lead-scoring KB is restored there first)."""
    _HEALER.current()
    return _HEALER.current_dir()


@router.get("/system/health")
def nida_system_health():
    return _HEALER.check_health(auto_heal=False)


@router.post("/system/self-heal")
def nida_system_self_heal():
    return _HEALER.run_self_heal()


@router.get("/system/analytics")
def nida_system_analytics():
    return build_compact_analytics(_org_dir(), social_store=_NIDA_SOCIAL)


@router.post("/leads/score")
def nida_leads_score(body: dict):
    b = body or {}
    d = _org_dir()
    kb = load_kb(d, b.get("kb"))
    if isinstance(b.get("leads"), list):
        return score_leads_batch(
            b["leads"],
            kb=kb,
            data_dir=d,
            filter_keep=bool(b.get("filter_keep", False)),
            persist_summary=bool(b.get("persist_summary", True)),
        )
    lead = b.get("lead") if isinstance(b.get("lead"), dict) else b
    return score_lead(lead, kb)


@router.get("/leads/kb")
def nida_leads_kb_get():
    return load_kb(_org_dir())


@router.post("/leads/kb")
def nida_leads_kb_post(body: dict):
    kb = save_kb(_org_dir(), body or {})
    _HEALER.persist(current_org_id())
    return kb
