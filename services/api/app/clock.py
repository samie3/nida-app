"""One place for "now", so tests can move time (allowed hours, prayer windows, callbacks)."""

from datetime import UTC, datetime


def now() -> datetime:
    return datetime.now(UTC)
