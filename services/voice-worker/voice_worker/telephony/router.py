"""/telephony/* endpoints. Called by the API (dialer, hang up, Stop All) and by Asterisk (inbound).

All need the shared internal token: header X-Internal-Token, or `token=` in the query string for
the Asterisk dialplan (its CURL() function cannot easily set headers). Never exposed publicly.
"""

import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from voice_worker.telephony.api_client import NidaApi
from voice_worker.telephony.config import get_settings
from voice_worker.telephony.manager import CallManager
from voice_worker.telephony.transport import make_transport

log = logging.getLogger("nida.telephony")
_manager: CallManager | None = None


def set_manager(m: CallManager | None) -> None:
    global _manager
    _manager = m


def manager() -> CallManager:
    if _manager is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "telephony_not_started")
    return _manager


def require_token(
    x_internal_token: str = Header(default=""), token: str = Query(default="", max_length=200)
) -> None:
    expected = get_settings().internal_api_token
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "internal_api_disabled")
    given = x_internal_token or token
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_internal_token")


router = APIRouter(prefix="/telephony", tags=["telephony"], dependencies=[Depends(require_token)])


class LineRef(BaseModel):
    id: str | None = None
    box: str = "main"
    device: str = Field(max_length=64)


class OutboundIn(BaseModel):
    call_id: str = Field(max_length=64)
    org_id: str = Field(default="", max_length=64)
    to: str = Field(max_length=40)
    line: LineRef
    agent_id: str | None = None


class HangupIn(BaseModel):
    call_id: str = Field(max_length=64)
    reason: str = Field(default="manual", max_length=32)


class StopAllIn(BaseModel):
    org_id: str = Field(max_length=64)


@router.post("/outbound", status_code=202)
async def outbound(body: OutboundIn) -> dict:
    return await manager().outbound(body.model_dump())


@router.post("/hangup")
async def hangup(body: HangupIn) -> dict:
    return {"ok": await manager().hangup(body.call_id, body.reason)}


@router.post("/stop-all")
async def stop_all(body: StopAllIn) -> dict:
    return {"ok": True, "ended": await manager().stop_all(body.org_id)}


@router.get("/status")
async def telephony_status() -> dict:
    m = manager()
    return {**m.status(), "health": await m.transport.health()}


@router.get("/asterisk/inbound", response_class=PlainTextResponse)
async def asterisk_inbound(
    device: str = Query(max_length=64),
    from_number: str = Query(default="", alias="from", max_length=40),
    box: str = Query(default="", max_length=64),
) -> str:
    """For the dialplan: returns `answer <call_id>` or `reject <reason>` as plain text."""
    m = manager()
    res = await m.inbound(box or m.s.box, device, from_number)
    if res["action"] == "answer":
        return f"answer {res['call_id']}"
    return f"reject {res.get('reason', 'rejected')}"


@router.get("/asterisk/hangup", response_class=PlainTextResponse)
async def asterisk_hangup(
    call_id: str = Query(max_length=64), cause: int = Query(default=0, ge=0, le=255)
) -> str:
    """For the dialplan's hangup handler: why an outbound channel ended (Q.850 cause, 17 = busy)."""
    manager().transport.note_cause(call_id, cause)
    return "ok"


class SimulateIn(BaseModel):
    call_id: str = Field(max_length=64)
    outcome: str = Field(default="answer", pattern="^(answer|no_answer|busy)$")


@router.post("/fake/simulate")
async def fake_simulate(body: SimulateIn) -> dict:
    """Development only (CALL_TRANSPORT=fake): pretend the customer answered or ignored a call."""
    m = manager()
    if m.transport.name != "fake":
        raise HTTPException(status.HTTP_409_CONFLICT, "not_fake_transport")
    if body.outcome in ("no_answer", "busy"):
        m.transport.reject(body.call_id, 17 if body.outcome == "busy" else 19)
        return {"ok": True}
    session, _ = await m.transport.answer(body.call_id)
    return {"ok": session is not None}


async def startup() -> None:
    s = get_settings()
    if _manager is not None:
        return
    if not s.internal_api_token:
        log.warning("INTERNAL_API_TOKEN is empty: phone calls are switched off")
        return
    transport = make_transport(s)
    m = CallManager(s, transport, NidaApi(s.api_internal_url, s.internal_api_token))
    await transport.start(m.attach)
    set_manager(m)
    log.info("telephony ready: transport=%s handler=%s", transport.name, s.handler)


async def shutdown() -> None:
    if _manager is not None:
        await _manager.close()
        set_manager(None)
