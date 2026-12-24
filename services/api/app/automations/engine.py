"""Automations: simple "when -> then" rules, run by the jobs worker.

    trigger (+ trigger_config)  ->  conditions (all must match)  ->  actions, one after another

Triggers: call_outcome (outcomes: [...]), no_answer, callback_due (minutes_before), contact_created
(sources: [...]), tag_added (tag_id), message_received (channels: [...]), meeting_booked.
Conditions: {"field": "contact.city", "op": "eq|neq|contains|in|gte|lte|exists|not_exists", "value": ...}
  fields: contact.city/source/score/stage_id/full_name/email/phone, contact.tags (tag ids),
          event.<key> (e.g. event.outcome, event.channel).
Actions (each may have "delay_minutes" = wait before it):
  send_sms / send_whatsapp / send_email {template_id | body, subject}, send_whatsapp_voice {text},
  schedule_call {}, create_task {title, assignee_user_id?, due_minutes?}, move_stage {stage_id},
  add_tag {tag_id}, notify_user {user_id?, title, body}.

`emit()` creates one run per matching automation (deduplicated per event), `run_due()` executes due
steps. Message and call actions respect allowed hours + prayer pause when `respect_hours` is on:
the run waits until the next allowed minute. Opted-out contacts get no messages or calls.
"""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import clock
from app.compliance.engine import Rules, check_time, next_allowed, on_dnc
from app.models import (
    Automation,
    AutomationRun,
    Callback,
    Contact,
    ContactEvent,
    ContactTag,
    MessageTemplate,
    Notification,
    Org,
    PipelineStage,
    Tag,
    Task,
    User,
)

log = logging.getLogger("nida.automations")

TRIGGERS = (
    "call_outcome",
    "no_answer",
    "callback_due",
    "contact_created",
    "tag_added",
    "message_received",
    "meeting_booked",
)
ACTIONS = (
    "send_sms",
    "send_whatsapp",
    "send_email",
    "send_whatsapp_voice",
    "schedule_call",
    "create_task",
    "move_stage",
    "add_tag",
    "notify_user",
)
MESSAGE_ACTIONS = {
    "send_sms": "sms",
    "send_whatsapp": "whatsapp",
    "send_email": "email",
    "send_whatsapp_voice": "whatsapp",
}
OPS = ("eq", "neq", "contains", "in", "gte", "lte", "exists", "not_exists")
MAX_STEPS = 10


# --------------------------------------------------------------------------- matching
def _trigger_matches(a: Automation, data: dict) -> bool:
    cfg = a.trigger_config or {}
    if a.trigger == "call_outcome":
        outs = cfg.get("outcomes") or []
        return not outs or data.get("outcome") in outs
    if a.trigger == "contact_created":
        srcs = [s.lower() for s in cfg.get("sources") or []]
        return not srcs or any(s in (data.get("source") or "").lower() for s in srcs)
    if a.trigger == "tag_added":
        return not cfg.get("tag_id") or str(cfg.get("tag_id")) == str(data.get("tag_id"))
    if a.trigger == "message_received":
        chans = cfg.get("channels") or []
        return not chans or data.get("channel") in chans
    return True


def _field_value(db: Session, contact: Contact | None, data: dict, field: str):
    if field.startswith("event."):
        return data.get(field[6:])
    if contact is None:
        return None
    if field == "contact.tags":
        return [
            str(t)
            for t in db.execute(
                select(ContactTag.tag_id).where(ContactTag.contact_id == contact.id)
            ).scalars()
        ]
    attr = field.removeprefix("contact.")
    if attr not in ("city", "source", "score", "stage_id", "full_name", "email", "phone", "company_id"):
        return None
    v = getattr(contact, attr, None)
    return str(v) if isinstance(v, uuid.UUID) else v


def condition_ok(db: Session, contact: Contact | None, data: dict, cond: dict) -> bool:
    value = _field_value(db, contact, data, str(cond.get("field", "")))
    op, want = cond.get("op", "eq"), cond.get("value")
    if op == "exists":
        return value not in (None, "", [])
    if op == "not_exists":
        return value in (None, "", [])
    if isinstance(value, list):  # tags
        wants = want if isinstance(want, list) else [want]
        has = any(str(w) in value for w in wants)
        return has if op in ("eq", "in", "contains") else (not has if op == "neq" else False)
    if op in ("gte", "lte"):
        try:
            a, b = float(value), float(want)
        except (TypeError, ValueError):
            return False
        return a >= b if op == "gte" else a <= b
    sv = "" if value is None else str(value).lower()
    if op == "eq":
        return sv == str(want or "").lower()
    if op == "neq":
        return sv != str(want or "").lower()
    if op == "contains":
        return str(want or "").lower() in sv
    if op == "in":
        return sv in [str(w).lower() for w in (want if isinstance(want, list) else [want])]
    return False


def matches(db: Session, a: Automation, contact: Contact | None, data: dict) -> bool:
    return _trigger_matches(a, data) and all(condition_ok(db, contact, data, c) for c in a.conditions or [])


# --------------------------------------------------------------------------- emit
def has_automations(db: Session, trigger: str) -> bool:
    return (
        db.execute(
            select(Automation.id).where(Automation.enabled.is_(True), Automation.trigger == trigger).limit(1)
        ).first()
        is not None
    )


def emit(
    db: Session,
    org: Org | None,
    trigger: str,
    contact_id: uuid.UUID | None,
    data: dict | None = None,
    *,
    dedupe: str | None = None,
    now: datetime | None = None,
) -> int:
    """An event happened: start a run for every enabled automation that matches. Returns runs started."""
    now = now or clock.now()
    data = data or {}
    autos = list(
        db.execute(
            select(Automation).where(Automation.enabled.is_(True), Automation.trigger == trigger)
        ).scalars()
    )
    if not autos:
        return 0
    contact = db.get(Contact, contact_id) if contact_id else None
    started = 0
    for a in autos:
        if not a.actions or not matches(db, a, contact, data):
            continue
        key = (dedupe or f"{trigger}:{contact_id}:{now.isoformat()}")[:200]
        first_delay = int((a.actions[0] or {}).get("delay_minutes") or 0)
        run = AutomationRun(
            automation_id=a.id,
            contact_id=contact_id,
            dedupe_key=key,
            event={
                "trigger": trigger,
                **{k: v for k, v in data.items() if isinstance(v, str | int | float | bool)},
            },
            status="waiting",
            step=0,
            next_run_at=now + timedelta(minutes=max(0, first_delay)),
            log=[],
        )
        try:
            with db.begin_nested():
                db.add(run)
                db.flush()
        except IntegrityError:
            continue  # same event already started this automation
        a.run_count += 1
        a.last_run_at = now
        started += 1
    return started


def _minutes_before(a: Automation) -> int:
    """An old rule saved with an unreadable value counts as 0 (fire when due), never breaks the tick."""
    try:
        return max(0, min(1440, int((a.trigger_config or {}).get("minutes_before") or 0)))
    except (TypeError, ValueError):
        return 0


def emit_callbacks_due(db: Session, org: Org, now: datetime) -> int:
    """callback_due: fire `minutes_before` a promised callback (default: when it is due)."""
    autos = list(
        db.execute(
            select(Automation).where(Automation.enabled.is_(True), Automation.trigger == "callback_due")
        ).scalars()
    )
    if not autos:
        return 0
    lead = max(_minutes_before(a) for a in autos)
    cbs = db.execute(
        select(Callback).where(
            Callback.status == "pending",
            Callback.due_at <= now + timedelta(minutes=lead),
            Callback.due_at >= now - timedelta(hours=2),
        )
    ).scalars()
    n = 0
    for cb in cbs:
        n += emit(
            db,
            org,
            "callback_due",
            cb.contact_id,
            {"callback_id": str(cb.id), "due_at": cb.due_at.isoformat()},
            dedupe=f"callback:{cb.id}",
            now=now,
        )
    return n


# --------------------------------------------------------------------------- run
def run_due(db: Session, org: Org, now: datetime | None = None, limit: int = 200) -> dict:
    now = now or clock.now()
    runs = list(
        db.execute(
            select(AutomationRun)
            .where(AutomationRun.status == "waiting", AutomationRun.next_run_at <= now)
            .order_by(AutomationRun.next_run_at)
            .limit(limit)
        ).scalars()
    )
    rules = Rules.load(db, org) if runs else None
    done = steps = 0
    for run in runs:
        for _ in range(MAX_STEPS):  # run every step that is due now (delay 0 = straight after)
            if run.status != "waiting" or run.next_run_at is None or run.next_run_at > now:
                break
            _step(db, org, run, rules, now)
            steps += 1
        done += run.status == "done"
    db.flush()
    return {"runs": len(runs), "steps": steps, "finished": done}


def _log(run: AutomationRun, entry: dict) -> None:
    run.log = [*(run.log or []), entry][-50:]


def _step(db: Session, org: Org, run: AutomationRun, rules: Rules | None, now: datetime) -> None:
    auto = db.get(Automation, run.automation_id)
    if auto is None or not auto.enabled:
        run.status, run.error = "canceled", "automation_off"
        return
    actions = auto.actions or []
    if run.step >= len(actions):
        run.status = "done"
        return
    action = actions[run.step] or {}
    kind = action.get("type")
    contact = db.get(Contact, run.contact_id) if run.contact_id else None
    reaches_customer = kind in MESSAGE_ACTIONS or kind == "schedule_call"
    if reaches_customer and auto.respect_hours and rules is not None:
        decision = check_time(rules, now)
        if not decision.allowed:
            later = next_allowed(rules, now) if decision.reason != "stopped" else now + timedelta(minutes=15)
            run.next_run_at = later or now + timedelta(hours=1)
            _log(
                run,
                {
                    "at": now.isoformat(),
                    "step": run.step,
                    "action": kind,
                    "result": "waiting",
                    "reason": decision.reason,
                },
            )
            return
    try:
        result = _execute(db, org, run, auto, action, contact, now)
    except Exception as exc:  # noqa: BLE001 - one broken step must not stop the worker
        log.exception("automation %s step %s failed", auto.id, run.step)
        result = {"result": "error", "error": type(exc).__name__}
    _log(run, {"at": now.isoformat(), "step": run.step, "action": kind, **result})
    run.step += 1
    if run.step >= len(actions):
        run.status = "done"
        run.next_run_at = None
    else:
        delay = int((actions[run.step] or {}).get("delay_minutes") or 0)
        run.next_run_at = now + timedelta(minutes=max(0, delay))


def _execute(db, org, run, auto, action: dict, contact: Contact | None, now: datetime) -> dict:
    from app.messaging.service import SendRequest, send  # local: messaging imports this module

    kind = action.get("type")
    if kind in MESSAGE_ACTIONS:
        if contact is None:
            return {"result": "skipped", "reason": "no_contact"}
        channel = MESSAGE_ACTIONS[kind]
        tpl = None
        if action.get("template_id"):
            try:
                tpl = db.get(MessageTemplate, uuid.UUID(str(action["template_id"])))
            except ValueError:
                tpl = None
            if tpl is None:
                return {"result": "skipped", "reason": "template_missing"}
        audio, mime = None, "audio/mpeg"
        if kind == "send_whatsapp_voice":
            from app.messaging.voice_note import synthesize

            audio, mime = synthesize(db, org, contact, str(action.get("text") or ""))
            if audio is None:
                return {"result": "skipped", "reason": mime}
        msg = send(
            db,
            org,
            SendRequest(
                channel=channel,
                contact=contact,
                body=str(
                    action.get("body") or (action.get("text") if kind == "send_whatsapp_voice" else "") or ""
                ),
                subject=str(action.get("subject") or ""),
                template=tpl,
                purpose=str(action.get("purpose") or (tpl.purpose if tpl else "service")),
                sent_by="automation",
                respect_hours=False,  # the run already waited for allowed hours
                audio=audio,
                audio_mime=mime,
                automation_run_id=run.id,
                variables=run.event,
            ),
            now,
        )
        return {
            "result": msg.status,
            "message_id": str(msg.id),
            **({"reason": msg.error} if msg.error else {}),
        }
    if kind == "schedule_call":
        if contact is None or not contact.phone:
            return {"result": "skipped", "reason": "no_phone"}
        if contact.opted_out_at is not None or on_dnc(db, contact.phone):
            return {"result": "skipped", "reason": "opted_out"}
        cb = Callback(
            contact_id=contact.id,
            due_at=now,
            source="manual",
            requested_text="",
            note=f"automation: {auto.name}"[:500],
        )
        db.add(cb)
        db.flush()
        return {"result": "scheduled", "callback_id": str(cb.id)}
    if kind == "create_task":
        assignee = None
        if action.get("assignee_user_id"):
            try:
                user = db.get(User, uuid.UUID(str(action["assignee_user_id"])))
                assignee = user.id if user else None
            except ValueError:
                assignee = None
        due = action.get("due_minutes")
        task = Task(
            title=str(action.get("title") or auto.name)[:300],
            body=str(action.get("body") or "")[:5000],
            contact_id=contact.id if contact else None,
            assignee_user_id=assignee,
            due_at=now + timedelta(minutes=int(due)) if due not in (None, "") else None,
            source="automation",
        )
        db.add(task)
        db.flush()
        return {"result": "created", "task_id": str(task.id)}
    if kind == "move_stage":
        if contact is None:
            return {"result": "skipped", "reason": "no_contact"}
        try:
            stage = db.get(PipelineStage, uuid.UUID(str(action.get("stage_id"))))
        except ValueError:
            stage = None
        if stage is None:
            return {"result": "skipped", "reason": "stage_missing"}
        contact.stage_id = stage.id
        db.add(
            ContactEvent(
                contact_id=contact.id, kind="stage_changed", title=stage.name, meta={"by": "automation"}
            )
        )
        return {"result": "moved", "stage": stage.name}
    if kind == "add_tag":
        if contact is None:
            return {"result": "skipped", "reason": "no_contact"}
        try:
            tag = db.get(Tag, uuid.UUID(str(action.get("tag_id"))))
        except ValueError:
            tag = None
        if tag is None:
            return {"result": "skipped", "reason": "tag_missing"}
        exists = db.execute(
            select(ContactTag.id).where(ContactTag.contact_id == contact.id, ContactTag.tag_id == tag.id)
        ).first()
        if not exists:
            db.add(ContactTag(contact_id=contact.id, tag_id=tag.id))
        return {"result": "tagged", "tag": tag.name}
    if kind == "notify_user":
        user_id = None
        if action.get("user_id"):
            try:
                user_id = uuid.UUID(str(action["user_id"]))
            except ValueError:
                user_id = None
        name = contact.full_name or contact.phone or contact.email if contact else ""
        db.add(
            Notification(
                user_id=user_id,
                title=str(action.get("title") or auto.name)[:300],
                body=(str(action.get("body") or "") + (f"\n{name}" if name else "")).strip()[:2000],
                link=f"/leads/{contact.id}" if contact else "",
            )
        )
        return {"result": "notified"}
    return {"result": "skipped", "reason": "unknown_action"}


TEXT_FIELDS = ("title", "body", "subject", "text")


def clean_actions(actions: list) -> list:
    """Trim the text of each step; a text of only spaces counts as missing (falls back or is refused)."""
    out = []
    for a in actions:
        if isinstance(a, dict):
            a = dict(a)
            for k in TEXT_FIELDS:
                if isinstance(a.get(k), str):
                    a[k] = a[k].strip()
                    if not a[k]:
                        del a[k]
        out.append(a)
    return out


def trigger_config_error(trigger: str, cfg: dict | None) -> str | None:
    """callback_due's minutes_before: a whole number from 0 to 1440 (one day)."""
    if trigger == "callback_due" and cfg and cfg.get("minutes_before") not in (None, ""):
        v = cfg["minutes_before"]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 1440:
            return "minutes_before"
    return None


def validate(trigger: str, actions: list, conditions: list) -> str | None:
    """Return an error code, or None when the rule is valid."""
    if trigger not in TRIGGERS:
        return "invalid_trigger"
    if not actions:
        return "actions_required"
    if len(actions) > MAX_STEPS:
        return "too_many_actions"
    for a in actions:
        if not isinstance(a, dict) or a.get("type") not in ACTIONS:
            return "invalid_action"
        d = a.get("delay_minutes", 0)
        if not isinstance(d, int) or d < 0 or d > 60 * 24 * 90:
            return "invalid_delay"
        if a["type"] in ("send_sms", "send_whatsapp", "send_email") and not (
            a.get("template_id") or a.get("body")
        ):
            return "message_required"
        if a["type"] == "send_whatsapp_voice" and not a.get("text"):
            return "message_required"
    for c in conditions:
        if (
            not isinstance(c, dict)
            or c.get("op") not in OPS
            or not str(c.get("field", "")).startswith(("contact.", "event."))
        ):
            return "invalid_condition"
    return None
