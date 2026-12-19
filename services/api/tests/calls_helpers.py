"""Shared builders for Phase 2 tests (lines, campaigns, contacts) and a fake voice-worker dispatcher."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app import clock
from app.calls.dispatch import DispatchError, set_dispatcher
from app.db import SessionLocal
from app.models import Campaign, CampaignLead, Consent, Contact, SimLine
from app.tenancy import scope_session

RIYADH = ZoneInfo("Asia/Riyadh")
INTERNAL = {"X-Internal-Token": "test-internal-token"}


def local(y, mo, d, h, mi=0) -> datetime:
    """A Riyadh wall-clock time as an aware UTC datetime."""
    return datetime(y, mo, d, h, mi, tzinfo=RIYADH).astimezone(UTC)


# Wednesday 9 Dec 2026, Jeddah: Dhuhr 12:17, Asr 15:20, Maghrib 17:41, Isha 19:11.
OPEN = local(2026, 12, 9, 10, 30)
ASR = local(2026, 12, 9, 15, 25)
LATE = local(2026, 12, 9, 22, 30)


class FakeDispatcher:
    def __init__(self, fail: bool = False):
        self.originated: list[dict] = []
        self.hung_up: list[str] = []
        self.stopped: list[str] = []
        self.fail = fail

    def originate(self, payload: dict) -> None:
        if self.fail:
            raise DispatchError("down")
        self.originated.append(payload)

    def hangup(self, call_id: str, reason: str = "stopped") -> None:
        self.hung_up.append(call_id)

    def stop_all(self, org_id: str) -> None:
        self.stopped.append(org_id)


@pytest.fixture
def internal_token(monkeypatch):
    """Switch the internal API on for one test (no default token is set for the whole suite)."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "internal_api_token", INTERNAL["X-Internal-Token"])


@pytest.fixture
def dispatcher():
    d = FakeDispatcher()
    set_dispatcher(d)
    yield d
    set_dispatcher(None)


@pytest.fixture
def at(monkeypatch):
    """`at(dt)` freezes app time at dt."""

    def set_time(dt: datetime):
        monkeypatch.setattr(clock, "now", lambda: dt)

    set_time(OPEN)
    return set_time


def scoped(org_id):
    return scope_session(SessionLocal(), org_id)


def add_line(org_id, device="quectel0", status="online", daily_cap=40, rest=0, box="main", **kw) -> str:
    with scoped(org_id) as db:
        line = SimLine(
            name=device, box=box, device=device, status=status, daily_cap=daily_cap, rest_seconds=rest, **kw
        )
        db.add(line)
        db.commit()
        return str(line.id)


def add_contacts(org_id, n, consent=True, prefix="+96650000") -> list[str]:
    ids = []
    with scoped(org_id) as db:
        for i in range(n):
            c = Contact(full_name=f"Lead {i}", phone=f"{prefix}{i:04d}")
            db.add(c)
            db.flush()
            if consent:
                db.add(Consent(contact_id=c.id, channel="call", status="granted", proof="web form"))
            ids.append(str(c.id))
        db.commit()
    return ids


def add_campaign(org_id, contact_ids, status="running", purpose="promo", **kw) -> str:
    with scoped(org_id) as db:
        camp = Campaign(
            name="Test", status=status, purpose=purpose, window_start="09:00", window_end="22:00", **kw
        )
        db.add(camp)
        db.flush()
        for cid in contact_ids:
            db.add(CampaignLead(campaign_id=camp.id, contact_id=cid))
        db.commit()
        return str(camp.id)
