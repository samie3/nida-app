"""Phase 4 "Smart upgrades" screen: settings + every upgrade's data and actions.

Reads need `viewer`; changing settings, tests and rules needs `admin`; practice (sparring) needs `agent`.
All queries run on the tenant-scoped session (`ctx.db`), so org isolation is automatic.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app import clock
from app.audit import audit
from app.compliance.engine import Rules
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.models import (
    AbTest,
    Agent,
    AgentVersion,
    Call,
    CallMetric,
    Campaign,
    CoachingReport,
    Contact,
    ContactResearch,
    Org,
    PipelineStage,
    ReactivationRule,
    ShadowSuggestion,
    SmartSettings,
    SparringSession,
    Tag,
    Voice,
)
from app.smart import (
    ab_test,
    best_time,
    coaching,
    get_smart,
    metrics,
    reactivation,
    research,
    shadow,
    sparring,
)
from app.smart import voices as voice_rules
from app.smart.dialect import DIALECTS
from app.text import Text

router = APIRouter(prefix="/smart", tags=["smart"])
OUTCOMES = (
    "meeting",
    "interested",
    "callback",
    "not_interested",
    "opt_out",
    "wrong_number",
    "voicemail",
    "other",
)


def _404():
    return HTTPException(status.HTTP_404_NOT_FOUND, "not_found")


def _422(code: str):
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, code)


def _org(ctx: TenantContext) -> Org:
    return ctx.db.get(Org, ctx.org_id)


# ============================================================ settings
class SettingsOut(BaseModel):
    best_time_enabled: bool
    best_time_min_samples: int
    best_time_max_defer_hours: int
    referral_enabled: bool
    referral_text_ar: str
    referral_text_en: str
    hijri_dates: bool
    enrichment_enabled: bool
    enrichment_providers: list[str]
    enrichment_retention_days: int
    shadow_enabled: bool
    voice_rules: list[dict]
    dialect_voices: dict
    nightly_sparring: bool
    weekly_coaching: bool
    telecom_sar_per_minute: float
    usd_to_sar: float
    latency_target_ms: int


class SettingsPatch(BaseModel):
    best_time_enabled: bool | None = None
    best_time_min_samples: int | None = Field(default=None, ge=0, le=10_000)
    best_time_max_defer_hours: int | None = Field(default=None, ge=1, le=168)
    referral_enabled: bool | None = None
    referral_text_ar: str | None = Field(default=None, max_length=500)
    referral_text_en: str | None = Field(default=None, max_length=500)
    hijri_dates: bool | None = None
    enrichment_enabled: bool | None = None
    enrichment_providers: list[Literal["company", "website"]] | None = Field(default=None, max_length=5)
    enrichment_retention_days: int | None = Field(default=None, ge=1, le=730)
    shadow_enabled: bool | None = None
    voice_rules: list[dict] | None = Field(default=None, max_length=30)
    dialect_voices: dict[str, str] | None = None
    nightly_sparring: bool | None = None
    weekly_coaching: bool | None = None
    telecom_sar_per_minute: float | None = Field(default=None, ge=0, le=100)
    usd_to_sar: float | None = Field(default=None, gt=0, le=100)
    latency_target_ms: int | None = Field(default=None, ge=300, le=10_000)

    @field_validator("dialect_voices")
    @classmethod
    def _dialects(cls, v):
        if v is None:
            return v
        bad = [k for k in v if k not in DIALECTS]
        if bad:
            raise ValueError("unknown dialect")
        return {k: str(x) for k, x in v.items() if x}


def _settings_out(s: SmartSettings) -> SettingsOut:
    return SettingsOut(
        **{
            k: getattr(s, k)
            for k in SettingsOut.model_fields
            if k not in ("telecom_sar_per_minute", "usd_to_sar")
        },
        telecom_sar_per_minute=float(s.telecom_sar_per_minute or 0),
        usd_to_sar=float(s.usd_to_sar or 0),
    )


def _check_voice(ctx: TenantContext, vid) -> str:
    try:
        v = ctx.db.get(Voice, uuid.UUID(str(vid)))
    except (TypeError, ValueError):
        v = None
    if v is None:
        raise _422("invalid_voice")
    return str(v.id)


@router.get("/settings", response_model=SettingsOut)
def get_settings(ctx: TenantContext = CanView):
    s = get_smart(ctx.db)
    ctx.db.commit()
    return _settings_out(s)


@router.patch("/settings", response_model=SettingsOut)
def patch_settings(body: SettingsPatch, ctx: TenantContext = CanAdmin):
    s = get_smart(ctx.db)
    data = body.model_dump(exclude_unset=True)
    if data.get("voice_rules") is not None:
        rules = []
        for r in data["voice_rules"]:
            if r.get("field") not in voice_rules.RULE_FIELDS or not str(r.get("equals", "")).strip():
                raise _422("invalid_rule")
            rules.append(
                {
                    "field": r["field"],
                    "equals": str(r["equals"]).strip()[:120],
                    "voice_id": _check_voice(ctx, r.get("voice_id")),
                }
            )
        data["voice_rules"] = rules
    if data.get("dialect_voices") is not None:
        data["dialect_voices"] = {k: _check_voice(ctx, v) for k, v in data["dialect_voices"].items()}
    for k in ("telecom_sar_per_minute", "usd_to_sar"):
        if data.get(k) is not None:
            data[k] = Decimal(str(data[k]))
    for k, v in data.items():
        if v is not None:
            setattr(s, k, v)
    audit(ctx.db, ctx, "smart.settings", "smart_settings", s.id, fields=sorted(data))
    ctx.db.commit()
    return _settings_out(s)


# ============================================================ overview (hub cards)
@router.get("/overview")
def overview(ctx: TenantContext = CanView) -> dict:
    db, now = ctx.db, clock.now()
    s = get_smart(db)
    week = now - timedelta(days=7)
    spar = db.execute(
        select(func.avg(SparringSession.score), func.count()).where(
            SparringSession.status == "scored", SparringSession.created_at >= now - timedelta(days=30)
        )
    ).one()
    latest = db.execute(select(CoachingReport).order_by(CoachingReport.created_at.desc())).scalars().first()
    lat = metrics.latency_report(db, s, 7, now)
    cost = metrics.cost_summary(db, s, now - timedelta(days=30), now)
    out = {
        "settings": _settings_out(s).model_dump(),
        "ab_running": db.execute(select(func.count()).where(AbTest.status == "running")).scalar_one(),
        "ab_decided": db.execute(select(func.count()).where(AbTest.status == "decided")).scalar_one(),
        "reactivation_rules": db.execute(
            select(func.count()).where(ReactivationRule.enabled.is_(True))
        ).scalar_one(),
        "researched": db.execute(select(func.count()).where(ContactResearch.status == "done")).scalar_one(),
        "sparring_avg": round(float(spar[0]), 1) if spar[0] is not None else None,
        "sparring_count": spar[1],
        "coaching_pending": sum(1 for x in (latest.suggestions or []) if x.get("status") == "pending")
        if latest
        else 0,
        "coaching_latest": latest.created_at.isoformat() if latest else None,
        "shadow_week": db.execute(
            select(func.count()).where(ShadowSuggestion.created_at >= week)
        ).scalar_one(),
        "latency": {k: lat[k] for k in ("p50_ms", "p95_ms", "target_ms", "turns", "meets_target")},
        "cost": {k: cost[k] for k in ("total_sar", "per_call_sar", "per_meeting_sar", "calls", "meetings")},
        "best_time_samples": len(best_time.samples(db, _org(ctx), now)),
    }
    db.commit()
    return out


# ============================================================ 4.6 best time
@router.get("/best-time")
def best_time_overview(ctx: TenantContext = CanView) -> dict:
    s = get_smart(ctx.db)
    data = best_time.heatmap(ctx.db, _org(ctx), clock.now())
    data["learning"] = data["samples"] < s.best_time_min_samples
    data["min_samples"] = s.best_time_min_samples
    ctx.db.commit()
    return data


@router.get("/best-time/contacts/{contact_id}")
def best_time_contact(contact_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    contact = ctx.db.get(Contact, contact_id)
    if contact is None:
        raise _404()
    org, now = _org(ctx), clock.now()
    s = get_smart(ctx.db)
    prof = best_time.profile_for(ctx.db, org, contact.id, now)
    p = best_time.plan(
        prof,
        Rules.load(ctx.db, org),
        now,
        min_samples=s.best_time_min_samples,
        max_defer_hours=s.best_time_max_defer_hours,
    )
    ctx.db.commit()
    return {
        "contact_samples": prof.samples,
        "org_samples": prof.org_samples,
        "best_hours": prof.best_hours(3),
        "learning": p.reason == "learning",
        "call_now": p.call_now,
        "next_best_at": p.best_at.isoformat() if p.best_at else None,
        "reason": p.reason,
    }


# ============================================================ 4.7 A/B tests
class VariantIn(BaseModel):
    key: Literal["A", "B"]
    agent_id: uuid.UUID
    version: int | None = Field(default=None, ge=1)
    label: str = Field(default="", max_length=80)


class AbIn(BaseModel):
    campaign_id: uuid.UUID
    name: str = Field(default="", max_length=200)
    variants: list[VariantIn] = Field(min_length=2, max_length=2)
    goal_outcomes: list[Literal[OUTCOMES]] = Field(
        default_factory=lambda: ["meeting", "interested"], min_length=1
    )  # type: ignore[valid-type]
    auto_winner: bool = True
    apply_winner: bool = True
    min_per_variant: int = Field(default=30, ge=5, le=10_000)
    confidence: float = Field(default=0.95, ge=0.8, le=0.999)


def _ab_out(db, t: AbTest, with_stats: bool = True) -> dict:
    camp = db.get(Campaign, t.campaign_id)
    stats = None
    if with_stats:
        stats = ab_test.evaluate(db, t, clock.now()) if t.status == "running" else ab_test.stats(db, t)
    out = {
        "id": str(t.id),
        "campaign_id": str(t.campaign_id),
        "campaign_name": camp.name if camp else "",
        "name": t.name,
        "status": t.status,
        "variants": t.variants,
        "goal_outcomes": t.goal_outcomes,
        "auto_winner": t.auto_winner,
        "apply_winner": t.apply_winner,
        "min_per_variant": t.min_per_variant,
        "confidence": t.confidence,
        "winner": t.winner,
        "decided_at": t.decided_at.isoformat() if t.decided_at else None,
        "decided_by": t.decided_by,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }
    if stats is not None:
        out["stats"] = stats
    return out


@router.get("/ab-tests")
def list_ab(ctx: TenantContext = CanView) -> list[dict]:
    rows = ctx.db.execute(select(AbTest).order_by(AbTest.created_at.desc())).scalars().all()
    out = [_ab_out(ctx.db, t) for t in rows]
    ctx.db.commit()
    return out


@router.post("/ab-tests", status_code=201)
def create_ab(body: AbIn, ctx: TenantContext = CanAdmin) -> dict:
    db = ctx.db
    camp = db.get(Campaign, body.campaign_id)
    if camp is None:
        raise _422("invalid_reference")
    if {v.key for v in body.variants} != {"A", "B"}:
        raise _422("need_a_and_b")
    if ab_test.running_test(db, camp.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "test_already_running")
    variants = []
    for v in sorted(body.variants, key=lambda x: x.key):
        agent = db.get(Agent, v.agent_id)
        if agent is None:
            raise _422("invalid_reference")
        if (
            v.version is not None
            and db.execute(
                select(AgentVersion.id).where(
                    AgentVersion.agent_id == agent.id, AgentVersion.version == v.version
                )
            ).first()
            is None
        ):
            raise _422("invalid_version")
        variants.append(
            {
                "key": v.key,
                "agent_id": str(agent.id),
                "version": v.version,
                "label": v.label or (f"{agent.name} v{v.version}" if v.version else agent.name),
            }
        )
    if (
        variants[0]["agent_id"] == variants[1]["agent_id"]
        and variants[0]["version"] == variants[1]["version"]
    ):
        raise _422("variants_identical")
    t = AbTest(
        campaign_id=camp.id,
        name=body.name or camp.name,
        variants=variants,
        goal_outcomes=list(body.goal_outcomes),
        auto_winner=body.auto_winner,
        apply_winner=body.apply_winner,
        min_per_variant=body.min_per_variant,
        confidence=body.confidence,
    )
    db.add(t)
    db.flush()
    audit(db, ctx, "ab_test.created", "ab_test", t.id, campaign=str(camp.id))
    db.commit()
    return _ab_out(db, t)


def _get_ab(ctx: TenantContext, test_id: uuid.UUID) -> AbTest:
    t = ctx.db.get(AbTest, test_id)
    if t is None:
        raise _404()
    return t


@router.get("/ab-tests/{test_id}")
def get_ab(test_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    out = _ab_out(ctx.db, _get_ab(ctx, test_id))
    ctx.db.commit()
    return out


class WinnerIn(BaseModel):
    key: Literal["A", "B"]


@router.post("/ab-tests/{test_id}/winner")
def pick_winner(test_id: uuid.UUID, body: WinnerIn, ctx: TenantContext = CanAdmin) -> dict:
    t = _get_ab(ctx, test_id)
    if t.status == "decided":
        raise HTTPException(status.HTTP_409_CONFLICT, "already_decided")
    ab_test.decide(ctx.db, t, body.key, clock.now(), "user")
    audit(ctx.db, ctx, "ab_test.winner", "ab_test", t.id, winner=body.key)
    ctx.db.commit()
    return _ab_out(ctx.db, t)


@router.post("/ab-tests/{test_id}/stop")
def stop_ab(test_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> dict:
    t = _get_ab(ctx, test_id)
    t.status = "stopped"
    ctx.db.commit()
    return _ab_out(ctx.db, t)


@router.delete("/ab-tests/{test_id}", status_code=204)
def delete_ab(test_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    ctx.db.delete(_get_ab(ctx, test_id))
    ctx.db.commit()
    return Response(status_code=204)


# ============================================================ 4.8 reactivation
class RuleIn(BaseModel):
    name: Text = Field(min_length=1, max_length=200)
    enabled: bool = True
    every_days: int = Field(default=90, ge=7, le=730)
    stage_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    tag_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    agent_id: uuid.UUID | None = None
    purpose: Literal["promo", "service", "reminder"] = "promo"
    reason: str = Field(default="", max_length=500)
    max_per_run: int = Field(default=200, ge=1, le=5000)


class RulePatch(BaseModel):
    name: Text | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    every_days: int | None = Field(default=None, ge=7, le=730)
    stage_ids: list[uuid.UUID] | None = Field(default=None, max_length=20)
    tag_ids: list[uuid.UUID] | None = Field(default=None, max_length=20)
    agent_id: uuid.UUID | None = None
    purpose: Literal["promo", "service", "reminder"] | None = None
    reason: str | None = Field(default=None, max_length=500)
    max_per_run: int | None = Field(default=None, ge=1, le=5000)


def _rule_out(db, r: ReactivationRule) -> dict:
    camp = db.get(Campaign, r.campaign_id) if r.campaign_id else None
    return {
        "id": str(r.id),
        "name": r.name,
        "enabled": r.enabled,
        "every_days": r.every_days,
        "stage_ids": r.stage_ids or [],
        "tag_ids": r.tag_ids or [],
        "agent_id": str(r.agent_id) if r.agent_id else None,
        "purpose": r.purpose,
        "reason": r.reason,
        "max_per_run": r.max_per_run,
        "campaign_id": str(r.campaign_id) if r.campaign_id else None,
        "campaign_status": camp.status if camp else None,
        "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
        "last_stats": r.last_stats or {},
        "eligible_now": len(reactivation.candidates(db, r, clock.now())),
    }


def _check_rule_refs(ctx: TenantContext, data: dict) -> dict:
    for f, model in (("stage_ids", PipelineStage), ("tag_ids", Tag)):
        if data.get(f) is not None:
            for x in data[f]:
                if ctx.db.get(model, x) is None:
                    raise _422("invalid_reference")
            data[f] = [str(x) for x in data[f]]
    if data.get("agent_id") is not None and ctx.db.get(Agent, data["agent_id"]) is None:
        raise _422("invalid_reference")
    return data


@router.get("/reactivation")
def list_rules(ctx: TenantContext = CanView) -> list[dict]:
    rows = ctx.db.execute(select(ReactivationRule).order_by(ReactivationRule.created_at)).scalars().all()
    return [_rule_out(ctx.db, r) for r in rows]


@router.post("/reactivation", status_code=201)
def create_rule(body: RuleIn, ctx: TenantContext = CanAdmin) -> dict:
    data = _check_rule_refs(ctx, body.model_dump())
    r = ReactivationRule(**data)
    ctx.db.add(r)
    ctx.db.flush()
    audit(ctx.db, ctx, "reactivation.created", "reactivation_rule", r.id)
    ctx.db.commit()
    return _rule_out(ctx.db, r)


def _get_rule(ctx: TenantContext, rule_id: uuid.UUID) -> ReactivationRule:
    r = ctx.db.get(ReactivationRule, rule_id)
    if r is None:
        raise _404()
    return r


@router.patch("/reactivation/{rule_id}")
def patch_rule(rule_id: uuid.UUID, body: RulePatch, ctx: TenantContext = CanAdmin) -> dict:
    r = _get_rule(ctx, rule_id)
    data = _check_rule_refs(ctx, body.model_dump(exclude_unset=True))
    for k, v in data.items():
        if v is not None or k == "agent_id":
            setattr(r, k, v)
    ctx.db.commit()
    return _rule_out(ctx.db, r)


@router.delete("/reactivation/{rule_id}", status_code=204)
def delete_rule(rule_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    ctx.db.delete(_get_rule(ctx, rule_id))
    ctx.db.commit()
    return Response(status_code=204)


@router.post("/reactivation/{rule_id}/run")
def run_rule(rule_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> dict:
    r = _get_rule(ctx, rule_id)
    stats = reactivation.run_rule(ctx.db, r, clock.now(), force=True)
    audit(ctx.db, ctx, "reactivation.run", "reactivation_rule", r.id, **stats)
    ctx.db.commit()
    return {"stats": stats, "rule": _rule_out(ctx.db, r)}


# ============================================================ 6.5 research
def _research_out(r: ContactResearch | None) -> dict:
    if r is None:
        return {"status": "none"}
    return {
        "status": r.status,
        "summary": r.summary,
        "hooks": r.hooks or [],
        "data": r.data or {},
        "sources": r.sources or [],
        "skip_reason": r.skip_reason,
        "error": r.error,
        "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None,
        "expires_at": r.expires_at.isoformat() if r.expires_at else None,
    }


@router.get("/research/contacts/{contact_id}")
def get_research(contact_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    if ctx.db.get(Contact, contact_id) is None:
        raise _404()
    r = ctx.db.execute(
        select(ContactResearch).where(ContactResearch.contact_id == contact_id)
    ).scalar_one_or_none()
    return _research_out(r)


@router.post("/research/contacts/{contact_id}")
def run_research(contact_id: uuid.UUID, ctx: TenantContext = CanEdit) -> dict:
    contact = ctx.db.get(Contact, contact_id)
    if contact is None:
        raise _404()
    s = get_smart(ctx.db)
    row = research.research_contact(ctx.db, _org(ctx), s, contact, clock.now())
    audit(ctx.db, ctx, "research.run", "contact", contact.id, status=row.status)
    ctx.db.commit()
    return _research_out(row)


@router.delete("/research/contacts/{contact_id}", status_code=204)
def forget_research(contact_id: uuid.UUID, ctx: TenantContext = CanEdit):
    r = ctx.db.execute(
        select(ContactResearch).where(ContactResearch.contact_id == contact_id)
    ).scalar_one_or_none()
    if r is not None:
        r.expires_at = clock.now() - timedelta(seconds=1)
        research.purge_expired(ctx.db, clock.now())
        audit(ctx.db, ctx, "research.forgotten", "contact", contact_id)
    ctx.db.commit()
    return Response(status_code=204)


# ============================================================ 10.1 sparring
class SparIn(BaseModel):
    mode: Literal["auto", "human"] = "human"
    agent_id: uuid.UUID | None = None
    persona: str = Field(default="busy_manager", max_length=64)
    language: Literal["ar", "en"] = "ar"


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.get("/sparring/personas")
def spar_personas(lang: Literal["ar", "en"] = "ar", ctx: TenantContext = CanView) -> list[dict]:
    return sparring.personas(lang)


@router.get("/sparring")
def list_sparring(ctx: TenantContext = CanView) -> list[dict]:
    rows = ctx.db.execute(
        select(SparringSession).order_by(SparringSession.created_at.desc()).limit(50)
    ).scalars()
    return [sparring.to_json(s) for s in rows]


def _get_spar(ctx: TenantContext, sid: uuid.UUID) -> SparringSession:
    s = ctx.db.get(SparringSession, sid)
    if s is None:
        raise _404()
    return s


@router.post("/sparring", status_code=201)
def start_sparring(body: SparIn, ctx: TenantContext = CanEdit) -> dict:
    db = ctx.db
    if body.persona not in sparring.PERSONAS:
        raise _422("unknown_persona")
    agent = db.get(Agent, body.agent_id) if body.agent_id else None
    if body.agent_id and agent is None:
        raise _422("invalid_reference")
    if body.mode == "auto" and agent is None:
        raise _422("agent_required")
    s = sparring.new_session(
        db, mode=body.mode, persona_key=body.persona, language=body.language, agent=agent, user_id=ctx.user.id
    )
    if body.mode == "auto":
        sparring.run_auto(db, _org(ctx), agent, s)
    else:
        sparring.human_start(db, s)
    db.commit()
    return sparring.to_json(s)


@router.get("/sparring/{session_id}")
def get_sparring(session_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    return sparring.to_json(_get_spar(ctx, session_id))


@router.post("/sparring/{session_id}/say")
def sparring_say(session_id: uuid.UUID, body: SayIn, ctx: TenantContext = CanEdit) -> dict:
    s = _get_spar(ctx, session_id)
    if s.mode != "human" or s.status != "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "session_closed")
    if len(s.transcript or []) >= 40:
        raise HTTPException(status.HTTP_409_CONFLICT, "too_long")
    try:
        c = sparring.human_say(ctx.db, s, body.text)
    except Exception as exc:  # noqa: BLE001
        ctx.db.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no_ai_provider") from exc
    ctx.db.commit()
    return {**sparring.to_json(s), "customer_ended": c["end"]}


@router.post("/sparring/{session_id}/finish")
def sparring_finish(session_id: uuid.UUID, ctx: TenantContext = CanEdit) -> dict:
    s = _get_spar(ctx, session_id)
    if s.status != "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "session_closed")
    if not any(t.get("role") == "agent" for t in s.transcript or []):
        raise _422("nothing_to_score")
    try:
        sparring.judge(ctx.db, s)
    except Exception as exc:  # noqa: BLE001
        ctx.db.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no_ai_provider") from exc
    ctx.db.commit()
    return sparring.to_json(s)


@router.delete("/sparring/{session_id}", status_code=204)
def delete_sparring(session_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    ctx.db.delete(_get_spar(ctx, session_id))
    ctx.db.commit()
    return Response(status_code=204)


# ============================================================ 10.2 coaching
class CoachIn(BaseModel):
    agent_id: uuid.UUID | None = None


class AcceptIn(BaseModel):
    agent_id: uuid.UUID


@router.get("/coaching")
def list_coaching(ctx: TenantContext = CanView) -> list[dict]:
    rows = ctx.db.execute(
        select(CoachingReport).order_by(CoachingReport.created_at.desc()).limit(20)
    ).scalars()
    return [coaching.to_json(r) for r in rows]


@router.post("/coaching", status_code=201)
def make_coaching(body: CoachIn, ctx: TenantContext = CanAdmin) -> dict:
    if body.agent_id and ctx.db.get(Agent, body.agent_id) is None:
        raise _422("invalid_reference")
    r = coaching.build(ctx.db, _org(ctx), clock.now(), agent_id=body.agent_id, source="user")
    ctx.db.commit()
    return coaching.to_json(r)


def _get_report(ctx: TenantContext, rid: uuid.UUID) -> CoachingReport:
    r = ctx.db.get(CoachingReport, rid)
    if r is None:
        raise _404()
    return r


@router.get("/coaching/{report_id}")
def get_coaching(report_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    return coaching.to_json(_get_report(ctx, report_id))


@router.post("/coaching/{report_id}/suggestions/{sid}/accept")
def accept_suggestion(report_id: uuid.UUID, sid: str, body: AcceptIn, ctx: TenantContext = CanAdmin) -> dict:
    r = _get_report(ctx, report_id)
    agent = ctx.db.get(Agent, body.agent_id)
    if agent is None:
        raise _422("invalid_reference")
    try:
        item = coaching.accept(ctx.db, r, sid, agent, ctx.user.id)
    except coaching.SuggestionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    audit(ctx.db, ctx, "coaching.accepted", "agent", agent.id, version=agent.version, report=str(r.id))
    ctx.db.commit()
    return {"suggestion": item, "agent_version": agent.version, "report": coaching.to_json(r)}


@router.post("/coaching/{report_id}/suggestions/{sid}/dismiss")
def dismiss_suggestion(report_id: uuid.UUID, sid: str, ctx: TenantContext = CanAdmin) -> dict:
    r = _get_report(ctx, report_id)
    try:
        coaching.dismiss(r, sid)
    except coaching.SuggestionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    ctx.db.commit()
    return coaching.to_json(r)


# ============================================================ 10.3 shadow
@router.get("/shadow/calls/{call_id}")
def shadow_for_call(call_id: uuid.UUID, ctx: TenantContext = CanView) -> list[dict]:
    if ctx.db.get(Call, call_id) is None:
        raise _404()
    rows = ctx.db.execute(
        select(ShadowSuggestion)
        .where(ShadowSuggestion.call_id == call_id)
        .order_by(ShadowSuggestion.source, ShadowSuggestion.turn_index)
    ).scalars()
    return [shadow.to_json(r) for r in rows]


@router.get("/shadow")
def shadow_recent(ctx: TenantContext = CanView) -> list[dict]:
    rows = ctx.db.execute(
        select(ShadowSuggestion.call_id, func.count(), func.max(ShadowSuggestion.created_at))
        .group_by(ShadowSuggestion.call_id)
        .order_by(func.max(ShadowSuggestion.created_at).desc())
        .limit(30)
    ).all()
    out = []
    for call_id, n, last in rows:
        call = ctx.db.get(Call, call_id)
        out.append(
            {
                "call_id": str(call_id),
                "suggestions": n,
                "last_at": last.isoformat(),
                "remote_number": call.remote_number if call else "",
                "direction": call.direction if call else "",
            }
        )
    return out


@router.post("/shadow/calls/{call_id}/review")
def shadow_review(call_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> list[dict]:
    call = ctx.db.get(Call, call_id)
    if call is None:
        raise _404()
    if not any(t.get("role") in ("customer", "user") for t in call.transcript or [] if isinstance(t, dict)):
        raise _422("no_transcript")
    try:
        rows = shadow.review(ctx.db, _org(ctx), call)
    except Exception as exc:  # noqa: BLE001
        ctx.db.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no_ai_provider") from exc
    ctx.db.commit()
    return [shadow.to_json(r) for r in rows]


# ============================================================ 9.5 cost + 1.15 latency
@router.get("/costs")
def costs(days: int = Query(default=30, ge=1, le=365), ctx: TenantContext = CanView) -> dict:
    now = clock.now()
    out = metrics.cost_summary(ctx.db, get_smart(ctx.db), now - timedelta(days=days), now)
    ctx.db.commit()
    return {**out, "days": days}


@router.get("/costs/calls/{call_id}")
def call_cost(call_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    call = ctx.db.get(Call, call_id)
    if call is None:
        raise _404()
    s = get_smart(ctx.db)
    m = ctx.db.execute(select(CallMetric).where(CallMetric.call_id == call.id)).scalar_one_or_none()
    out = {
        "cost": metrics.call_cost(ctx.db, call, s),
        "latency": {
            "p50_ms": m.p50_ms if m else None,
            "p95_ms": m.p95_ms if m else None,
            "first_greeting_ms": m.first_greeting_ms if m else None,
            "turns": len(m.latencies_ms or []) if m else 0,
            "mode": m.mode if m else "",
            "dialect": m.dialect if m else None,
            "target_ms": s.latency_target_ms,
        },
    }
    ctx.db.commit()
    return out


@router.get("/latency")
def latency(days: int = Query(default=7, ge=1, le=90), ctx: TenantContext = CanView) -> dict:
    out = metrics.latency_report(ctx.db, get_smart(ctx.db), days, clock.now())
    ctx.db.commit()
    return out


# ============================================================ 10.5 voice per lead (preview)
@router.get("/voices/contacts/{contact_id}")
def voice_for_contact(
    contact_id: uuid.UUID, agent_id: uuid.UUID | None = None, ctx: TenantContext = CanView
) -> dict:
    contact = ctx.db.get(Contact, contact_id)
    if contact is None:
        raise _404()
    agent = ctx.db.get(Agent, agent_id) if agent_id else None
    choice = voice_rules.choose(ctx.db, get_smart(ctx.db), contact, agent)
    ctx.db.commit()
    return {"choice": choice}


class LeadProfileIn(BaseModel):
    gender: Literal["male", "female", ""] | None = None
    dialect: Literal["najdi", "hijazi", "gulf", "egyptian", "levantine", ""] | None = None
    voice_id: uuid.UUID | None = None
    clear_voice: bool = False
    no_research: bool | None = None


@router.get("/contacts/{contact_id}/profile")
def lead_profile(contact_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    contact = ctx.db.get(Contact, contact_id)
    if contact is None:
        raise _404()
    c = contact.custom or {}
    return {k: c.get(k) for k in ("gender", "dialect", "voice_id", "no_research")}


@router.patch("/contacts/{contact_id}/profile")
def set_lead_profile(contact_id: uuid.UUID, body: LeadProfileIn, ctx: TenantContext = CanEdit) -> dict:
    """Voice per lead: gender, dialect, a fixed voice, and the research opt-out (stored in `custom`)."""
    contact = ctx.db.get(Contact, contact_id)
    if contact is None:
        raise _404()
    custom = dict(contact.custom or {})
    data = body.model_dump(exclude_unset=True)
    for k in ("gender", "dialect"):
        if k in data and data[k] is not None:
            if data[k]:
                custom[k] = data[k]
            else:
                custom.pop(k, None)
    if body.voice_id is not None:
        custom["voice_id"] = _check_voice(ctx, body.voice_id)
    if body.clear_voice:
        custom.pop("voice_id", None)
    if body.no_research is not None:
        custom["no_research"] = body.no_research
    contact.custom = custom
    ctx.db.commit()
    return {k: custom.get(k) for k in ("gender", "dialect", "voice_id", "no_research")}
