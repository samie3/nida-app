"""Phase 4 smart upgrades. One module per feature; `context.py` joins them for a live call."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SmartSettings
from app.singleton import save_first


def get_smart(db: Session) -> SmartSettings:
    """The org's smart settings row (created with safe defaults on first use)."""
    row = db.execute(select(SmartSettings)).scalar_one_or_none()
    if row is None:
        row = SmartSettings()
        row = save_first(db, row)
    return row
