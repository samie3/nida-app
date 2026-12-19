"""Phase 4 service-to-service endpoints (jobs worker + voice worker). Same shared token as `/internal/*`.

* POST /internal/smart/tick           every 5 min: A/B auto-winners, research for queued leads, purge.
* POST /internal/smart/daily          hourly: reactivation (daily), nightly sparring, weekly coaching.
* GET  /internal/smart/calls/{id}/agent    the compiled agent for a phone call, every upgrade applied.
* POST /internal/smart/calls/{id}/metrics  first-reply latencies (+ mode, dialect) at the end of a call.
* POST /internal/smart/calls/{id}/shadow   shadow mode: draft what the AI would say (logged only).
"""

import logging
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import clock
from app.db import SessionLocal
from app.key_manager import KeyManager
from app.models import AbTest, Call, Campaign, CampaignLead, Contact, ContactResearch, Org
from app.routers.internal import require_internal
from app.smart import ab_test, coaching, get_smart, metrics, reactivation, research, shadow, sparring
from app.smart.context import compile_for_call
from app.tenancy import scope_session

log = logging.getLogger("nida.smart")
router = APIRouter(
    prefix="/internal/smart",
    tags=["internal"],
    include_in_schema=False,
    dependencies=[Depends(require_internal)],
)
RESEARCH_PER_TICK = 10


def _orgs() -> list[uuid.UUID]:
    with SessionLocal() as raw:
        return list(raw.execute(select(Org.id).where(Org.is_active.is_(True))).scalars())


def _call_session(call_id: uuid.UUID):
    with SessionLocal() as raw:
        org_id = raw.execute(select(Call.org_id).where(Call.id == call_id)).scalar_one_or_none()
    if org_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    db = scope_session(SessionLocal(), org_id)
    return db, db.get(Org, org_id), db.get(Call, call_id)


def tick_org(db, org: Org, now: datetime) -> dict:
    out = {"decided": 0, "researched": 0, "purged": 0}
    for test in db.execute(select(AbTest).where(AbTest.status == "running")).scalars():
        before = test.status
        ab_test.evaluate(db, test, now)
        out["decided"] += int(test.status != before)
    db.commit()
    s = get_smart(db)
    if s.enrichment_enabled:
        researched = select(ContactResearch.contact_id)
        ids = list(
            db.execute(
                select(CampaignLead.contact_id)
                .join(Campaign, Campaign.id == CampaignLead.campaign_id)
                .where(
                    Campaign.status == "running",
                    CampaignLead.status == "pending",
                    CampaignLead.contact_id.not_in(researched),
                )
                .limit(RESEARCH_PER_TICK)
            ).scalars()
        )
        for cid in ids:
            contact = db.get(Contact, cid)
            if contact is not None:
                research.research_contact(db, org, s, contact, now)
                db.commit()
                out["researched"] += 1
    out["purged"] = research.purge_expired(db, now)
    db.commit()
    return out


@router.post("/tick")
def smart_tick() -> dict:
    now = clock.now()
    totals = {"orgs": 0, "decided": 0, "researched": 0, "purged": 0}
    for org_id in _orgs():
        with scope_session(SessionLocal(), org_id) as db:
            try:
                r = tick_org(db, db.get(Org, org_id), now)
            except Exception:  # one org's problem must not stop the others
                db.rollback()
                log.exception("smart tick failed for org %s", org_id)
                continue
            totals["orgs"] += 1
            for k in ("decided", "researched", "purged"):
                totals[k] += r[k]
    return totals


def _has_llm(db) -> bool:
    return bool(KeyManager(db).provider_order("llm"))


def daily_org(db, org: Org, now: datetime) -> dict:
    out = {"reactivation": reactivation.run_all(db, now), "sparring": 0, "coaching": False}
    db.commit()
    s = get_smart(db)
    local = now.astimezone(ZoneInfo(org.timezone or "Asia/Riyadh"))
    # Nightly sparring between 01:00 and 05:00 local, once a day, only with an AI key.
    if s.nightly_sparring and 1 <= local.hour < 5 and _has_llm(db):
        if s.last_sparring_at is None or now - s.last_sparring_at > timedelta(hours=20):
            out["sparring"] = sparring.nightly(db, org, now)
            s.last_sparring_at = now
            db.commit()
    if s.weekly_coaching and (s.last_coaching_at is None or now - s.last_coaching_at >= timedelta(days=7)):
        has_calls = db.execute(
            select(Call.id).where(Call.created_at >= now - timedelta(days=7)).limit(1)
        ).first()
        if has_calls:
            coaching.build(db, org, now)
            out["coaching"] = True
        s.last_coaching_at = now
        db.commit()
    return out


@router.post("/daily")
def smart_daily() -> dict:
    now = clock.now()
    done = 0
    for org_id in _orgs():
        with scope_session(SessionLocal(), org_id) as db:
            try:
                daily_org(db, db.get(Org, org_id), now)
                done += 1
            except Exception:
                db.rollback()
                log.exception("smart daily failed for org %s", org_id)
    return {"orgs": done}


@router.get("/calls/{call_id}/agent")
def call_agent(call_id: uuid.UUID) -> dict:
    db, org, call = _call_session(call_id)
    with db:
        compiled = compile_for_call(db, org, call)
        if compiled is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no_agent")
        km = KeyManager(db)
        compiled["llm_order"] = km.provider_order("llm")
        compiled["tts_order"] = km.provider_order("tts")
        compiled["realtime_order"] = km.provider_order("realtime")
        db.commit()
        return compiled


class MetricsIn(BaseModel):
    latencies_ms: list[int] = Field(default_factory=list, max_length=500)
    first_greeting_ms: int | None = Field(default=None, ge=0, le=120_000)
    mode: str = Field(default="", max_length=16)
    provider: str = Field(default="", max_length=32)
    dialect: str | None = Field(default=None, max_length=16)


@router.post("/calls/{call_id}/metrics")
def call_metrics(call_id: uuid.UUID, body: MetricsIn) -> dict:
    db, org, call = _call_session(call_id)
    with db:
        row = metrics.record_latency(
            db, call.id, body.latencies_ms, body.first_greeting_ms, body.mode, body.provider, body.dialect
        )
        db.commit()
        return {"ok": True, "p50_ms": row.p50_ms, "p95_ms": row.p95_ms}


class ShadowIn(BaseModel):
    customer_text: str = Field(min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=60)


@router.post("/calls/{call_id}/shadow")
def call_shadow(call_id: uuid.UUID, body: ShadowIn) -> dict:
    db, org, call = _call_session(call_id)
    with db:
        if not get_smart(db).shadow_enabled:
            return {"ok": False, "reason": "shadow_off"}
        try:
            row = shadow.live(db, org, call, body.customer_text, body.history)
        except Exception as exc:  # noqa: BLE001 - no AI key etc.: the human call goes on regardless
            return {"ok": False, "reason": type(exc).__name__}
        db.commit()
        return {"ok": True, "suggestion": row.suggestion, "turn_index": row.turn_index}
