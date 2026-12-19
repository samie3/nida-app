"""Live call supervision: a team member listens to a live AI call, whispers to the AI, or takes over.

The browser gets a short single-use ticket here and opens the voice-worker WebSocket
`/ws/supervise?ticket=...` (the voice-worker carries the call's audio, see
voice_worker/telephony/supervise.py).
"""

import uuid

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.audit import audit
from app.config import get_settings
from app.deps import CanEdit, TenantContext
from app.models import Call
from app.routers.internal_phase3 import sign_supervise_ticket

router = APIRouter(tags=["calls"])
LIVE = ("dialing", "ringing", "in_progress")


class SuperviseIn(BaseModel):
    mode: str = Field("listen", pattern="^(listen|whisper|takeover)$")


@router.post("/calls/{call_id}/supervise")
def supervise(call_id: uuid.UUID, body: SuperviseIn, ctx: TenantContext = CanEdit) -> dict:
    s = get_settings()
    if not s.internal_api_token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "voice_not_configured")
    call = ctx.db.get(Call, call_id)
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if call.status not in LIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "call_not_live")
    ticket = sign_supervise_ticket(ctx.org_id, call.id, ctx.user.id, body.mode, ctx.user.email)
    audit(ctx.db, ctx, f"call.supervise.{body.mode}", "call", call.id)
    ctx.db.commit()
    return {
        "ticket": ticket,
        "ws_url": s.voice_worker_public_url.rstrip("/") + "/ws/supervise",
        "mode": body.mode,
        "expires_in": s.supervise_ticket_seconds,
    }
