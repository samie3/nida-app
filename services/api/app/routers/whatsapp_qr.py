"""WhatsApp linked by QR (like WhatsApp Web), through the `services/wa-bridge` sidecar.

* `GET    /messaging/whatsapp-qr`        state + QR while linking (the web modal polls it)
* `POST   /messaging/whatsapp-qr/start`  start linking: the bridge answers with a QR to scan
* `DELETE /messaging/whatsapp-qr`        unlink the phone
* `POST   /internal/wa-bridge/inbound`   the bridge: a message arrived on the linked phone
* `POST   /internal/wa-bridge/status`    the bridge: the phone was linked / logged out
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app import clock
from app.audit import audit
from app.deps import CanAdmin, CanView, TenantContext
from app.key_manager.errors import ProviderError
from app.messaging import wa_bridge
from app.messaging.service import get_channel_settings, receive
from app.routers.internal import org_session, require_internal

router = APIRouter(tags=["whatsapp-qr"])
internal = APIRouter(
    prefix="/internal/wa-bridge",
    tags=["internal"],
    include_in_schema=False,
    dependencies=[Depends(require_internal)],
)


def _remember(ctx_db, state: dict) -> None:
    s = get_channel_settings(ctx_db)
    linked = state["status"] == "connected"
    s.whatsapp_qr_status = "connected" if linked else ("disconnected" if s.whatsapp_qr_status else "")
    if linked and state.get("phone"):
        s.whatsapp_qr_phone = ("+" + state["phone"].lstrip("+"))[:32]


def _bridge_error(exc: ProviderError) -> HTTPException:
    code = str(exc) if str(exc).startswith("wa_") else "wa_bridge_unreachable"
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, code)


def _out(ctx: TenantContext, state: dict | None) -> dict:
    s = get_channel_settings(ctx.db)
    if state is None:
        return {"available": False, "status": "unavailable", "qr": None, "phone": "", "name": ""}
    return {
        "available": True,
        **state,
        "phone": s.whatsapp_qr_phone if state["status"] == "connected" else "",
    }


@router.get("/messaging/whatsapp-qr")
def qr_state(ctx: TenantContext = CanView) -> dict:
    if not wa_bridge.available():
        return _out(ctx, None)
    try:
        state = wa_bridge.status(ctx.org_id)
    except ProviderError:
        # Bridge down: say so, keep the last known link (sending falls back to the Cloud API).
        s = get_channel_settings(ctx.db)
        return {
            "available": True,
            "status": "unreachable",
            "qr": None,
            "phone": s.whatsapp_qr_phone,
            "name": "",
        }
    _remember(ctx.db, state)
    ctx.db.commit()
    return _out(ctx, state)


@router.post("/messaging/whatsapp-qr/start")
def qr_start(ctx: TenantContext = CanAdmin) -> dict:
    if not wa_bridge.available():
        raise HTTPException(status.HTTP_409_CONFLICT, "wa_bridge_off")
    try:
        state = wa_bridge.start(ctx.org_id)
    except ProviderError as exc:
        raise _bridge_error(exc) from exc
    _remember(ctx.db, state)
    audit(ctx.db, ctx, "whatsapp_qr.start", "channel_settings")
    ctx.db.commit()
    return _out(ctx, state)


@router.delete("/messaging/whatsapp-qr")
def qr_logout(ctx: TenantContext = CanAdmin) -> dict:
    if wa_bridge.available():
        try:
            wa_bridge.logout(ctx.org_id)
        except ProviderError as exc:
            raise _bridge_error(exc) from exc
    s = get_channel_settings(ctx.db)
    s.whatsapp_qr_status, s.whatsapp_qr_phone = "", ""
    audit(ctx.db, ctx, "whatsapp_qr.unlinked", "channel_settings", s.id)
    ctx.db.commit()
    return _out(
        ctx,
        {"status": "disconnected", "qr": None, "phone": "", "name": ""} if wa_bridge.available() else None,
    )


# --------------------------------------------------------------------------- bridge -> API
class InboundIn(BaseModel):
    company: uuid.UUID
    id: str = Field(default="", max_length=200)
    from_: str = Field(alias="from", min_length=5, max_length=40)
    name: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=20000)
    media: str | None = Field(default=None, max_length=16)  # audio | image | video | document | sticker
    timestamp: int | None = None


@internal.post("/inbound")
def bridge_inbound(body: InboundIn) -> dict:
    with org_session(body.company) as (db, org):
        s = get_channel_settings(db)
        now = clock.now()
        when = datetime.fromtimestamp(body.timestamp, UTC) if body.timestamp else now
        digits = "".join(ch for ch in body.from_ if ch.isdigit())
        msg = receive(
            db,
            org,
            channel="whatsapp",
            from_addr="+" + digits,
            body=body.text,
            external_id=body.id or None,
            name=body.name,
            to_addr=s.whatsapp_qr_phone,
            provider="whatsapp_qr",
            media_type=body.media,
            now=min(when, now),
        )
        db.commit()
        return {"ok": True, "received": bool(msg)}


class StatusIn(BaseModel):
    company: uuid.UUID
    status: str = Field(pattern="^(qr|connecting|connected|disconnected|logged_out)$")
    phone: str = Field(default="", max_length=32)


@internal.post("/status")
def bridge_status(body: StatusIn) -> dict:
    with org_session(body.company) as (db, _org):
        s = get_channel_settings(db)
        if body.status == "connected":
            s.whatsapp_qr_status = "connected"
            if body.phone:
                s.whatsapp_qr_phone = ("+" + body.phone.lstrip("+"))[:32]
        elif body.status == "logged_out":  # unlinked from the phone: forget it
            s.whatsapp_qr_status, s.whatsapp_qr_phone = "", ""
        elif s.whatsapp_qr_status == "connected" and body.status == "disconnected":
            s.whatsapp_qr_status = "disconnected"
        db.commit()
        return {"ok": True}
