"""Automatic tenant isolation.

A request session is created with `session.info["org_id"]` set (see `deps.get_tenant_db`).
Two SQLAlchemy hooks then enforce isolation for *every* ORM statement, so a
developer cannot forget an `org_id` filter:

1. `do_orm_execute`: every SELECT / UPDATE / DELETE touching an `OrgScoped` model
   gets `WHERE org_id = :current_org` added (also for relationship loads and `session.get`).
2. `before_flush`: new rows get the current `org_id`; writing a row whose `org_id`
   belongs to another org raises `TenantViolation`.

Raw SQL (`text()`) is NOT covered, so routers must use the ORM only.
"""

import uuid

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.models.base import OrgScoped

ORG_KEY = "org_id"


class TenantViolation(Exception):
    """Raised when code tries to write data that belongs to another org."""


def scope_session(session: Session, org_id: uuid.UUID) -> Session:
    session.info[ORG_KEY] = org_id
    return session


def current_org(session: Session) -> uuid.UUID | None:
    return session.info.get(ORG_KEY)


@event.listens_for(Session, "do_orm_execute")
def _add_org_filter(state: ORMExecuteState) -> None:
    org_id = state.session.info.get(ORG_KEY)
    if org_id is None:
        return  # unscoped session (login, platform console, CLI) - explicit filters required there
    if state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(
            with_loader_criteria(OrgScoped, lambda cls: cls.org_id == org_id, include_aliases=True)
        )


@event.listens_for(Session, "before_flush")
def _guard_writes(session: Session, flush_context, instances) -> None:  # noqa: ARG001
    org_id = session.info.get(ORG_KEY)
    if org_id is None:
        return
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if not isinstance(obj, OrgScoped):
            continue
        if obj in session.new and getattr(obj, "org_id", None) is None:
            obj.org_id = org_id
        if obj.org_id != org_id:
            raise TenantViolation(f"{type(obj).__name__} belongs to another organisation")
