"""Gmail as an email channel: send from the company mailbox and pull customer replies into the timeline.

Channel hook: `EmailSender` is the minimal interface an email channel adapter implements. Phase 3's
Channel layer (SMTP, WhatsApp, …) can register `GmailSender` as the "gmail" email adapter; it only needs
`send(...)`. Until then the dashboard and automations call `send_to_contact()` here directly.
"""

from __future__ import annotations

import base64
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.google import oauth
from app.google.client import GoogleError, get_client
from app.models import Contact, ContactEvent, GmailMessage, Org


@dataclass
class SendResult:
    message_id: str
    thread_id: str
    provider: str = "gmail"


class EmailSender(Protocol):
    name: str

    def send(
        self, to: str, subject: str, text: str, *, html: str | None = None, thread_id: str | None = None
    ) -> SendResult: ...


class GmailSender:
    name = "gmail"

    def __init__(self, db: Session, org: Org):
        self.db, self.org = db, org
        self.conn, self.access = oauth.require(db, "gmail")

    def send(self, to, subject, text, *, html=None, thread_id=None) -> SendResult:
        msg = EmailMessage()
        msg["From"] = formataddr((self.org.name, self.conn.account_email)) if self.conn.account_email else ""
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        if not msg["From"]:
            del msg["From"]  # Gmail fills in the account address
        res = get_client().send_message(self.access, msg.as_bytes(), thread_id)
        return SendResult(message_id=res["id"], thread_id=res.get("threadId", ""))


def send_to_contact(
    db: Session, org: Org, contact: Contact, subject: str, text: str, user_id: uuid.UUID | None
) -> GmailMessage:
    sender = GmailSender(db, org)  # first: "Gmail not connected" is the more useful message
    if not contact.email:
        raise ValueError("contact_has_no_email")
    # Reply inside the last conversation with this contact, so the customer sees one thread.
    last_thread = db.execute(
        select(GmailMessage.thread_id)
        .where(GmailMessage.contact_id == contact.id, GmailMessage.thread_id != "")
        .order_by(GmailMessage.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    res = sender.send(contact.email, subject, text, thread_id=last_thread)
    row = GmailMessage(
        gmail_id=res.message_id,
        thread_id=res.thread_id,
        contact_id=contact.id,
        direction="out",
        from_email=sender.conn.account_email,
        to_email=contact.email,
        subject=subject[:500],
        snippet=text[:4000],
        sent_at=clock.now(),
        sent_by=user_id,
    )
    db.add(row)
    db.add(
        ContactEvent(
            contact_id=contact.id,
            kind="email_out",
            title=subject[:300],
            body=text[:4000],
            meta={"gmail_id": res.message_id, "thread_id": res.thread_id, "to": contact.email},
        )
    )
    contact.last_contacted_at = clock.now()
    db.flush()
    return row


# ------------------------------------------------------------------------------------------ replies
_QUOTE_START = re.compile(r"^(On .+ wrote:|في .+ كتب:|-----Original Message-----|From: .+)$", re.MULTILINE)


def _headers(payload: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in payload.get("headers", [])}


def _plain_text(payload: dict) -> str:
    if payload.get("mimeType", "").startswith("text/plain") and (payload.get("body") or {}).get("data"):
        try:
            return base64.urlsafe_b64decode(payload["body"]["data"] + "==").decode("utf-8", "replace")
        except (ValueError, TypeError):
            return ""
    for part in payload.get("parts", []) or []:
        text = _plain_text(part)
        if text:
            return text
    return ""


def strip_quoted(text: str) -> str:
    """Keep only the new part of a reply (drop the quoted earlier message)."""
    m = _QUOTE_START.search(text)
    if m:
        text = text[: m.start()]
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def poll_replies(db: Session, org: Org) -> dict:
    """Read new inbox mail from known contacts (or in threads we started) into their timeline."""
    conn, access = oauth.require(db, "gmail")
    client = get_client()
    state = dict(conn.gmail or {})
    last = state.get("last_poll_at")
    since = datetime.fromisoformat(last) - timedelta(minutes=10) if last else clock.now() - timedelta(days=2)
    query = f"in:inbox -from:me after:{int(since.timestamp())}"
    stats = {"checked": 0, "added": 0}
    ids = client.list_messages(access, query, limit=100)
    known = (
        set(db.execute(select(GmailMessage.gmail_id).where(GmailMessage.gmail_id.in_(ids))).scalars())
        if ids
        else set()
    )
    for mid in ids:
        if mid in known:
            continue
        stats["checked"] += 1
        try:
            msg = client.get_message(access, mid)
        except GoogleError as exc:
            if exc.status == 404:
                continue
            raise
        payload = msg.get("payload") or {}
        h = _headers(payload)
        from_email = parseaddr(h.get("from", ""))[1].lower()
        thread_id = msg.get("threadId", "")
        contact = None
        if from_email:
            contact = (
                db.execute(select(Contact).where(func.lower(Contact.email) == from_email)).scalars().first()
            )
        if contact is None and thread_id:
            cid = db.execute(
                select(GmailMessage.contact_id)
                .where(GmailMessage.thread_id == thread_id, GmailMessage.contact_id.is_not(None))
                .limit(1)
            ).scalar_one_or_none()
            contact = db.get(Contact, cid) if cid else None
        if contact is None:
            continue  # not a customer: Nida never stores unrelated mail
        body = strip_quoted(_plain_text(payload)) or msg.get("snippet", "")
        subject = h.get("subject", "")
        try:
            sent_at = datetime.fromtimestamp(int(msg.get("internalDate", "0")) / 1000, UTC)
        except ValueError:
            sent_at = clock.now()
        db.add(
            GmailMessage(
                gmail_id=mid,
                thread_id=thread_id,
                contact_id=contact.id,
                direction="in",
                from_email=from_email,
                to_email=conn.account_email,
                subject=subject[:500],
                snippet=body[:4000],
                sent_at=sent_at,
            )
        )
        db.add(
            ContactEvent(
                contact_id=contact.id,
                kind="email_in",
                title=subject[:300],
                body=body[:4000],
                meta={"gmail_id": mid, "thread_id": thread_id, "from": from_email},
            )
        )
        stats["added"] += 1
    state.update({"last_poll_at": clock.now().isoformat(), "last_poll_error": None})
    conn.gmail = state
    db.flush()
    return stats
