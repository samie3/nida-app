"""Compliance engine: the single place that decides whether a call may happen.

Enforced on the server, before every dial (dialer tick) and again right before the
voice-worker dials (`/internal/calls/{id}/context`). Rules (docs/COMPLIANCE.md):

* Stop All switch (org-wide pause).
* Allowed hours and days (default 09:00-22:00 Asia/Riyadh, every day; editable per org).
* Prayer-time pause around each adhan, longer for Friday Jumu'ah (feature flag `prayer_time_pause`).
* Do-Not-Call list: honored immediately.
* Promotional campaigns need provable consent (latest consent for calls must be "granted").
  A callback the customer asked for is allowed without separate promo consent (the request is the consent).
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.compliance.prayer import prayer_times
from app.models import (
    Callback,
    CampaignLead,
    ComplianceSettings,
    Consent,
    Contact,
    ContactEvent,
    DncEntry,
    FeatureFlag,
    Org,
)
from app.singleton import save_first

RECOMMENDED_START = "09:00"
RECOMMENDED_END = "22:00"
# Do not start a new call this close to the end of the allowed window.
END_BUFFER = timedelta(minutes=5)


@dataclass
class Decision:
    allowed: bool
    reason: str = "ok"  # ok | stopped | outside_hours | day_off | prayer | dnc | no_consent | no_phone
    until: datetime | None = None  # when the block ends (time rules only)
    detail: dict = field(default_factory=dict)


def parse_hhmm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def get_settings(db: Session) -> ComplianceSettings:
    """The org's call rules (created with defaults on first use). `db` must be tenant-scoped."""
    row = db.execute(select(ComplianceSettings)).scalar_one_or_none()
    if row is None:
        row = ComplianceSettings()
        from app.models import Org
        from app.privacy import new_settings_defaults
        from app.tenancy import current_org

        org_id = current_org(db)
        new_settings_defaults(row, db.get(Org, org_id) if org_id else None)  # clinics: sensitive mode
        row = save_first(db, row)
    return row


def flag(db: Session, key: str, default: bool) -> bool:
    row = db.execute(select(FeatureFlag).where(FeatureFlag.key == key)).scalar_one_or_none()
    return default if row is None else row.enabled


@dataclass
class Rules:
    """Plain snapshot of the time rules, so checks are pure functions (easy to test)."""

    tz: ZoneInfo
    start: time
    end: time
    days: list[int]
    prayer_pause: bool
    latitude: float
    longitude: float
    before: int
    after: int
    jumuah_before: int
    jumuah_after: int
    ramadan: bool
    stopped: bool = False

    @classmethod
    def load(cls, db: Session, org: Org) -> "Rules":
        s = get_settings(db)
        return cls(
            tz=ZoneInfo(org.timezone or "Asia/Riyadh"),
            start=parse_hhmm(s.allowed_start),
            end=parse_hhmm(s.allowed_end),
            days=list(s.allowed_days or []),
            prayer_pause=flag(db, "prayer_time_pause", True),
            latitude=s.latitude,
            longitude=s.longitude,
            before=s.pause_before_min,
            after=s.pause_after_min,
            jumuah_before=s.jumuah_before_min,
            jumuah_after=s.jumuah_after_min,
            ramadan=s.ramadan_mode,
            stopped=s.calls_paused,
        )

    # ---- prayer windows ----
    def prayer_windows(self, day: date) -> list[tuple[str, datetime, datetime]]:
        times = prayer_times(day, self.latitude, self.longitude, self.tz, ramadan=self.ramadan)
        out = []
        for name, at in times.items():
            before, after = self.before, self.after
            if name == "dhuhr" and day.weekday() == 4:  # Friday: Jumu'ah
                name, before, after = "jumuah", self.jumuah_before, self.jumuah_after
            out.append((name, at - timedelta(minutes=before), at + timedelta(minutes=after)))
        return out


def check_time(
    rules: Rules, now: datetime, *, window: tuple[time, time] | None = None, days=None
) -> Decision:
    """May a new call start at `now`? `window`/`days` narrow the org rules (a campaign's own schedule)."""
    if rules.stopped:
        return Decision(False, "stopped")
    local = now.astimezone(rules.tz)
    start, end = rules.start, rules.end
    if window:
        start, end = max(start, window[0]), min(end, window[1])
    allowed_days = set(rules.days)
    if days is not None:
        allowed_days &= set(days)
    if not allowed_days:
        return Decision(False, "day_off")

    day_start = datetime.combine(local.date(), start, rules.tz)
    day_end = datetime.combine(local.date(), end, rules.tz) - END_BUFFER
    if local.weekday() not in allowed_days:
        return Decision(False, "day_off", until=_next_day_start(rules, local, start, allowed_days))
    if local < day_start:
        return Decision(False, "outside_hours", until=day_start)
    if local >= day_end:
        return Decision(False, "outside_hours", until=_next_day_start(rules, local, start, allowed_days))
    if rules.prayer_pause:
        for name, w_start, w_end in rules.prayer_windows(local.date()):
            if w_start <= local < w_end:
                return Decision(False, "prayer", until=w_end, detail={"prayer": name})
    return Decision(True)


def _next_day_start(rules: Rules, local: datetime, start: time, days: set[int]) -> datetime:
    d = local.date()
    for _ in range(8):
        d = d + timedelta(days=1)
        if d.weekday() in days:
            return datetime.combine(d, start, rules.tz)
    return datetime.combine(local.date() + timedelta(days=1), start, rules.tz)


def next_allowed(rules: Rules, after: datetime, **narrow) -> datetime | None:
    """The first moment >= `after` when a call may start (ignores Stop All). None if never in 30 days."""
    probe = Rules(**{**rules.__dict__, "stopped": False})
    at = after
    for _ in range(200):
        d = check_time(probe, at, **narrow)
        if d.allowed:
            return at
        if d.until is None or d.until <= at:
            return None
        at = d.until
        if at - after > timedelta(days=30):
            return None
    return None


# ---------------- contact rules ----------------
def on_dnc(db: Session, phone: str | None) -> bool:
    if not phone:
        return False
    return db.execute(select(DncEntry.id).where(DncEntry.phone == phone)).first() is not None


def has_call_consent(db: Session, contact_id: uuid.UUID) -> bool:
    """Latest consent covering calls decides (a later "revoked" cancels an earlier "granted")."""
    latest = db.execute(
        select(Consent.status)
        .where(Consent.contact_id == contact_id, Consent.channel.in_(("all", "call")))
        .order_by(Consent.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return latest == "granted"


def check_contact(
    db: Session, contact: Contact, *, purpose: str, requested_callback: bool = False
) -> Decision:
    if not contact.phone:
        return Decision(False, "no_phone")
    if on_dnc(db, contact.phone):
        return Decision(False, "dnc")
    if purpose == "promo" and not requested_callback and not has_call_consent(db, contact.id):
        return Decision(False, "no_consent")
    return Decision(True)


def apply_opt_out(db: Session, phone: str, *, source: str, reason: str = "", by: str = "system") -> DncEntry:
    """Customer said "don't call me": add to DNC now and cancel everything queued for them."""
    entry = db.execute(select(DncEntry).where(DncEntry.phone == phone)).scalar_one_or_none()
    if entry is None:
        entry = DncEntry(phone=phone, reason=reason[:200], source=source)
        db.add(entry)
    contact = db.execute(select(Contact).where(Contact.phone == phone)).scalar_one_or_none()
    if contact is not None:
        cancel_pending_for_contact(db, contact.id, "dnc")
        db.add(
            ContactEvent(
                contact_id=contact.id, kind="dnc_added", title=source, body=reason[:2000], meta={"by": by}
            )
        )
    db.flush()
    return entry


def cancel_pending_for_contact(db: Session, contact_id: uuid.UUID, reason: str) -> None:
    db.execute(
        update(CampaignLead)
        .where(CampaignLead.contact_id == contact_id, CampaignLead.status.in_(("pending", "callback")))
        .values(status="blocked", block_reason=reason)
    )
    db.execute(
        update(Callback)
        .where(Callback.contact_id == contact_id, Callback.status == "pending")
        .values(status="canceled", note=reason)
    )


def agent_flags(db: Session, org: Org, *, company: str, reason: str) -> dict:
    """What the AI agent must say/do on this call. Passed to the voice-worker with the call."""
    s = get_settings(db)
    return {
        "ai_disclosure": flag(db, "ai_disclosure", True),
        "state_company_and_reason": True,  # always on (CST)
        "company_name": company or org.name,
        "call_reason": reason,
        "recording_notice": s.recording_enabled and flag(db, "recording_notice", True),
        "recording_enabled": s.recording_enabled,
        "dialect_mirror": flag(db, "dialect_mirror", False),
        "honor_opt_out": True,
    }
