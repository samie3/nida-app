"""Public endpoints for providers and customers (no login):

* WhatsApp Cloud API webhook: `GET /webhooks/whatsapp/{org_id}` (verification handshake with the
  org's verify token) and `POST` (messages + delivery statuses, `X-Hub-Signature-256` checked with the
  org's app secret on the raw body; unsigned or badly signed requests are refused).
* Email one-click unsubscribe (RFC 8058): `POST /public/unsubscribe/{token}`; `GET` tells the
  unsubscribe page who the sender is.
"""

import hashlib
import hmac
import json
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse

from app import clock
from app.db import SessionLocal
from app.messaging.optout import opt_out_contact
from app.messaging.service import (
    decrypt_secret,
    get_channel_settings,
    read_unsubscribe_token,
    receive,
    update_status,
)
from app.models import Contact, Org
from app.tenancy import scope_session

log = logging.getLogger("nida.webhooks")
router = APIRouter(tags=["webhooks"], include_in_schema=False)


def _org_db(org_id: uuid.UUID):
    db = SessionLocal()
    org = db.get(Org, org_id)
    if org is None or not org.is_active:
        db.close()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    scope_session(db, org.id)
    return db, org


@router.get("/webhooks/whatsapp/{org_id}", response_class=PlainTextResponse)
def whatsapp_verify(
    org_id: uuid.UUID,
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge", max_length=200),
):
    db, _org = _org_db(org_id)
    try:
        expected = get_channel_settings(db).whatsapp_verify_token
        db.commit()
    finally:
        db.close()
    if mode != "subscribe" or not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "verification_failed")
    return PlainTextResponse(challenge)


def valid_signature(raw: bytes, header: str, secret: str) -> bool:
    if not secret or not header.startswith("sha256="):
        return False
    want = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header[7:])


STATUS_MAP = {"sent": "sent", "delivered": "delivered", "read": "read", "failed": "failed"}


@router.post("/webhooks/whatsapp/{org_id}")
async def whatsapp_events(org_id: uuid.UUID, request: Request) -> dict:
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "too_large")
    db, org = _org_db(org_id)
    try:
        s = get_channel_settings(db)
        if not valid_signature(
            raw, request.headers.get("x-hub-signature-256", ""), decrypt_secret(s.whatsapp_app_secret_enc)
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_signature")
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "bad_json") from exc
        handled = handle_whatsapp_payload(db, org, payload, s.whatsapp_phone_number_id)
        db.commit()
        return {"ok": True, **handled}
    finally:
        db.close()


def _text_of(m: dict) -> tuple[str, str | None]:
    kind = m.get("type")
    if kind == "text":
        return (m.get("text") or {}).get("body", ""), None
    if kind == "button":
        return (m.get("button") or {}).get("text", ""), None
    if kind == "interactive":
        inter = m.get("interactive") or {}
        rep = inter.get("button_reply") or inter.get("list_reply") or {}
        return rep.get("title", ""), None
    if kind in ("audio", "image", "video", "document", "sticker"):
        caption = (m.get(kind) or {}).get("caption", "")
        return caption, kind
    return "", kind


def handle_whatsapp_payload(db, org: Org, payload: dict, phone_number_id: str) -> dict:
    received = statuses = 0
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            meta_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            if phone_number_id and meta_id and meta_id != phone_number_id:
                continue  # another number on the same Meta app
            names = {
                c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts") or []
            }
            for m in value.get("messages") or []:
                text, media = _text_of(m)
                ts = m.get("timestamp")
                when = datetime.fromtimestamp(int(ts), UTC) if str(ts or "").isdigit() else clock.now()
                frm = str(m.get("from") or "")
                if receive(
                    db,
                    org,
                    channel="whatsapp",
                    from_addr="+" + frm.lstrip("+"),
                    body=text,
                    external_id=m.get("id"),
                    name=names.get(frm, ""),
                    to_addr=meta_id,
                    provider="whatsapp_cloud",
                    media_type=media,
                    now=min(when, clock.now()),
                ):
                    received += 1
            for st in value.get("statuses") or []:
                errs = st.get("errors") or [{}]
                if update_status(
                    db, str(st.get("id") or ""), STATUS_MAP.get(st.get("status"), ""), errs[0].get("title")
                ):
                    statuses += 1
    return {"received": received, "statuses": statuses}


# ---------------------------------------------------------------- email unsubscribe
@router.get("/public/unsubscribe/{token}")
def unsubscribe_info(token: str) -> dict:
    ids = read_unsubscribe_token(token)
    if ids is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid_link")
    db, org = _org_db(ids[0])
    try:
        contact = db.get(Contact, ids[1])
        if contact is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid_link")
        return {"company": org.name, "unsubscribed": contact.opted_out_at is not None}
    finally:
        db.close()


@router.post("/public/unsubscribe/{token}")
def unsubscribe(token: str) -> dict:
    """One click = opted out of every channel (email, SMS, WhatsApp and calls)."""
    ids = read_unsubscribe_token(token)
    if ids is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid_link")
    db, org = _org_db(ids[0])
    try:
        contact = db.get(Contact, ids[1])
        if contact is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "invalid_link")
        opt_out_contact(
            db,
            contact,
            source="email_unsubscribe",
            reason="one-click unsubscribe",
            now=clock.now(),
            by="customer",
        )
        db.commit()
        return {"company": org.name, "unsubscribed": True}
    finally:
        db.close()
