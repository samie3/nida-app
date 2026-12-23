"""Per-company settings rows that are created on first use.

Two requests can open a page at the same time (a page and its panel both read the settings, or two tabs).
Both then see "no row yet" and both insert; the second insert hits the one-row-per-company constraint and
used to fail with a 500. `save_first` inserts inside a savepoint and, if another request won, returns that
request's row instead.
"""

from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

T = TypeVar("T")


def save_first(db: Session, row: T) -> T:
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
        return row
    except IntegrityError:
        existing = db.execute(select(type(row))).scalar_one_or_none()
        if existing is None:
            raise
        return existing
