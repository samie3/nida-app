"""Automations ("when -> then" rules), tasks and in-app notifications."""

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app import clock
from app.audit import audit
from app.automations.engine import (
    ACTIONS,
    OPS,
    TRIGGERS,
    clean_actions,
    matches,
    trigger_config_error,
    validate,
)
from app.deps import CanAdmin, CanEdit, CanView, TenantContext
from app.models import Automation, AutomationRun, Contact, Notification, NotificationRead, Task
from app.text import Text

router = APIRouter(tags=["automations"])


class AutomationIn(BaseModel):
    name: Text = Field(min_length=1, max_length=200)
    enabled: bool = True
    trigger: str
    trigger_config: dict = Field(default_factory=dict)
    conditions: list[dict] = Field(default_factory=list, max_length=20)
    actions: list[dict] = Field(default_factory=list, max_length=10)
    respect_hours: bool = True


class AutomationPatch(BaseModel):
    name: Text | None = Field(None, min_length=1, max_length=200)
    enabled: bool | None = None
    trigger: str | None = None
    trigger_config: dict | None = None
    conditions: list[dict] | None = Field(None, max_length=20)
    actions: list[dict] | None = Field(None, max_length=10)
    respect_hours: bool | None = None


class AutomationOut(AutomationIn):
    model_config = {"from_attributes": True}
    id: uuid.UUID
    run_count: int
    last_run_at: datetime | None
    created_at: datetime


def _check(trigger: str, actions: list, conditions: list, trigger_config: dict | None = None) -> None:
    err = validate(trigger, actions, conditions) or trigger_config_error(trigger, trigger_config)
    if err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, err)


@router.get("/automations/meta")
def automations_meta(ctx: TenantContext = CanView) -> dict:  # noqa: ARG001
    return {"triggers": list(TRIGGERS), "actions": list(ACTIONS), "ops": list(OPS)}


@router.get("/automations", response_model=list[AutomationOut])
def list_automations(ctx: TenantContext = CanView):
    return ctx.db.execute(select(Automation).order_by(Automation.created_at)).scalars().all()


@router.post("/automations", response_model=AutomationOut, status_code=201)
def create_automation(body: AutomationIn, ctx: TenantContext = CanAdmin):
    body.actions = clean_actions(body.actions)
    _check(body.trigger, body.actions, body.conditions, body.trigger_config)
    a = Automation(**body.model_dump())
    ctx.db.add(a)
    ctx.db.flush()
    audit(ctx.db, ctx, "automation.created", "automation", a.id, trigger=a.trigger)
    ctx.db.commit()
    ctx.db.refresh(a)
    return a


def _get(ctx: TenantContext, auto_id: uuid.UUID) -> Automation:
    a = ctx.db.get(Automation, auto_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return a


@router.get("/automations/{auto_id}", response_model=AutomationOut)
def get_automation(auto_id: uuid.UUID, ctx: TenantContext = CanView):
    return _get(ctx, auto_id)


@router.patch("/automations/{auto_id}", response_model=AutomationOut)
def update_automation(auto_id: uuid.UUID, body: AutomationPatch, ctx: TenantContext = CanAdmin):
    a = _get(ctx, auto_id)
    if body.actions is not None:
        body.actions = clean_actions(body.actions)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(a, k, v)
    _check(a.trigger, a.actions, a.conditions, a.trigger_config)
    audit(ctx.db, ctx, "automation.updated", "automation", a.id, fields=sorted(body.model_fields_set))
    ctx.db.commit()
    ctx.db.refresh(a)
    return a


@router.delete("/automations/{auto_id}", status_code=204)
def delete_automation(auto_id: uuid.UUID, ctx: TenantContext = CanAdmin):
    a = _get(ctx, auto_id)
    ctx.db.delete(a)
    audit(ctx.db, ctx, "automation.deleted", "automation", auto_id)
    ctx.db.commit()
    return Response(status_code=204)


@router.get("/automations/{auto_id}/runs")
def automation_runs(
    auto_id: uuid.UUID, ctx: TenantContext = CanView, limit: int = Query(50, ge=1, le=200)
) -> list[dict]:
    _get(ctx, auto_id)
    rows = ctx.db.execute(
        select(AutomationRun, Contact.full_name, Contact.phone)
        .outerjoin(Contact, Contact.id == AutomationRun.contact_id)
        .where(AutomationRun.automation_id == auto_id)
        .order_by(AutomationRun.created_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": str(r.id),
            "contact_id": str(r.contact_id) if r.contact_id else None,
            "contact_name": name or phone or "",
            "status": r.status,
            "step": r.step,
            "next_run_at": r.next_run_at.isoformat() if r.next_run_at else None,
            "log": r.log or [],
            "error": r.error,
            "created_at": r.created_at.isoformat(),
        }
        for r, name, phone in rows
    ]


class TestIn(BaseModel):
    contact_id: uuid.UUID
    event: dict = Field(default_factory=dict)


@router.post("/automations/{auto_id}/test")
def test_automation(auto_id: uuid.UUID, body: TestIn, ctx: TenantContext = CanView) -> dict:
    """Dry run: would this contact + event start the automation? Nothing is sent."""
    a = _get(ctx, auto_id)
    c = ctx.db.get(Contact, body.contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return {"matches": matches(ctx.db, a, c, body.event), "steps": len(a.actions or [])}


@router.post("/automations/{auto_id}/runs/{run_id}/cancel", status_code=204)
def cancel_run(auto_id: uuid.UUID, run_id: uuid.UUID, ctx: TenantContext = CanEdit):
    run = ctx.db.get(AutomationRun, run_id)
    if run is None or run.automation_id != auto_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if run.status == "waiting":
        run.status, run.error = "canceled", f"canceled by {ctx.user.email}"[:200]
        ctx.db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- tasks
class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    body: str = Field("", max_length=5000)
    contact_id: uuid.UUID | None = None
    assignee_user_id: uuid.UUID | None = None
    due_at: datetime | None = None


class TaskOut(TaskIn):
    model_config = {"from_attributes": True}
    id: uuid.UUID
    status: str
    source: str
    created_at: datetime


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(
    ctx: TenantContext = CanView,
    status_: str = Query("open", alias="status", pattern="^(open|done|all)$"),
    contact_id: uuid.UUID | None = None,
    mine: bool = False,
):
    q = select(Task).order_by(Task.due_at.is_(None), Task.due_at, Task.created_at.desc()).limit(200)
    if status_ != "all":
        q = q.where(Task.status == status_)
    if contact_id:
        q = q.where(Task.contact_id == contact_id)
    if mine:
        q = q.where(or_(Task.assignee_user_id == ctx.user.id, Task.assignee_user_id.is_(None)))
    return ctx.db.execute(q).scalars().all()


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(body: TaskIn, ctx: TenantContext = CanEdit):
    if body.contact_id and ctx.db.get(Contact, body.contact_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_reference")
    t = Task(**body.model_dump(), source="manual")
    ctx.db.add(t)
    ctx.db.commit()
    ctx.db.refresh(t)
    return t


class TaskPatch(BaseModel):
    status: str | None = Field(None, pattern="^(open|done)$")
    title: str | None = Field(None, min_length=1, max_length=300)
    due_at: datetime | None = None


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: uuid.UUID, body: TaskPatch, ctx: TenantContext = CanEdit):
    t = ctx.db.get(Task, task_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(t, k, v)
    ctx.db.commit()
    ctx.db.refresh(t)
    return t


# ---------------------------------------------------------------- notifications
def _mine(ctx: TenantContext):
    return or_(Notification.user_id == ctx.user.id, Notification.user_id.is_(None))


def _read_ids(ctx: TenantContext):
    return select(NotificationRead.notification_id).where(NotificationRead.user_id == ctx.user.id)


@router.get("/notifications")
def list_notifications(ctx: TenantContext = CanView) -> dict:
    """The bell: this user's own notices plus company-wide ones. "Read" is per user."""
    rows = (
        ctx.db.execute(
            select(Notification).where(_mine(ctx)).order_by(Notification.created_at.desc()).limit(50)
        )
        .scalars()
        .all()
    )
    seen = set(ctx.db.execute(_read_ids(ctx)).scalars())
    unread = ctx.db.execute(
        select(func.count())
        .select_from(Notification)
        .where(_mine(ctx), Notification.id.not_in(_read_ids(ctx)))
    ).scalar_one()
    return {
        "unread": unread,
        "items": [
            {
                "id": str(n.id),
                "title": n.title,
                "body": n.body,
                "link": n.link,
                "read": n.id in seen,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ],
    }


@router.post("/notifications/read", status_code=204)
def read_notifications(ctx: TenantContext = CanView):
    """Mark everything this user can see as read, for this user only."""
    now = clock.now()
    ids = ctx.db.execute(
        select(Notification.id).where(_mine(ctx), Notification.id.not_in(_read_ids(ctx)))
    ).scalars()
    for nid in ids:
        ctx.db.add(NotificationRead(notification_id=nid, user_id=ctx.user.id, read_at=now))
    ctx.db.commit()
    return Response(status_code=204)
