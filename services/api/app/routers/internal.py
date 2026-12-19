"""Internal endpoints for the voice worker (never exposed to browsers).

The worker has no database access. It asks the API for:
  * the compiled agent for a "Talk to it" ticket,
  * the next usable provider key (lease) and reports each call's outcome, so rotation,
    cooldowns, health lights and the usage meter all stay in one place: the key_manager,
  * knowledge search results for a caller's question.
Auth: a shared secret (`INTERNAL_API_TOKEN`) in the `X-Internal-Token` header. Empty = disabled.
"""

import hmac
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto import decrypt
from app.db import SessionLocal
from app.key_manager import CallResult, KeyManager, ProviderError
from app.models import Agent, ApiKey, Org
from app.routers.agents import read_ticket
from app.services import agent_prompt, embeddings
from app.tenancy import scope_session

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


def require_internal(x_internal_token: str = Header(default="")) -> None:
    expected = get_settings().internal_api_token
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "internal_api_disabled")
    if not hmac.compare_digest(x_internal_token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_internal_token")


Internal = Depends(require_internal)


@contextmanager
def org_session(org_id: uuid.UUID) -> Iterator[tuple[Session, Org]]:
    db = SessionLocal()
    try:
        org = db.get(Org, org_id)
        if org is None or not org.is_active:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        scope_session(db, org.id)  # same automatic tenant isolation as user requests
        yield db, org
    finally:
        db.close()


class ResolveIn(BaseModel):
    ticket: str = Field(min_length=10, max_length=4000)


@router.post("/voice/resolve", dependencies=[Internal])
def resolve_ticket(body: ResolveIn) -> dict:
    claims = read_ticket(body.ticket)
    if not claims:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_ticket")
    with org_session(uuid.UUID(claims["org"])) as (db, org):
        agent = db.get(Agent, uuid.UUID(claims["agent"]))
        if agent is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        compiled = agent_prompt.compile_agent(db, org, agent, contact_name=claims.get("contact", ""))
        compiled["session_id"] = claims.get("jti", "")
        compiled["llm_order"] = KeyManager(db).provider_order("llm")
        compiled["tts_order"] = KeyManager(db).provider_order("tts")
        compiled["realtime_order"] = KeyManager(db).provider_order("realtime")
        return compiled


class LeaseIn(BaseModel):
    org_id: uuid.UUID
    capability: str = Field(pattern="^(realtime|llm|stt|tts|embedding)$")
    exclude: list[str] = Field(default_factory=list, max_length=100)
    providers: list[str] | None = Field(default=None, max_length=20)


@router.post("/keys/lease", dependencies=[Internal])
def lease_key(body: LeaseIn) -> dict:
    with org_session(body.org_id) as (db, _org):
        key = KeyManager(db).lease(body.capability, set(body.exclude), body.providers)
        if key is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no_key")
        return {
            "provider": key.provider,
            "key_id": str(key.id),
            "api_key": decrypt(key.encrypted_key),
            "config": key.config or {},
        }


class ReportIn(BaseModel):
    org_id: uuid.UUID
    key_id: uuid.UUID
    capability: str = Field(max_length=16)
    operation: str = Field(default="", max_length=64)
    ok: bool
    error_kind: str = Field(default="", max_length=32)
    message: str = Field(default="", max_length=300)
    retry_after: float | None = None
    units: float = 0
    unit_type: str = Field(default="requests", max_length=16)
    cost_usd: float = 0
    latency_ms: int = 0
    call_id: uuid.UUID | None = None  # Phase 4 cost meter: which phone call this spend belongs to


@router.post("/keys/report", dependencies=[Internal])
def report_key(body: ReportIn) -> dict:
    with org_session(body.org_id) as (db, _org):
        key = db.get(ApiKey, body.key_id)
        if key is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        km = KeyManager(db)
        if body.ok:
            result = CallResult(units=body.units, unit_type=body.unit_type, cost_usd=body.cost_usd)
            km.report_success(key, body.capability, body.operation, result, body.latency_ms)
            if body.call_id and body.cost_usd:
                from app.smart.metrics import add_cost

                add_cost(db, body.call_id, body.capability, body.cost_usd)
                db.commit()
        else:
            err = ProviderError(body.error_kind or "server", body.message, retry_after=body.retry_after)
            km.report_failure(key, body.capability, body.operation, err, body.latency_ms)
        return {"ok": True}


class SearchIn(BaseModel):
    org_id: uuid.UUID
    agent_id: uuid.UUID | None = None
    query: str = Field(max_length=2000)
    k: int = Field(default=4, ge=1, le=10)


@router.post("/knowledge/search", dependencies=[Internal])
def search_knowledge(body: SearchIn) -> dict:
    with org_session(body.org_id) as (db, _org):
        scope = None
        if body.agent_id:
            agent = db.get(Agent, body.agent_id)
            if agent is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
            scope = agent_prompt.knowledge_scope(agent)
        found = embeddings.search(db, body.query, k=body.k, doc_ids=scope)
        return {
            "mode": found["mode"],
            "results": found["results"],
            "block": agent_prompt.knowledge_block(found["results"]),
        }
