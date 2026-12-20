"""SIM Box pairing and live setup checklist ("Connect SIM Box" on the Phones screen).

Company side (signed in):
  POST   /simboxes/pair              -> a pairing code (30 min, once) + the one-line install commands
  GET    /simboxes                   -> every paired box with its live checklist
  POST   /simboxes/{id}/action       -> ask the box to fix itself (re-detect / re-run setup / restart modem)
  DELETE /simboxes/{id}              -> unpair (the box token stops working; lines stay)

Box side (the install script and the box's health reporter, header X-Box-Token):
  POST /simbox/pair    {code, hostname, os}  -> {box, token}   (no login; the code is the proof)
  POST /simbox/report  {devices, diagnostics} -> {action, unknown}
  GET  /simbox/status                         -> {box, checklist}   (the install script's final check)

A reported modem without a line in Nida gets one automatically (within the plan's line limit).
"""

import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.audit import audit
from app.billing import limits
from app.config import get_settings
from app.db import SessionLocal
from app.deps import CanAdmin, CanView, TenantContext, client_ip
from app.models import Call, Metric, SimBox, SimBoxPairing, SimLine
from app.ratelimit import RateLimiter
from app.routers.internal_calls import DeviceStatus, apply_device_status
from app.tenancy import scope_session

router = APIRouter(tags=["simbox"])
PAIR_MINUTES = 30
ONLINE = timedelta(minutes=2)
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: easy to read aloud and type
ACTIONS = ("reprobe", "reinit", "restart_modem")
MODEM_CHECKS = ("modem", "at", "sim", "network", "signal", "volte", "audio")
pair_limiter = RateLimiter(10, 3600, name="simbox_pair")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def install_commands(code: str, api_url: str) -> dict:
    pretty = f"{code[:4]}-{code[4:]}"
    return {
        "windows": f"scripts\\install-simbox.cmd {pretty} {api_url}",
        "linux": f"bash scripts/install-simbox.sh {pretty} {api_url}",
        "code": pretty,
    }


# ---------------------------------------------------------------------------- checklist
def _check(id_: str, state: str, detail: str = "", device: str = "") -> dict:
    """state: ok | fail | wait (not known yet) | todo (the owner's next step)."""
    return {"id": id_, "state": state, "detail": detail, "device": device}


def checklist(box: SimBox, now: datetime, lines: list[SimLine], answered: bool) -> list[dict]:
    items = []
    if box.last_report_at is None:
        items.append(_check("box", "wait", "never"))
    elif now - box.last_report_at > ONLINE:
        items.append(_check("box", "fail", "silent"))
    else:
        items.append(_check("box", "ok"))
    diag = box.diagnostics or {}
    modems = [m for m in diag.get("modems") or [] if isinstance(m, dict)]
    if box.last_report_at is not None and not modems:
        items.append(_check("modem", "fail", "not_on_usb" if not diag.get("usb_found") else "no_ports"))
    for m in modems:
        dev = str(m.get("device") or "")
        got = {c.get("id"): c for c in m.get("checks") or [] if isinstance(c, dict)}
        blocked = False
        for cid in MODEM_CHECKS:
            c = got.get(cid) or {}
            ok = c.get("ok")
            state = "wait" if blocked or ok is None else ("ok" if ok else "fail")
            items.append(_check(cid, state, str(c.get("detail") or "")[:80], dev))
            if cid in ("modem", "at") and ok is False:
                blocked = True  # the rest can't be known without the modem answering
    if box.last_report_at is not None:
        mine = [ln for ln in lines if ln.box == box.name]
        if not mine:
            items.append(_check("line", "fail", "missing"))
        elif not any(ln.enabled for ln in mine):
            items.append(_check("line", "fail", "disabled"))
        else:
            items.append(_check("line", "ok"))
        items.append(_check("test_call", "ok" if answered else "todo"))
    return items


def box_out(db, box: SimBox, now: datetime | None = None) -> dict:
    now = now or clock.now()
    lines = list(db.execute(select(SimLine).where(SimLine.box == box.name)).scalars())
    answered = False
    if lines:
        answered = bool(
            db.execute(
                select(func.count())
                .select_from(Call)
                .where(
                    Call.line_id.in_([ln.id for ln in lines]),
                    Call.answered_at.is_not(None),
                    Call.created_at >= box.paired_at,
                )
            ).scalar_one()
        )
    items = checklist(box, now, lines, answered)
    diag = box.diagnostics or {}
    return {
        "id": str(box.id),
        "name": box.name,
        "hostname": box.hostname,
        "os": box.os,
        "version": box.version,
        "paired_at": box.paired_at.isoformat(),
        "last_report_at": box.last_report_at.isoformat() if box.last_report_at else None,
        "online": bool(box.last_report_at and now - box.last_report_at <= ONLINE),
        "pending_action": box.pending_action,
        "lines": [{"id": str(ln.id), "name": ln.name, "device": ln.device} for ln in lines],
        "modems": [
            {k: m.get(k) for k in ("device", "model", "imei", "firmware")}
            for m in diag.get("modems") or []
            if isinstance(m, dict)
        ],
        "events": list(diag.get("events") or [])[-5:],
        "checklist": items,
        "ready": all(i["state"] == "ok" for i in items if i["id"] != "test_call") and bool(items),
    }


# ---------------------------------------------------------------------------- company side
class PairOut(BaseModel):
    code: str
    expires_at: datetime
    api_url: str
    commands: dict


@router.post("/simboxes/pair", response_model=PairOut, status_code=201)
def create_pairing(ctx: TenantContext = CanAdmin):
    now = clock.now()
    code = new_code()
    ctx.db.add(SimBoxPairing(code_hash=_hash(code), expires_at=now + timedelta(minutes=PAIR_MINUTES)))
    audit(ctx.db, ctx, "simbox.pair_code_created", "sim_box_pairing")
    ctx.db.commit()
    api_url = get_settings().public_api_base
    return PairOut(
        code=f"{code[:4]}-{code[4:]}",
        expires_at=now + timedelta(minutes=PAIR_MINUTES),
        api_url=api_url,
        commands=install_commands(code, api_url),
    )


@router.get("/simboxes")
def list_boxes(ctx: TenantContext = CanView) -> list[dict]:
    now = clock.now()
    boxes = ctx.db.execute(select(SimBox).order_by(SimBox.paired_at)).scalars()
    return [box_out(ctx.db, b, now) for b in boxes]


class ActionIn(BaseModel):
    action: Literal["reprobe", "reinit", "restart_modem"]


def _box(ctx: TenantContext, box_id: uuid.UUID) -> SimBox:
    box = ctx.db.get(SimBox, box_id)
    if box is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return box


@router.post("/simboxes/{box_id}/action")
def request_action(box_id: uuid.UUID, body: ActionIn, ctx: TenantContext = CanAdmin) -> dict:
    box = _box(ctx, box_id)
    box.pending_action = body.action
    audit(ctx.db, ctx, "simbox.action", "sim_box", box.id, fix=body.action)
    ctx.db.commit()
    return box_out(ctx.db, box)


@router.delete("/simboxes/{box_id}", status_code=204)
def unpair(box_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> None:
    box = _box(ctx, box_id)
    audit(ctx.db, ctx, "simbox.unpaired", "sim_box", box.id, name=box.name)
    ctx.db.delete(box)
    ctx.db.commit()


# ---------------------------------------------------------------------------- box side
class BoxPairIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    hostname: str = Field(default="", max_length=64)
    os: str = Field(default="", max_length=16)


def _box_name(raw, org_id: uuid.UUID) -> str:
    """Reuse the box name the company's lines already use (so they attach), else "main" when it is
    free on the platform, else a unique "box-xxxxxx"."""
    taken = set(raw.execute(select(SimBox.name)).scalars())
    used = list(
        raw.execute(select(SimLine.box).where(SimLine.org_id == org_id).group_by(SimLine.box)).scalars()
    )
    for name in used:
        if name not in taken:
            return name
    others = set(raw.execute(select(SimLine.box).where(SimLine.org_id != org_id)).scalars())
    if "main" not in taken and "main" not in others:
        return "main"
    while True:
        name = f"box-{secrets.token_hex(3)}"
        if name not in taken and name not in others:
            return name


@router.post("/simbox/pair")
def box_pair(body: BoxPairIn, request: Request) -> dict:
    ip = client_ip(request) or "?"
    if pair_limiter.is_blocked(ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    pair_limiter.hit(ip)
    now = clock.now()
    with SessionLocal() as raw:
        pairing = raw.execute(
            select(SimBoxPairing).where(SimBoxPairing.code_hash == _hash(normalize_code(body.code)))
        ).scalar_one_or_none()
        if pairing is None or pairing.used_at is not None or pairing.expires_at < now:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "bad_or_expired_code")
        org_id = pairing.org_id
        name = _box_name(raw, org_id)
        token = "nbx_" + secrets.token_urlsafe(32)
        box = SimBox(
            org_id=org_id,
            name=name,
            token_hash=_hash(token),
            hostname=re.sub(r"[^\w.-]", "", body.hostname)[:64],
            os=body.os.lower()[:16],
            paired_at=now,
            diagnostics={},
        )
        raw.add(box)
        pairing.used_at = now
        try:
            raw.flush()
        except IntegrityError as exc:
            raw.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "try_again") from exc
        pairing.box_id = str(box.id)
        raw.commit()
    return {"box": name, "token": token, "report_every": 30}


def _authed_box(raw, token: str) -> SimBox:
    if not token or not token.startswith("nbx_") or len(token) > 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_box_token")
    box = raw.execute(select(SimBox).where(SimBox.token_hash == _hash(token))).scalar_one_or_none()
    if box is None or not hmac.compare_digest(box.token_hash, _hash(token)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_box_token")
    return box


class Check(BaseModel):
    id: str = Field(max_length=32)
    ok: bool | None = None
    detail: str = Field(default="", max_length=200)


class ModemDiag(BaseModel):
    device: str = Field(max_length=64)
    model: str | None = Field(default=None, max_length=64)
    imei: str | None = Field(default=None, max_length=32)
    firmware: str | None = Field(default=None, max_length=64)
    at_port: str | None = Field(default=None, max_length=64)
    audio_port: str | None = Field(default=None, max_length=64)
    checks: list[Check] = Field(default_factory=list, max_length=20)


class Diagnostics(BaseModel):
    usb_found: bool | None = None
    modems: list[ModemDiag] = Field(default_factory=list, max_length=16)
    events: list[dict] = Field(default_factory=list, max_length=20)
    version: str = Field(default="", max_length=32)
    hostname: str = Field(default="", max_length=64)
    os: str = Field(default="", max_length=16)


class BoxReport(BaseModel):
    devices: list[DeviceStatus] = Field(default_factory=list, max_length=16)
    diagnostics: Diagnostics | None = None


def _line_name(dev: DeviceStatus, n: int) -> str:
    base = (dev.operator or "SIM").strip() or "SIM"
    return f"{base} {n}"[:120]


@router.post("/simbox/report")
def box_report(body: BoxReport, x_box_token: str = Header(default="")) -> dict:
    now = clock.now()
    with SessionLocal() as raw:
        found = _authed_box(raw, x_box_token)
        org_id, box_id = found.org_id, found.id
    with scope_session(SessionLocal(), org_id) as db:
        box = db.get(SimBox, box_id)
        lines = {ln.device: ln for ln in db.execute(select(SimLine).where(SimLine.box == box.name)).scalars()}
        created, unknown = 0, []
        for dev in body.devices:
            line = lines.get(dev.device)
            if line is None:
                try:
                    limits.check(db, org_id, Metric.lines.value)
                except (limits.LimitExceeded, limits.SubscriptionInactive):  # the checklist shows the fix
                    unknown.append(dev.device)
                    continue
                line = SimLine(
                    name=_line_name(dev, len(lines) + 1),
                    box=box.name,
                    device=dev.device,
                    operator=dev.operator or "",
                    daily_cap=20,
                )
                db.add(line)
                lines[dev.device] = line
                created += 1
            apply_device_status(line, dev, now)
        if body.diagnostics is not None:
            d = body.diagnostics.model_dump()
            box.diagnostics = {k: d[k] for k in ("usb_found", "modems", "events")}
            box.version = d["version"] or box.version
            box.hostname = d["hostname"] or box.hostname
            box.os = d["os"] or box.os
        box.last_report_at = now
        action, box.pending_action = box.pending_action, None
        db.commit()
    return {"ok": True, "action": action, "created": created, "unknown": unknown}


@router.get("/simbox/status")
def box_status(x_box_token: str = Header(default="")) -> dict:
    with SessionLocal() as raw:
        found = _authed_box(raw, x_box_token)
        org_id, box_id = found.org_id, found.id
    with scope_session(SessionLocal(), org_id) as db:
        return box_out(db, db.get(SimBox, box_id))
