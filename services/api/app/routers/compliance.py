"""Call rules per org: allowed hours, prayer pause (with today's times), recording, Stop All state."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator

from app import clock
from app.audit import audit
from app.calls.dialer import org_status
from app.compliance.engine import RECOMMENDED_END, RECOMMENDED_START, Rules, get_settings, parse_hhmm
from app.compliance.prayer import CITIES, prayer_times
from app.deps import CanAdmin, CanView, TenantContext
from app.schemas import ORM

router = APIRouter(prefix="/compliance", tags=["compliance"])
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class RulesOut(ORM):
    allowed_start: str
    allowed_end: str
    allowed_days: list[int]
    prayer_city: str
    latitude: float
    longitude: float
    pause_before_min: int
    pause_after_min: int
    jumuah_before_min: int
    jumuah_after_min: int
    ramadan_mode: bool
    recording_enabled: bool
    recording_retention_days: int
    recording_stereo: bool = False
    calls_paused: bool
    paused_at: datetime | None
    paused_by: str | None
    warnings: list[str] = []


class RulesPatch(BaseModel):
    allowed_start: str | None = Field(default=None, pattern=HHMM)
    allowed_end: str | None = Field(default=None, pattern=HHMM)
    allowed_days: list[int] | None = Field(default=None, max_length=7)
    prayer_city: str | None = Field(default=None, max_length=40)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    pause_before_min: int | None = Field(default=None, ge=0, le=60)
    pause_after_min: int | None = Field(default=None, ge=0, le=90)
    jumuah_before_min: int | None = Field(default=None, ge=0, le=120)
    jumuah_after_min: int | None = Field(default=None, ge=0, le=180)
    ramadan_mode: bool | None = None
    recording_enabled: bool | None = None
    recording_retention_days: int | None = Field(default=None, ge=1, le=3650)
    recording_stereo: bool | None = None

    @field_validator("allowed_days")
    @classmethod
    def _days(cls, v):
        if v is not None and any(d not in range(7) for d in v):
            raise ValueError("invalid_days")
        return sorted(set(v)) if v is not None else v

    @field_validator("prayer_city")
    @classmethod
    def _city(cls, v):
        if v is not None and v not in CITIES and v != "custom":
            raise ValueError("invalid_city")
        return v

    @model_validator(mode="after")
    def _order(self):
        if (
            self.allowed_start
            and self.allowed_end
            and parse_hhmm(self.allowed_start) >= parse_hhmm(self.allowed_end)
        ):
            raise ValueError("start_after_end")
        return self


def warnings_for(s) -> list[str]:
    """Editable, but outside the recommended 9am-10pm the dashboard shows a warning."""
    w = []
    if parse_hhmm(s.allowed_start) < parse_hhmm(RECOMMENDED_START):
        w.append("starts_before_recommended")
    if parse_hhmm(s.allowed_end) > parse_hhmm(RECOMMENDED_END):
        w.append("ends_after_recommended")
    if not s.recording_enabled:
        w.append("recording_off")
    return w


def _out(s) -> RulesOut:
    out = RulesOut.model_validate(s)
    out.warnings = warnings_for(s)
    return out


@router.get("/rules", response_model=RulesOut)
def get_rules(ctx: TenantContext = CanView):
    s = get_settings(ctx.db)
    ctx.db.commit()
    return _out(s)


@router.patch("/rules", response_model=RulesOut)
def patch_rules(body: RulesPatch, ctx: TenantContext = CanAdmin):
    s = get_settings(ctx.db)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("prayer_city") in CITIES:
        _, _, lat, lng = CITIES[changes["prayer_city"]]
        changes["latitude"], changes["longitude"] = lat, lng
    for k, v in changes.items():
        setattr(s, k, v)
    if parse_hhmm(s.allowed_start) >= parse_hhmm(s.allowed_end):
        ctx.db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start_after_end")
    audit(ctx.db, ctx, "compliance.updated", "compliance_settings", s.id, fields=sorted(changes))
    ctx.db.commit()
    return _out(s)


@router.get("/cities")
def cities() -> list[dict]:
    return [
        {"key": k, "ar": ar, "en": en, "lat": lat, "lng": lng} for k, (ar, en, lat, lng) in CITIES.items()
    ]


@router.get("/today")
def today(ctx: TenantContext = CanView) -> dict:
    """Today's prayer times + pause windows + whether calling is allowed right now (for the dashboard)."""
    now = clock.now()
    rules = Rules.load(ctx.db, ctx.org)
    local = now.astimezone(rules.tz)
    windows = rules.prayer_windows(local.date()) if rules.prayer_pause else []
    times = prayer_times(local.date(), rules.latitude, rules.longitude, rules.tz, ramadan=rules.ramadan)
    status_ = org_status(ctx.db, ctx.org, now)
    ctx.db.commit()
    return {
        "date": local.date().isoformat(),
        "timezone": str(rules.tz),
        "prayer_pause": rules.prayer_pause,
        "prayers": {k: v.isoformat() for k, v in times.items()},
        "pauses": [{"name": n, "start": a.isoformat(), "end": b.isoformat()} for n, a, b in windows],
        "allowed": {"start": rules.start.strftime("%H:%M"), "end": rules.end.strftime("%H:%M")},
        **{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in status_.items()},
    }
