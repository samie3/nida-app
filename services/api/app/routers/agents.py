"""Agent Studio: AI agents, prompt versions (history + restore), text "Talk to it", voice test tickets."""

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app.audit import audit
from app.config import get_settings
from app.defaults import DEFAULT_AGENT_TEXT
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.key_manager import PROVIDERS, AllProvidersFailed, CallResult, KeyManager, ProviderError
from app.key_manager import calls as provider_calls
from app.models import Agent, AgentVersion, ApiKey, KnowledgeDoc, SoundAsset, User
from app.schemas import ORM, clean
from app.services import agent_prompt, embeddings
from app.text import Text as Trimmed

router = APIRouter(prefix="/agents", tags=["agents"])

ROLES = ("sdr", "bdr", "am", "receptionist", "support", "custom")
LANGS = ("ar", "en")
VOICE_MODES = ("auto", "realtime", "pipeline")
SOUND_SLOTS = ("hold", "thinking", "ambience", "greeting", "closing")
TICKET_AUDIENCE = "voice-session"

# provider -> fn(provider, api_key, config, messages) -> (text, tokens). Tests replace entries.
LLM_CALLS: dict[str, Callable] = {
    p: provider_calls.llm_complete for p in ("gemini", "openai", "groq", "openrouter")
}

Text = Field(default=None, max_length=8000)


class Objection(BaseModel):
    objection: str = Field(min_length=1, max_length=1000)
    answer: str = Field(default="", max_length=2000)


class VoiceConfig(BaseModel):
    mode: str = "auto"
    realtime_provider: str = ""
    realtime_voice: str = Field(default="", max_length=200)
    llm_provider: str = ""
    llm_model: str = Field(default="", max_length=120)
    stt_provider: str = ""
    tts_provider: str = ""
    tts_voice: str = Field(default="", max_length=200)
    tts_voice_name: str = Field(default="", max_length=120)
    fallback_voices: dict[str, str] = Field(default_factory=dict)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)

    @field_validator("mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in VOICE_MODES:
            raise ValueError("invalid_voice_mode")
        return v

    def check(self) -> None:
        for cap, provider in (
            ("realtime", self.realtime_provider),
            ("llm", self.llm_provider),
            ("stt", self.stt_provider),
            ("tts", self.tts_provider),
        ):
            if provider and (provider not in PROVIDERS or cap not in PROVIDERS[provider].capabilities):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_provider")
        for provider, vid in self.fallback_voices.items():
            if provider not in PROVIDERS or "tts" not in PROVIDERS[provider].capabilities or len(vid) > 200:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_provider")


class AgentFields(BaseModel):
    name: Trimmed | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = None
    persona: str | None = Text
    greeting: str | None = Field(default=None, max_length=2000)
    goals: str | None = Text
    instructions: str | None = Text
    languages: list[str] | None = Field(default=None, min_length=1, max_length=2)
    objections: list[Objection] | None = Field(default=None, max_length=50)
    polite_close: str | None = Field(default=None, max_length=2000)
    disclosure_line: str | None = Field(default=None, max_length=1000)
    recording_line: str | None = Field(default=None, max_length=1000)
    knowledge_doc_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    ai_disclosure: bool | None = None
    recording_notice: bool | None = None
    dialect_mirror: bool | None = None
    wait_for_callee: bool | None = None
    barge_in: bool | None = None
    fillers: bool | None = None
    filler_phrases: list[str] | None = Field(default=None, max_length=20)
    silence_timeout_s: int | None = Field(default=None, ge=3, le=30)
    max_silence_prompts: int | None = Field(default=None, ge=0, le=5)
    voice: VoiceConfig | None = None
    sounds: dict[str, uuid.UUID | float | None] | None = None
    is_active: bool | None = None

    @field_validator("role")
    @classmethod
    def _role(cls, v: str | None) -> str | None:
        if v is not None and v not in ROLES:
            raise ValueError("invalid_role")
        return v

    @field_validator("languages")
    @classmethod
    def _langs(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and (any(x not in LANGS for x in v) or len(set(v)) != len(v)):
            raise ValueError("invalid_language")
        return v

    @field_validator("filler_phrases")
    @classmethod
    def _fillers(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else [x.strip()[:80] for x in v if x and x.strip()]


class AgentCreate(AgentFields):
    name: Trimmed = Field(min_length=1, max_length=120)


class AgentPatch(AgentFields):
    version_note: str = Field(default="", max_length=200)


class AgentOut(ORM):
    id: uuid.UUID
    name: str
    role: str
    persona: str
    greeting: str
    goals: str
    instructions: str
    languages: list
    objections: list
    polite_close: str
    disclosure_line: str
    recording_line: str
    knowledge_doc_ids: list
    ai_disclosure: bool
    recording_notice: bool
    dialect_mirror: bool
    wait_for_callee: bool
    barge_in: bool
    fillers: bool
    filler_phrases: list
    silence_timeout_s: int
    max_silence_prompts: int
    voice: dict
    sounds: dict
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime


class VersionOut(BaseModel):
    version: int
    note: str
    created_at: datetime
    created_by: str | None
    changes: list[str]
    current: bool


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    contact_name: str = Field(default="", max_length=120)


# ---------------------------------------------------------------- helpers
def _get(ctx: TenantContext, agent_id: uuid.UUID) -> Agent:
    agent = ctx.db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return agent


def _clean_data(ctx: TenantContext, body: AgentFields) -> dict:
    data = body.model_dump(exclude_unset=True, exclude={"version_note"})
    for key in ("name", "persona", "greeting", "goals", "instructions", "polite_close"):
        if key in data and data[key] is not None:
            data[key] = clean(data[key]) or ""
    for key in ("disclosure_line", "recording_line"):
        if key in data and data[key] is not None:
            data[key] = clean(data[key]) or ""
    if data.get("objections") is not None:
        data["objections"] = [
            {"objection": clean(o["objection"]), "answer": clean(o.get("answer", "")) or ""}
            for o in data["objections"]
        ]
    if data.get("knowledge_doc_ids") is not None:
        ids = list(dict.fromkeys(data["knowledge_doc_ids"]))
        if ids:
            found = set(ctx.db.execute(select(KnowledgeDoc.id).where(KnowledgeDoc.id.in_(ids))).scalars())
            if len(found) != len(ids):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
        data["knowledge_doc_ids"] = [str(x) for x in ids]
    if body.voice is not None:
        body.voice.check()
        data["voice"] = body.voice.model_dump()
    if data.get("sounds") is not None:
        sounds: dict = {}
        for slot, value in data["sounds"].items():
            if slot == "ambience_volume":
                if isinstance(value, int | float):
                    sounds[slot] = max(0.0, min(float(value), 1.0))
                continue
            if slot not in SOUND_SLOTS:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_sound_slot")
            if value is None:
                continue
            if not isinstance(value, uuid.UUID) or ctx.db.get(SoundAsset, value) is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
            sounds[slot] = str(value)
        data["sounds"] = sounds
    return data


def _record_version(ctx: TenantContext, agent: Agent, note: str) -> None:
    ctx.db.add(
        AgentVersion(
            agent_id=agent.id,
            version=agent.version,
            snapshot=agent_prompt.snapshot(agent),
            note=note[:200],
            created_by=ctx.user.id,
        )
    )


# ---------------------------------------------------------------- CRUD
@router.get("", response_model=list[AgentOut])
def list_agents(ctx: TenantContext = CanView):
    return ctx.db.execute(select(Agent).order_by(Agent.created_at)).scalars().all()


@router.post("", response_model=AgentOut, status_code=201)
def create_agent(body: AgentCreate, ctx: TenantContext = CanAdmin):
    lang = ctx.org.locale if ctx.org.locale in DEFAULT_AGENT_TEXT else "ar"
    starter = DEFAULT_AGENT_TEXT[lang]
    flags = agent_prompt.org_flags(ctx.db)
    agent = Agent(
        name=starter["name"],
        greeting=starter["greeting"],
        disclosure_line=starter["disclosure_line"],
        recording_line=starter["recording_line"],
        polite_close=starter["polite_close"],
        languages=["ar", "en"] if lang == "ar" else ["en", "ar"],
        ai_disclosure=flags.get("ai_disclosure", True),
        recording_notice=flags.get("recording_notice", True),
        dialect_mirror=flags.get("dialect_mirror", False),
        voice=VoiceConfig().model_dump(),
        sounds={},
        objections=[],
        knowledge_doc_ids=[],
        filler_phrases=[],
        version=1,
    )
    for key, value in _clean_data(ctx, body).items():
        if value is not None:
            setattr(agent, key, value)
    ctx.db.add(agent)
    ctx.db.flush()
    _record_version(ctx, agent, "created")
    audit(ctx.db, ctx, "agent.created", "agent", agent.id)
    ctx.db.commit()
    ctx.db.refresh(agent)
    return agent


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(agent_id: uuid.UUID, ctx: TenantContext = CanView):
    return _get(ctx, agent_id)


@router.patch("/{agent_id}", response_model=AgentOut)
def update_agent(agent_id: uuid.UUID, body: AgentPatch, ctx: TenantContext = CanAdmin):
    agent = _get(ctx, agent_id)
    before = agent_prompt.snapshot(agent)
    for key, value in _clean_data(ctx, body).items():
        if value is not None:
            setattr(agent, key, value)
    after = agent_prompt.snapshot(agent)
    changed = sorted(k for k in after if after[k] != before[k])
    if changed:  # every real change is a new, restorable version
        agent.version += 1
        _record_version(ctx, agent, clean(body.version_note) or "")
    audit(ctx.db, ctx, "agent.updated", "agent", agent.id, fields=changed or None)
    ctx.db.commit()
    ctx.db.refresh(agent)
    return agent


@router.delete("/{agent_id}", status_code=204)
def delete_agent(agent_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    agent = _get(ctx, agent_id)
    ctx.db.delete(agent)
    audit(ctx.db, ctx, "agent.deleted", "agent", agent_id)
    ctx.db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- versions
@router.get("/{agent_id}/versions", response_model=list[VersionOut])
def list_versions(agent_id: uuid.UUID, ctx: TenantContext = CanView):
    agent = _get(ctx, agent_id)
    rows = ctx.db.execute(
        select(AgentVersion, User.email)
        .outerjoin(User, User.id == AgentVersion.created_by)
        .where(AgentVersion.agent_id == agent.id)
        .order_by(AgentVersion.version)
    ).all()
    out: list[VersionOut] = []
    prev: dict | None = None
    for v, email in rows:
        changes = [] if prev is None else sorted(k for k in v.snapshot if v.snapshot.get(k) != prev.get(k))
        out.append(
            VersionOut(
                version=v.version,
                note=v.note,
                created_at=v.created_at,
                created_by=email,
                changes=changes,
                current=v.version == agent.version,
            )
        )
        prev = v.snapshot
    return list(reversed(out))


@router.get("/{agent_id}/versions/{version}")
def get_version(agent_id: uuid.UUID, version: int, ctx: TenantContext = CanView) -> dict:
    _get(ctx, agent_id)
    row = ctx.db.execute(
        select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == version)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return {"version": row.version, "note": row.note, "created_at": row.created_at, "snapshot": row.snapshot}


@router.post("/{agent_id}/versions/{version}/restore", response_model=AgentOut)
def restore_version(agent_id: uuid.UUID, version: int, ctx: TenantContext = CanAdmin):
    agent = _get(ctx, agent_id)
    row = ctx.db.execute(
        select(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.version == version)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    for key in agent_prompt.VERSIONED_FIELDS:
        if key in row.snapshot:
            setattr(agent, key, row.snapshot[key])
    agent.version += 1  # restoring never rewrites history: it is a new version
    _record_version(ctx, agent, f"restored:v{version}")
    audit(ctx.db, ctx, "agent.restored", "agent", agent.id, from_version=version)
    ctx.db.commit()
    ctx.db.refresh(agent)
    return agent


# ---------------------------------------------------------------- what the AI reads
@router.get("/{agent_id}/prompt")
def preview_prompt(agent_id: uuid.UUID, ctx: TenantContext = CanView) -> dict:
    agent = _get(ctx, agent_id)
    compiled = agent_prompt.compile_agent(ctx.db, ctx.org, agent)
    return {
        k: compiled[k] for k in ("greeting", "closing", "system_prompt", "behaviour", "languages", "version")
    }


def _llm_order(ctx: TenantContext, agent: Agent) -> tuple[list[str], str]:
    voice = agent.voice or {}
    preferred = voice.get("llm_provider") or ""
    order = KeyManager(ctx.db).provider_order("llm")
    if preferred and preferred in LLM_CALLS:
        order = [preferred] + [p for p in order if p != preferred]
    return order, preferred


@router.post("/{agent_id}/chat")
def chat(agent_id: uuid.UUID, body: ChatIn, ctx: TenantContext = CanEdit) -> dict:
    """Text "Talk to it": same prompt, knowledge and provider fallback as a real call."""
    agent = _get(ctx, agent_id)
    compiled = agent_prompt.compile_agent(ctx.db, ctx.org, agent, contact_name=clean(body.contact_name) or "")
    last_user = next((m.content for m in reversed(body.messages) if m.role == "user"), "")
    found = embeddings.search(ctx.db, last_user, k=4, doc_ids=agent_prompt.knowledge_scope(agent))
    system = compiled["system_prompt"]
    block = agent_prompt.knowledge_block(found["results"])
    if block:
        system += "\n\n" + block
    messages = [{"role": "system", "content": system}] + [m.model_dump() for m in body.messages]
    order, preferred = _llm_order(ctx, agent)
    model_override = (agent.voice or {}).get("llm_model") or ""

    def call(provider: str, key: str, config: dict) -> CallResult:
        fn = LLM_CALLS.get(provider)
        if fn is None:
            raise ProviderError("unsupported", f"{provider} has no LLM")
        if model_override and provider == preferred:
            config = {**config, "model": model_override}
        text, tokens = fn(provider, key, config, messages)
        if not text:
            raise ProviderError("server", "empty reply")
        return CallResult(value=text, units=tokens, unit_type="tokens")

    start = time.monotonic()
    try:
        result = KeyManager(ctx.db).run("llm", call, operation="agent_test_chat", providers=order)
    except AllProvidersFailed as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no_ai_provider") from exc
    except ProviderError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "provider_rejected") from exc
    reply, end = agent_prompt.split_end_token(str(result.value))
    return {
        "reply": reply,
        "end_call": end,
        "provider": result.provider,
        "fallback_used": bool(result.attempts),
        "latency_ms": int((time.monotonic() - start) * 1000),
        "knowledge_mode": found["mode"],
        "knowledge": [
            {"title": r["title"], "snippet": r["content"][:240], "score": r["score"]}
            for r in found["results"]
        ],
    }


# ---------------------------------------------------------------- voice test ticket
def make_ticket(org_id: uuid.UUID, agent_id: uuid.UUID, user_id: uuid.UUID, contact_name: str = "") -> str:
    s = get_settings()
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "aud": TICKET_AUDIENCE,
            "org": str(org_id),
            "agent": str(agent_id),
            "sub": str(user_id),
            "contact": contact_name[:120],
            "jti": uuid.uuid4().hex,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=s.voice_ticket_seconds)).timestamp()),
        },
        s.secret_key,
        algorithm="HS256",
    )


def read_ticket(ticket: str) -> dict | None:
    try:
        return jwt.decode(ticket, get_settings().secret_key, algorithms=["HS256"], audience=TICKET_AUDIENCE)
    except jwt.PyJWTError:
        return None


class TalkIn(BaseModel):
    contact_name: str = Field(default="", max_length=120)


@router.post("/{agent_id}/talk")
def start_voice_test(agent_id: uuid.UUID, body: TalkIn | None = None, ctx: TenantContext = CanEdit) -> dict:
    """A short-lived ticket the browser hands to the voice worker's WebSocket."""
    agent = _get(ctx, agent_id)
    s = get_settings()
    if not s.internal_api_token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "voice_worker_not_configured")
    usable = ctx.db.execute(
        select(func.count()).select_from(ApiKey).where(ApiKey.enabled.is_(True))
    ).scalar_one()
    ticket = make_ticket(ctx.org_id, agent.id, ctx.user.id, clean(body.contact_name) if body else "")
    audit(ctx.db, ctx, "agent.voice_test", "agent", agent.id)
    ctx.db.commit()
    return {
        "ws_url": s.voice_worker_public_url.rstrip("/") + "/ws/talk",
        "ticket": ticket,
        "expires_in": s.voice_ticket_seconds,
        "has_keys": usable > 0,
        "sample_rate_in": 16000,
        "sample_rate_out": 24000,
    }
