"""Social DMs & auto-commenting: storing DMs in the inbox, rule matching, safety caps and the action log.

Safety, in this order, before any automatic action:
  1. pause-all (one click) stops everything;
  2. the per-platform switch (DM auto-reply / auto-commenting) must be ON (default OFF);
  3. the platform must allow it through its official API (TikTok: no);
  4. quiet hours of the rule (company time);
  5. the company's daily cap (clamped to HARD_DAILY_MAX) and the rule's daily cap;
  6. a per-platform hourly limit well under each platform's published limits;
  7. never twice for the same comment / message, never to the company's own account, never to an
     opted-out contact.
Every decision (sent, skipped with reason, failed) is written to `social_action_logs`.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.config import get_settings
from app.crypto import CryptoError, decrypt
from app.models import (
    ALL_PLATFORMS,
    Agent,
    Contact,
    ContactEvent,
    Message,
    Org,
    SocialAccount,
    SocialActionLog,
    SocialCommentRule,
    SocialIdentity,
    SocialSettings,
)
from app.singleton import save_first
from app.social.platforms import CAPABILITIES, Incoming, SocialError, get_client

HARD_DAILY_MAX = 1000  # no company setting can go above this
# Automatic actions per platform per hour: far below the platforms' own limits, so an account never
# looks like a bot or gets throttled (Instagram allows ~200 DMs/hour per account, X far fewer writes).
HOURLY_LIMIT = {"instagram": 60, "x": 20, "tiktok": 20, "whatsapp": 60}
REPLY_MAX = 900  # characters (fits Instagram, WhatsApp; X replies are cut to 280)
X_MAX = 280

_AR_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u0640]")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ------------------------------------------------------------------------------------------ text
def normalize(text: str) -> str:
    """Lower-case, no tashkeel/tatweel, one alef / ya / ha form, so كم السعر matches كم السّعر."""
    t = _AR_DIACRITICS.sub("", (text or "").lower())
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def parse_keywords(raw) -> list[str]:
    """Keywords from a list or a comma text ("," or Arabic "،" or new lines), trimmed, unique."""
    items = raw if isinstance(raw, list) else re.split(r"[,،\n]", str(raw or ""))
    out: list[str] = []
    for k in items:
        k = str(k).strip()[:60]
        if k and k not in out:
            out.append(k)
    return out[:30]


_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ب", "ف", "ل")


def _strip_prefix(word: str) -> str:
    """Drop one Arabic prefix (ال، وال، بال، و، ب ...) when a real word stays: السعر -> سعر."""
    for p in _PREFIXES:
        if word.startswith(p) and len(word) - len(p) >= 3:
            return word[len(p) :]
    return word


def _stems(text: str) -> str:
    return " ".join(_strip_prefix(w) for w in normalize(text).split())


def rule_matches(rule: SocialCommentRule, text: str) -> bool:
    """Any keyword found in the comment (whole words or phrases; Arabic prefixes like ال are ignored).
    No keywords = every comment."""
    keys = [k for k in (normalize(k) for k in (rule.keywords or [])) if k]
    if not keys:
        return bool(normalize(text))
    plain, stemmed = f" {normalize(text)} ", f" {_stems(text)} "
    return any(f" {k} " in plain or f" {_stems(k)} " in stemmed for k in keys)


def in_quiet_hours(start: str, end: str, local: datetime) -> bool:
    """True inside [start, end) company time; works across midnight (22:00 -> 08:00)."""
    if not (_HHMM.match(start or "") and _HHMM.match(end or "")) or start == end:
        return False
    s, e = time.fromisoformat(start), time.fromisoformat(end)
    t = local.time().replace(second=0, microsecond=0)
    return s <= t < e if s < e else (t >= s or t < e)


def is_arabic(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


# ------------------------------------------------------------------------------------- settings
def get_social_settings(db: Session) -> SocialSettings:
    s = db.execute(select(SocialSettings)).scalar_one_or_none()
    if s is None:
        s = SocialSettings(
            dm_auto_reply={p: False for p in ALL_PLATFORMS},
            auto_comment={p: False for p in ALL_PLATFORMS},
            paused=False,
            daily_cap=200,
            webhook_verify_token=secrets.token_urlsafe(24),
        )
        s = save_first(db, s)
    return s


def get_account(db: Session, platform: str) -> SocialAccount | None:
    return db.execute(select(SocialAccount).where(SocialAccount.platform == platform)).scalar_one_or_none()


ENV_KEYS = {
    "instagram": ("meta_app_id", "meta_app_secret"),
    "x": ("x_client_id", "x_client_secret"),
    "tiktok": ("tiktok_client_key", "tiktok_client_secret"),
}


def app_credentials(acc: SocialAccount | None, platform: str) -> tuple[str, str, str]:
    """(app id, secret, source): the company's own keys win, else the platform-wide ones from .env."""
    if acc is not None and acc.app_id and acc.app_secret_enc:
        try:
            return acc.app_id, decrypt(acc.app_secret_enc), "company"
        except CryptoError:
            pass
    s = get_settings()
    id_attr, secret_attr = ENV_KEYS[platform]
    if getattr(s, id_attr) and getattr(s, secret_attr):
        return getattr(s, id_attr), getattr(s, secret_attr), "platform"
    return "", "", ""


def token_of(acc: SocialAccount) -> str:
    try:
        return decrypt(acc.access_token_enc) if acc.access_token_enc else ""
    except CryptoError:
        return ""


def _org_now(org: Org, now: datetime) -> datetime:
    try:
        return now.astimezone(ZoneInfo(org.timezone or "Asia/Riyadh"))
    except Exception:  # noqa: BLE001 - a bad zone name must never stop the module
        return now.astimezone(ZoneInfo("Asia/Riyadh"))


def _day_start(org: Org, now: datetime) -> datetime:
    local = _org_now(org, now)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def sent_count(db: Session, since: datetime, platform: str | None = None, rule_id=None) -> int:
    q = (
        select(func.count())
        .select_from(SocialActionLog)
        .where(
            SocialActionLog.auto.is_(True),
            SocialActionLog.status == "sent",
            SocialActionLog.created_at >= since,
        )
    )
    if platform:
        q = q.where(SocialActionLog.platform == platform)
    if rule_id:
        q = q.where(SocialActionLog.rule_id == rule_id)
    return db.execute(q).scalar_one()


def effective_cap(settings: SocialSettings) -> int:
    return max(0, min(int(settings.daily_cap or 0), HARD_DAILY_MAX))


def block_reason(
    db: Session,
    org: Org,
    settings: SocialSettings,
    platform: str,
    kind: str,
    now: datetime,
    rule: SocialCommentRule | None = None,
) -> str | None:
    """Why an automatic action must NOT happen now, or None when it may."""
    if settings.paused:
        return "paused"
    switch = settings.dm_auto_reply if kind == "dm_reply" else settings.auto_comment
    if not (switch or {}).get(platform, False):
        return "switched_off"
    if not CAPABILITIES.get(platform, {}).get("dm" if kind == "dm_reply" else "comments", False):
        return "unsupported"
    if rule is not None and in_quiet_hours(rule.quiet_start, rule.quiet_end, _org_now(org, now)):
        return "quiet_hours"
    if sent_count(db, _day_start(org, now)) >= effective_cap(settings):
        return "daily_cap"
    if rule is not None and sent_count(db, _day_start(org, now), rule_id=rule.id) >= max(0, rule.daily_cap):
        return "rule_cap"
    if sent_count(db, now - timedelta(hours=1), platform=platform) >= HOURLY_LIMIT.get(platform, 20):
        return "rate_limited"
    return None


def log_action(db: Session, **kw) -> SocialActionLog:
    row = SocialActionLog(**kw)
    row.text = (row.text or "")[:REPLY_MAX]
    row.incoming = (row.incoming or "")[:2000]
    db.add(row)
    db.flush()
    return row


# -------------------------------------------------------------------------------------------- AI
def _knowledge(db: Session) -> str:
    from app.services.agent_prompt import _instructions_text, _workspace_text  # reuse the call agent's

    return "\n".join(x for x in (_workspace_text(db), _instructions_text(db)) if x)


def suggest_reply(db: Session, org: Org, platform: str, incoming: str, kind: str = "dm") -> str:
    """A short reply in the company's voice, from its workspace knowledge. Raises on AI failure."""
    from app.ai.providers import complete_json

    agent = db.execute(select(Agent).order_by(Agent.created_at)).scalars().first()
    tone = ""
    if agent is not None:
        tone = "\n".join(x for x in (agent.persona, agent.instructions) if x)[:1500]
    lang = "ar" if is_arabic(incoming) else "en"
    style = (
        "Reply in natural everyday Saudi Arabic as people text (for example: هلا، أبشر، ريال). "
        "Never formal MSA endings like ريالاً."
        if lang == "ar"
        else "Reply in clear, friendly English."
    )
    where = (
        "a public comment on the company's post" if kind == "comment" else f"a direct message on {platform}"
    )
    limit = 260 if platform == "x" else 450
    system = (
        f"You answer {where} for the business below. {style} Keep it under {limit} characters, warm and "
        "human, one or two sentences. Use only facts from the business info; if unsure, invite them to "
        "message or call. Never mention prices that are not listed. Never name any technology, model, "
        "vendor or provider. Do not use emojis unless the customer did. For a public comment, never share "
        'private details; invite them to DM. Return JSON: {"reply": "..."}\n\n'
        f"Business info:\n{_knowledge(db)[:6000]}\n\nTone and instructions:\n{tone}"
    )
    data = complete_json(db, system, incoming[:2000], operation="social_reply")
    reply = str(data.get("reply") or "").strip()
    if not reply:
        raise ValueError("empty reply")
    return reply[: (X_MAX if platform == "x" else REPLY_MAX)]


# ------------------------------------------------------------------------------- DMs and contacts
def identity_contact(db: Session, platform: str, user_id: str, handle: str) -> Contact:
    ident = db.execute(
        select(SocialIdentity).where(
            SocialIdentity.platform == platform, SocialIdentity.external_user_id == user_id
        )
    ).scalar_one_or_none()
    if ident is not None:
        if handle and ident.handle != handle:
            ident.handle = handle[:120]
        return db.get(Contact, ident.contact_id)
    contact = Contact(full_name=(f"@{handle}" if handle else "")[:200], source=f"inbound_{platform}")
    db.add(contact)
    db.flush()
    db.add(ContactEvent(contact_id=contact.id, kind="created", title=f"inbound_{platform}"))
    db.add(
        SocialIdentity(
            platform=platform, external_user_id=user_id[:120], handle=handle[:120], contact_id=contact.id
        )
    )
    db.flush()
    return contact


def store_dm(
    db: Session, org: Org, platform: str, item: Incoming, now: datetime | None = None
) -> Message | None:
    """Save an inbound DM into the shared inbox (Message table). Returns None for duplicates."""
    now = now or clock.now()
    if (
        item.id
        and db.execute(
            select(Message.id).where(Message.external_id == item.id[:200], Message.direction == "in")
        ).first()
    ):
        return None
    contact = identity_contact(db, platform, item.author_id, item.author_handle)
    msg = Message(
        contact_id=contact.id,
        channel=platform,
        direction="in",
        status="received",
        purpose="reply",
        provider=platform,
        from_addr=(item.author_handle or item.author_id)[:320],
        body=(item.text or "")[:20000],
        external_id=(item.id or "")[:200] or None,
        sent_by="customer",
        sent_at=now,
    )
    db.add(msg)
    db.flush()
    return msg


def recipient_id(db: Session, platform: str, contact_id: uuid.UUID) -> str:
    ident = (
        db.execute(
            select(SocialIdentity).where(
                SocialIdentity.platform == platform, SocialIdentity.contact_id == contact_id
            )
        )
        .scalars()
        .first()
    )
    return ident.external_user_id if ident else ""


def send_dm(
    db: Session, org: Org, platform: str, contact: Contact, text: str, by: str, now: datetime | None = None
) -> Message:
    """Send a DM on Instagram / X through the official API and store it. Raises SocialError."""
    now = now or clock.now()
    acc = get_account(db, platform)
    if acc is None or acc.status != "connected":
        raise SocialError("not_connected")
    to = recipient_id(db, platform, contact.id)
    if not to:
        raise SocialError("no_recipient")
    body = text.strip()[:2000]
    msg = Message(
        contact_id=contact.id,
        channel=platform,
        direction="out",
        status="sending",
        purpose="reply",
        provider=platform,
        to_addr=to[:320],
        from_addr=acc.handle[:320],
        body=body,
        sent_by=by[:32],
    )
    db.add(msg)
    try:
        ext = get_client().send_dm(platform, token_of(acc), acc.external_id, to, body, acc.page_id)
    except SocialError as exc:
        msg.status, msg.error = "failed", exc.code
        if exc.code == "reconnect_needed":
            acc.status, acc.last_error = "error", "reconnect_needed"
        db.flush()
        raise
    msg.status, msg.external_id, msg.sent_at = "sent", ext[:200] or None, now
    contact.last_contacted_at = now
    db.flush()
    return msg


def _whatsapp_send(db: Session, org: Org, contact: Contact, text: str, by: str, now: datetime) -> Message:
    from app.messaging.service import SendRequest, send

    return send(
        db, org, SendRequest(channel="whatsapp", contact=contact, body=text, purpose="reply", sent_by=by), now
    )


def reply(db: Session, org: Org, platform: str, contact: Contact, text: str, by: str, now=None) -> Message:
    """Manual or automatic DM reply on any social platform, WhatsApp included."""
    now = now or clock.now()
    if platform == "whatsapp":
        return _whatsapp_send(db, org, contact, text, by, now)
    return send_dm(db, org, platform, contact, text, by, now)


def auto_reply_dm(
    db: Session, org: Org, platform: str, msg: Message, now: datetime | None = None
) -> SocialActionLog:
    """After a DM arrives: answer with AI if the company switched DM auto-reply on for this platform."""
    now = now or clock.now()
    settings = get_social_settings(db)
    contact = db.get(Contact, msg.contact_id) if msg.contact_id else None
    base = dict(
        platform=platform,
        kind="dm_reply",
        auto=True,
        target_id=msg.external_id or str(msg.id),
        author=(msg.from_addr or "")[:120],
        incoming=msg.body,
    )
    if contact is None or contact.opted_out_at is not None:
        return log_action(db, **base, status="skipped", reason="opted_out")
    reason = block_reason(db, org, settings, platform, "dm_reply", now)
    if reason:
        return log_action(db, **base, status="skipped", reason=reason)
    try:
        text = suggest_reply(db, org, platform, msg.body, "dm")
    except Exception:  # noqa: BLE001 - AI down: log it, never crash the webhook
        return log_action(db, **base, status="failed", reason="ai_unavailable")
    try:
        out = reply(db, org, platform, contact, text, "auto", now)
    except SocialError as exc:
        return log_action(db, **base, text=text, status="failed", reason=exc.code)
    if out.status in ("blocked", "failed"):
        return log_action(db, **base, text=text, status="failed", reason=(out.error or out.status)[:64])
    return log_action(db, **base, text=text, status="sent")


# -------------------------------------------------------------------------------------- comments
def pick_rule(db: Session, platform: str, text: str) -> SocialCommentRule | None:
    rules = db.execute(
        select(SocialCommentRule)
        .where(SocialCommentRule.platform == platform, SocialCommentRule.enabled.is_(True))
        .order_by(SocialCommentRule.created_at)
    ).scalars()
    # Rules with keywords first (more specific), catch-all (no keywords) last.
    ordered = sorted(rules, key=lambda r: 0 if r.keywords else 1)
    return next((r for r in ordered if rule_matches(r, text)), None)


def handle_comment(db: Session, org: Org, platform: str, item: Incoming, now: datetime | None = None):
    """A new comment on the company's post: reply when a rule matches and every safety check passes."""
    now = now or clock.now()
    acc = get_account(db, platform)
    base = dict(
        platform=platform,
        kind="comment_reply",
        auto=True,
        target_id=item.id[:200],
        author=(item.author_handle or item.author_id)[:120],
        incoming=item.text,
    )
    if acc is not None and item.author_id and item.author_id == acc.external_id:
        return None  # our own reply coming back through the webhook
    if db.execute(
        select(SocialActionLog.id).where(
            SocialActionLog.target_id == item.id[:200],
            SocialActionLog.kind == "comment_reply",
            SocialActionLog.status.in_(("sent", "failed")),
        )
    ).first():
        return None
    rule = pick_rule(db, platform, item.text)
    if rule is None:
        return None  # nothing to do; unmatched comments are not logged (they would flood the log)
    settings = get_social_settings(db)
    reason = block_reason(db, org, settings, platform, "comment_reply", now, rule)
    if reason:
        return log_action(db, **base, rule_id=rule.id, status="skipped", reason=reason)
    if acc is None or acc.status != "connected":
        return log_action(db, **base, rule_id=rule.id, status="skipped", reason="not_connected")
    try:
        if rule.reply_mode == "ai":
            text = suggest_reply(db, org, platform, item.text, "comment")
        else:
            text = render_template(rule.template, item.author_handle)
    except Exception:  # noqa: BLE001
        return log_action(db, **base, rule_id=rule.id, status="failed", reason="ai_unavailable")
    if not text:
        return log_action(db, **base, rule_id=rule.id, status="skipped", reason="empty_template")
    try:
        get_client().reply_comment(platform, token_of(acc), item.id, text)
    except SocialError as exc:
        if exc.code == "reconnect_needed":
            acc.status, acc.last_error = "error", "reconnect_needed"
        return log_action(db, **base, rule_id=rule.id, text=text, status="failed", reason=exc.code)
    return log_action(db, **base, rule_id=rule.id, text=text, status="sent")


def render_template(template: str, handle: str) -> str:
    name = f"@{handle}" if handle else ""
    out = (template or "").replace("{name}", name).replace("{اسم}", name)
    return re.sub(r"\s+", " ", out).strip()[:REPLY_MAX]


# ------------------------------------------------------------------------------------------ poll
def _max_id(a, b) -> str:
    """X ids are numbers as text: compare them as numbers."""
    nums = [int(x) for x in (a, b) if str(x or "").isdigit()]
    return str(max(nums)) if nums else str(b or a or "")


POLL_MIN_SECONDS = 90  # X read limits are tight: never poll more often than this


def poll(db: Session, org: Org, platform: str, now: datetime | None = None) -> dict:
    """Read new DMs and comments for platforms without push (X). Returns counts."""
    now = now or clock.now()
    acc = get_account(db, platform)
    if acc is None or acc.status != "connected":
        return {"dms": 0, "comments": 0, "skipped": "not_connected"}
    meta = dict(acc.meta or {})
    last = meta.get("last_poll_at")
    if last and (now - datetime.fromisoformat(last)).total_seconds() < POLL_MIN_SECONDS:
        return {"dms": 0, "comments": 0, "skipped": "too_soon"}
    items = get_client().poll(platform, token_of(acc), acc.external_id, meta.get("since") or {})
    dms = comments = 0
    since = dict(meta.get("since") or {})
    for it in items:
        if it.kind == "dm":
            msg = store_dm(db, org, platform, it, now)
            if msg is not None:
                dms += 1
                auto_reply_dm(db, org, platform, msg, now)
            since["dm"] = _max_id(since.get("dm"), it.id)
        else:
            comments += 1
            handle_comment(db, org, platform, it, now)
            since["mention"] = _max_id(since.get("mention"), it.id)
    meta.update(last_poll_at=now.isoformat(), since=since)
    acc.meta = meta
    db.flush()
    return {"dms": dms, "comments": comments}


# ------------------------------------------------------------------------------- whatsapp hook
def on_whatsapp_inbound(db: Session, org: Org, msg: Message, now: datetime | None = None) -> None:
    """Called for every inbound WhatsApp message (Cloud API or QR). Only acts when switched on."""
    settings = db.execute(select(SocialSettings)).scalar_one_or_none()
    if settings is None or not (settings.dm_auto_reply or {}).get("whatsapp"):
        return
    if not (msg.body or "").strip():
        return
    auto_reply_dm(db, org, "whatsapp", msg, now)
