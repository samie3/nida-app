"""Google Workspace for one company: connect (OAuth), Calendar, Gmail, Contacts, Sheets, Drive backup."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app import clock
from app.audit import audit
from app.booking.providers import get_calendar_settings
from app.crypto import encrypt
from app.db import SessionLocal
from app.deps import CanAdmin, CanEdit, CanView, TenantContext, _load_user, client_ip
from app.google import backup as gbackup
from app.google import calendar as gcal
from app.google import gmail as ggmail
from app.google import oauth
from app.google import sheets as gsheets
from app.google.client import GoogleAuthError, GoogleError
from app.models import (
    BackupRun,
    Contact,
    GmailMessage,
    GoogleConnection,
    GoogleSheetSync,
    Org,
    ProductService,
)
from app.routers.imports import CommitOut, commit_table
from app.schemas import ORM, clean
from app.services.importer import FIELDS
from app.tenancy import scope_session

router = APIRouter(prefix="/google", tags=["google"])
CLIENT_ID_RE = re.compile(r"^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$")


@contextmanager
def google_errors(what: str = "") -> Iterator[None]:
    """Turn Google problems into short error codes the web app translates."""
    try:
        yield
    except oauth.GoogleUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.code) from exc
    except GoogleAuthError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "google_reconnect_needed") from exc
    except GoogleError as exc:
        if exc.status == 404 and what == "sheet":
            raise HTTPException(status.HTTP_404_NOT_FOUND, "google_sheet_not_found") from exc
        if exc.status == 403:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "google_no_access") from exc
        if exc.status == 429:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "google_rate_limited") from exc
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "google_error") from exc


def _conn_or_404(ctx: TenantContext) -> GoogleConnection:
    conn = oauth.get_connection(ctx.db)
    if conn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "google_not_configured")
    return conn


# ------------------------------------------------------------------------------------------ status
@router.get("/status")
def google_status(ctx: TenantContext = CanView) -> dict:
    conn = oauth.get_connection(ctx.db)
    cal = gcal.settings_of(conn)
    drive = gbackup.settings_of(conn)
    platform_ready = bool(oauth.platform_client(ctx.db)[2])
    own = oauth.has_own_client(conn)
    return {
        "configured": own or platform_ready,
        "platform_ready": platform_ready,
        "own_client": own,
        "uses_platform_client": platform_ready and not own,
        # Only the platform owner can set the shared client (the web app links them to the console).
        "can_set_platform": bool(ctx.user.is_platform_owner),
        "client_id": conn.client_id if conn else "",
        "has_secret": bool(conn and conn.encrypted_client_secret),
        "status": conn.status if conn else "not_connected",
        "account_email": conn.account_email if conn else "",
        "features": (conn.features or []) if conn else [],
        "scopes": (conn.scopes or []) if conn else [],
        "last_error": conn.last_error if conn else None,
        "connected_at": conn.connected_at if conn else None,
        "redirect_uri": oauth.redirect_uri(),
        "all_features": list(oauth.FEATURES),
        "calendar": {
            **{k: cal.get(k) for k in (*gcal.DEFAULTS, "last_sync_at", "last_sync_error")},
            "provider": get_calendar_settings(ctx.db).provider,
        },
        "gmail": {
            k: ((conn.gmail or {}) if conn else {}).get(k) for k in ("last_poll_at", "last_poll_error")
        },
        "drive": {
            k: drive.get(k)
            for k in (
                "enabled",
                "hour",
                "retention_days",
                "include_recordings",
                "last_backup_at",
                "last_backup_error",
            )
        },
    }


class ClientIn(BaseModel):
    client_id: str = Field(min_length=20, max_length=300)
    client_secret: str | None = Field(default=None, max_length=300)

    @field_validator("client_id")
    @classmethod
    def _cid(cls, v: str) -> str:
        v = v.strip()
        if not CLIENT_ID_RE.match(v):
            raise ValueError("invalid_google_client_id")
        return v

    @field_validator("client_secret")
    @classmethod
    def _secret(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if len(v) < 10 or any(ch.isspace() for ch in v):
            raise ValueError("invalid_google_client_secret")
        return v


@router.put("/client")
def save_client(body: ClientIn, ctx: TenantContext = CanAdmin) -> dict:
    conn = oauth.get_connection(ctx.db)
    if conn is None:
        if not body.client_secret:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_google_client_secret")
        conn = GoogleConnection(features=[], scopes=[], calendar={}, gmail={}, drive={})
        ctx.db.add(conn)
    changed_client = conn.client_id and conn.client_id != body.client_id
    if changed_client and conn.status == "connected":
        oauth.disconnect(ctx.db, conn)  # tokens belong to the old client
        gcal.use_google_calendar(ctx.db, conn)
    conn.client_id = body.client_id
    if body.client_secret:
        conn.encrypted_client_secret = encrypt(body.client_secret)
    elif not conn.encrypted_client_secret:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_google_client_secret")
    audit(ctx.db, ctx, "google.client_saved", "google_connection", conn.id)
    ctx.db.commit()
    return google_status(ctx)


@router.delete("/client", status_code=204)
def remove_google(ctx: TenantContext = CanAdmin) -> None:
    conn = _conn_or_404(ctx)
    oauth.disconnect(ctx.db, conn)
    gcal.use_google_calendar(ctx.db, None)
    ctx.db.delete(conn)
    audit(ctx.db, ctx, "google.removed", "google_connection", conn.id)
    ctx.db.commit()


class ConnectIn(BaseModel):
    features: list[str] = Field(min_length=1, max_length=5)
    locale: str = "ar"

    @field_validator("features")
    @classmethod
    def _features(cls, v: list[str]) -> list[str]:
        if any(f not in oauth.FEATURES for f in v):
            raise ValueError("unknown_feature")
        return list(dict.fromkeys(v))


@router.post("/connect")
def start_connect(body: ConnectIn, ctx: TenantContext = CanAdmin) -> dict:
    conn = oauth.get_connection(ctx.db)
    if conn is None and oauth.has_client(None, ctx.db):  # platform-wide client: no company setup needed
        conn = GoogleConnection(features=[], scopes=[], calendar={}, gmail={}, drive={})
        ctx.db.add(conn)
        ctx.db.commit()
    if conn is None or not oauth.has_client(conn, ctx.db):
        raise HTTPException(status.HTTP_409_CONFLICT, "google_not_configured")
    state = oauth.make_state(ctx.org_id, ctx.user.id, body.features, body.locale)
    return {"url": oauth.authorize_url(conn, state, body.features)}


def _back(locale: str, result: str, reason: str = "") -> RedirectResponse:
    q = f"tab=google&google={result}" + (f"&reason={reason}" if reason else "")
    return RedirectResponse(f"/{locale}/integrations?{q}", status_code=303)


@router.get("/oauth/callback", include_in_schema=False)
def oauth_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    """Google sends the browser here after the consent screen (through the web proxy)."""
    claims = oauth.read_state(state) if state else None
    locale = (claims or {}).get("locale", "ar")
    if claims is None:
        return _back(locale, "error", "state_invalid")
    if error:
        return _back(locale, "error", "access_denied" if error == "access_denied" else "google_refused")
    db = SessionLocal()
    try:
        try:
            user = _load_user(request, db)
        except HTTPException:
            return _back(locale, "error", "login_required")
        # The person who pressed Connect must be the one coming back, in the same company.
        if str(user.id) != claims["sub"] or str(user.org_id) != claims["org"]:
            return _back(locale, "error", "state_invalid")
        org = db.get(Org, user.org_id)
        scope_session(db, org.id)
        conn = oauth.get_connection(db)
        if conn is None or not code:
            return _back(locale, "error", "state_invalid")
        try:
            oauth.finish_connect(db, conn, code, claims.get("features", []), user.id)
            gcal.use_google_calendar(db, conn)
        except GoogleError as exc:
            db.rollback()
            return _back(
                locale, "error", "no_refresh_token" if exc.code == "no_refresh_token" else "exchange_failed"
            )
        ctx = TenantContext(user=user, org=org, db=db, ip=client_ip(request))
        audit(db, ctx, "google.connected", "google_connection", conn.id, features=",".join(conn.features))
        db.commit()
        missing = [f for f in claims.get("features", []) if f not in conn.features]
        return _back(locale, "partial" if missing else "connected")
    finally:
        db.close()


@router.post("/disconnect")
def disconnect(ctx: TenantContext = CanAdmin) -> dict:
    conn = _conn_or_404(ctx)
    oauth.disconnect(ctx.db, conn)
    gcal.use_google_calendar(ctx.db, conn)
    audit(ctx.db, ctx, "google.disconnected", "google_connection", conn.id)
    ctx.db.commit()
    return google_status(ctx)


class GoogleCalendarIn(BaseModel):
    """Which Google calendar meetings go to, and whether they get a Meet link. Working hours, meeting
    length and notice are the calendar's own settings (/calendar/settings)."""

    calendar_id: str | None = Field(default=None, min_length=1, max_length=300)
    add_meet: bool | None = None


class DriveSettings(BaseModel):
    enabled: bool | None = None
    hour: int | None = Field(default=None, ge=0, le=23)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    include_recordings: bool | None = None


class SettingsIn(BaseModel):
    calendar: GoogleCalendarIn | None = None
    drive: DriveSettings | None = None


@router.patch("/settings")
def update_settings(body: SettingsIn, ctx: TenantContext = CanAdmin) -> dict:
    conn = _conn_or_404(ctx)
    if body.calendar:
        new = {**(conn.calendar or {}), **body.calendar.model_dump(exclude_none=True)}
        if body.calendar.calendar_id and body.calendar.calendar_id != (conn.calendar or {}).get(
            "calendar_id"
        ):
            new.pop("sync_token", None)  # another calendar = start sync again
        conn.calendar = new
    if body.drive:
        conn.drive = {**(conn.drive or {}), **body.drive.model_dump(exclude_none=True)}
    audit(ctx.db, ctx, "google.settings_saved", "google_connection", conn.id)
    ctx.db.commit()
    return google_status(ctx)


# ------------------------------------------------------------------------------------------ calendar
# Meetings, free slots and booking live in /calendar/* (app/routers/calendar.py); Google Calendar is
# the calendar provider there while it is connected. Here: only the Google → Nida sync.
@router.post("/calendar/sync")
def sync_calendar(ctx: TenantContext = CanAdmin) -> dict:
    with google_errors():
        stats = gcal.sync_google(ctx.db, ctx.org)
    ctx.db.commit()
    return stats


# ------------------------------------------------------------------------------------------ gmail
class EmailIn(BaseModel):
    contact_id: uuid.UUID
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20000)


class GmailOut(ORM):
    id: uuid.UUID
    gmail_id: str
    thread_id: str
    contact_id: uuid.UUID | None
    direction: str
    from_email: str
    to_email: str
    subject: str
    snippet: str
    sent_at: datetime | None


@router.post("/gmail/send", response_model=GmailOut, status_code=201)
def send_email(body: EmailIn, ctx: TenantContext = CanEdit):
    contact = ctx.db.get(Contact, body.contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    with google_errors():
        try:
            row = ggmail.send_to_contact(
                ctx.db, ctx.org, contact, clean(body.subject) or "", clean(body.body) or "", ctx.user.id
            )
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    audit(ctx.db, ctx, "email.sent", "contact", contact.id, provider="gmail")
    ctx.db.commit()
    return row


@router.get("/gmail/messages", response_model=list[GmailOut])
def list_messages(contact_id: uuid.UUID, ctx: TenantContext = CanView):
    return (
        ctx.db.execute(
            select(GmailMessage)
            .where(GmailMessage.contact_id == contact_id)
            .order_by(GmailMessage.created_at.desc())
        )
        .scalars()
        .all()
    )


@router.post("/gmail/poll")
def poll_gmail(ctx: TenantContext = CanAdmin) -> dict:
    with google_errors():
        stats = ggmail.poll_replies(ctx.db, ctx.org)
    ctx.db.commit()
    return stats


# ------------------------------------------------------------------------------------------ contacts
@router.post("/contacts/preview")
def contacts_preview(ctx: TenantContext = CanEdit) -> dict:
    with google_errors():
        table = gsheets.read_contacts(ctx.db)
    ctx.db.commit()
    return {
        "total": len(table.rows),
        "with_phone": sum(1 for r in table.rows if r[1]),
        "with_email": sum(1 for r in table.rows if r[2]),
        "headers": table.headers,
        "sample": table.rows[:5],
    }


class ContactsImportIn(BaseModel):
    tag: str = Field(default="", max_length=64)


@router.post("/contacts/import", response_model=CommitOut)
def contacts_import(body: ContactsImportIn, ctx: TenantContext = CanEdit):
    with google_errors():
        table = gsheets.read_contacts(ctx.db)
    if not table.rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "google_contacts_empty")
    return commit_table(
        ctx,
        table,
        dict(gsheets.CONTACT_MAPPING),
        source="google_contacts",
        filename="Google Contacts",
        source_label="Google Contacts",
        tag=clean(body.tag) or "",
    )


# ------------------------------------------------------------------------------------------ sheets
class SheetPreviewIn(BaseModel):
    url: str = Field(min_length=10, max_length=500)
    sheet_name: str = Field(default="", max_length=200)
    kind: Literal["leads", "products"] = "leads"


def _sheet_id(url: str) -> str:
    try:
        return gsheets.parse_sheet_ref(url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_sheet_url") from exc


@router.post("/sheets/preview")
def sheet_preview(body: SheetPreviewIn, ctx: TenantContext = CanEdit) -> dict:
    sid = _sheet_id(body.url)
    with google_errors("sheet"):
        meta, table = gsheets.read_table(ctx.db, sid, body.sheet_name)
    ctx.db.commit()
    if not table.headers:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty_file")
    from app.services import importer

    mapping = (
        importer.suggest_mapping(table) if body.kind == "leads" else gsheets.suggest_product_mapping(table)
    )
    return {
        "spreadsheet_id": sid,
        "title": meta["title"],
        "sheets": meta["sheets"],
        "sheet_name": body.sheet_name or (meta["sheets"][0] if meta["sheets"] else ""),
        "headers": table.headers,
        "sample": table.rows[:5],
        "row_count": len(table.rows),
        "mapping": mapping,
        "fields": FIELDS if body.kind == "leads" else gsheets.PRODUCT_FIELDS,
    }


class SheetOut(ORM):
    id: uuid.UUID
    spreadsheet_id: str
    sheet_name: str
    title: str
    kind: str
    mapping: dict
    auto_sync: bool
    interval_minutes: int
    last_synced_at: datetime | None
    last_status: str
    last_error: str | None
    last_stats: dict
    created_at: datetime


class SheetIn(SheetPreviewIn):
    mapping: dict[str, str]
    auto_sync: bool = True
    interval_minutes: int = Field(default=60, ge=5, le=1440)
    tag: str = Field(default="", max_length=64)


class SheetPatch(BaseModel):
    mapping: dict[str, str] | None = None
    auto_sync: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=1440)


def _check_mapping(kind: str, mapping: dict[str, str]) -> dict[str, str]:
    allowed = FIELDS + [""] if kind == "leads" else gsheets.PRODUCT_FIELDS
    if len(mapping) > 200 or any(v not in allowed for v in mapping.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_mapping")
    if kind == "leads" and "phone" not in mapping.values() and "email" not in mapping.values():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "phone_or_email_column_required")
    if kind == "products" and "name" not in mapping.values():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "name_column_required")
    return mapping


def run_sheet_sync(ctx: TenantContext, link: GoogleSheetSync) -> dict:
    """Read the sheet now and apply it. Records ok/error on the link; raises GoogleUnavailable/GoogleError."""
    try:
        _, table = gsheets.read_table(ctx.db, link.spreadsheet_id, link.sheet_name)
        if link.kind == "products":
            stats = gsheets.sync_products(ctx.db, link, table)
        else:
            res = commit_table(
                ctx,
                table,
                {h: f for h, f in (link.mapping or {}).items()},
                source="google_sheets",
                filename=link.title[:300],
                source_label=f"Google Sheets: {link.title}"[:64],
                tag=(link.last_stats or {}).get("tag", ""),
            )
            stats = {k: getattr(res, k) for k in ("total_rows", "created", "updated", "invalid_phones")}
            stats["tag"] = (link.last_stats or {}).get("tag", "")
    except (GoogleError, oauth.GoogleUnavailable, ValueError) as exc:
        ctx.db.rollback()
        link = ctx.db.get(GoogleSheetSync, link.id)
        gsheets.mark_synced(link, error=getattr(exc, "code", None) or str(exc) or type(exc).__name__)
        ctx.db.commit()
        raise
    gsheets.mark_synced(link, stats)
    ctx.db.commit()
    return stats


@router.get("/sheets", response_model=list[SheetOut])
def list_sheets(ctx: TenantContext = CanView):
    # Import links only; the report export spreadsheet has its own place on the Reports screen.
    return (
        ctx.db.execute(
            select(GoogleSheetSync)
            .where(GoogleSheetSync.kind != gsheets.REPORT_KIND)
            .order_by(GoogleSheetSync.created_at)
        )
        .scalars()
        .all()
    )


@router.post("/sheets", response_model=SheetOut, status_code=201)
def add_sheet(body: SheetIn, ctx: TenantContext = CanAdmin):
    sid = _sheet_id(body.url)
    mapping = _check_mapping(body.kind, body.mapping)
    with google_errors("sheet"):
        meta, _ = gsheets.read_table(ctx.db, sid, body.sheet_name)
    link = GoogleSheetSync(
        spreadsheet_id=sid,
        sheet_name=body.sheet_name[:200],
        title=(meta.get("title") or sid)[:300],
        kind=body.kind,
        mapping=mapping,
        auto_sync=body.auto_sync,
        interval_minutes=body.interval_minutes,
        last_stats={"tag": clean(body.tag) or ""},
    )
    ctx.db.add(link)
    ctx.db.flush()
    audit(ctx.db, ctx, "google.sheet_linked", "google_sheet", link.id, kind=body.kind)
    ctx.db.commit()
    try:
        with google_errors("sheet"):
            run_sheet_sync(ctx, link)
    except HTTPException:
        pass  # link is saved with last_status=error; the screen shows why
    ctx.db.refresh(link)
    return link


@router.patch("/sheets/{link_id}", response_model=SheetOut)
def update_sheet(link_id: uuid.UUID, body: SheetPatch, ctx: TenantContext = CanAdmin):
    link = ctx.db.get(GoogleSheetSync, link_id)
    if link is None or link.kind == gsheets.REPORT_KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if body.mapping is not None:
        link.mapping = _check_mapping(link.kind, body.mapping)
    if body.auto_sync is not None:
        link.auto_sync = body.auto_sync
    if body.interval_minutes is not None:
        link.interval_minutes = body.interval_minutes
    ctx.db.commit()
    return link


@router.post("/sheets/{link_id}/sync", response_model=SheetOut)
def sync_sheet(link_id: uuid.UUID, ctx: TenantContext = CanEdit):
    link = ctx.db.get(GoogleSheetSync, link_id)
    if link is None or link.kind == gsheets.REPORT_KIND:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    with google_errors("sheet"):
        try:
            run_sheet_sync(ctx, link)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    ctx.db.refresh(link)
    return link


@router.delete("/sheets/{link_id}", status_code=204)
def delete_sheet(link_id: uuid.UUID, ctx: TenantContext = CanAdmin) -> None:
    link = ctx.db.get(GoogleSheetSync, link_id)
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    # Products that came from this sheet stay (the AI keeps using them) and become normal products.
    for p in ctx.db.execute(
        select(ProductService).where(ProductService.external_key.like(f"sheet:{link.id}:%"))
    ).scalars():
        p.source, p.external_key = "manual", None
    ctx.db.delete(link)
    audit(ctx.db, ctx, "google.sheet_unlinked", "google_sheet", link_id)
    ctx.db.commit()


# -------------------------------------------------------------------------- reports → Google Sheet (8.4)
class ReportExportIn(BaseModel):
    start: date | None = None
    end: date | None = None
    campaign_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    line_id: uuid.UUID | None = None
    locale: Literal["ar", "en"] = "ar"
    # auto = the company's report spreadsheet from last time (new the first time) · new · sheet (url below)
    target: Literal["auto", "new", "sheet"] = "auto"
    url: str = Field(default="", max_length=500)


@router.get("/reports/export")
def report_export_status(ctx: TenantContext = CanView) -> dict:
    """Where the last export went (for the Reports screen's "Open sheet" link)."""
    link = gsheets.report_link(ctx.db)
    if link is None:
        return {"spreadsheet_id": None, "url": None, "last_exported_at": None}
    return {
        "spreadsheet_id": link.spreadsheet_id,
        "url": f"https://docs.google.com/spreadsheets/d/{link.spreadsheet_id}/edit",
        "title": link.title,
        "last_exported_at": link.last_synced_at,
        "last_status": link.last_status,
        "last_error": link.last_error,
    }


@router.post("/reports/export")
def report_export(body: ReportExportIn, ctx: TenantContext = CanEdit) -> dict:
    """Write the Reports overview + per-campaign + per-day tables to a Google Sheet (same filters)."""
    from app.routers.reports import overview_data

    sid = _sheet_id(body.url) if body.target == "sheet" else None
    data = overview_data(ctx.db, ctx.org, body.start, body.end, body.campaign_id, body.agent_id, body.line_id)
    tz = ZoneInfo(ctx.org.timezone or "Asia/Riyadh")
    stamp = f"{clock.now().astimezone(tz):%Y-%m-%d %H:%M}"
    tabs = gsheets.report_tabs(data, body.locale, stamp)
    lab = gsheets.REPORT_LABELS[body.locale]
    title = f"{lab['title']} – {ctx.org.name}"[:200]
    try:
        with google_errors("sheet"):
            res = gsheets.export_report(ctx.db, tabs, title, body.target, sid, rtl=body.locale == "ar")
    except HTTPException as exc:
        if body.target == "sheet" and exc.detail in ("google_no_access", "google_sheet_not_found"):
            # drive.file: Nida can only write to spreadsheets it created itself.
            raise HTTPException(status.HTTP_403_FORBIDDEN, "google_sheet_not_writable") from exc
        raise
    audit(ctx.db, ctx, "google.report_exported", "google_sheet", None, spreadsheet_id=res["spreadsheet_id"])
    ctx.db.commit()
    return res


# ------------------------------------------------------------------------------------------ backup
class BackupOut(ORM):
    id: uuid.UUID
    trigger: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    file_name: str
    size_bytes: int
    rows: int
    recordings_uploaded: int
    deleted_old: int
    error: str | None


@router.get("/backup/runs", response_model=list[BackupOut])
def backup_runs(ctx: TenantContext = CanAdmin):
    return ctx.db.execute(select(BackupRun).order_by(BackupRun.created_at.desc()).limit(20)).scalars().all()


@router.post("/backup/run", response_model=BackupOut)
def backup_now(ctx: TenantContext = CanAdmin):
    running = ctx.db.execute(
        select(func.count()).where(
            BackupRun.status == "running", BackupRun.started_at > clock.now() - timedelta(hours=2)
        )
    ).scalar_one()
    if running:
        raise HTTPException(status.HTTP_409_CONFLICT, "backup_running")
    run = gbackup.run_backup(ctx.db, ctx.org, trigger="manual")
    audit(ctx.db, ctx, "google.backup", "backup_run", run.id, status=run.status)
    ctx.db.commit()
    return run
