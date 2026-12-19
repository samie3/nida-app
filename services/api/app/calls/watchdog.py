"""3.14 Self-healing watchdog for the phone system.

The jobs worker runs `POST /internal/watchdog/run` every minute. It first probes the voice-worker
(`GET /telephony/status`: is it up, can it reach the SIM Box over ARI, which calls are really live)
and passes the result in. For every company that has phone lines this module then checks:

* voice-worker down                      -> incident `voice_worker_down`
* voice-worker can't reach Asterisk/ARI  -> incident `simbox_unreachable`
* a SIM Box stopped sending its 30-second report (health reporter)  -> `simbox_silent` (per box)
* a modem is offline / not registered on the network / VoLTE off   -> `line_down` (per line);
  the watchdog asks the SIM Box to restart that modem's channel (`quectel restart now <dev>`), and
  on the next attempt to reset (reboot) the modem, at most `MAX_RESTARTS` times, `RESTART_EVERY` apart
* stuck calls: still "live" in the database but not on the voice-worker, or past every time limit
  -> marked finished (`watchdog_stuck`), their channel hung up through the voice-worker (ARI),
  incident `stuck_calls`

Alerts: one per incident (in-app + WhatsApp/email when set), never repeated while it stays open.
An incident is resolved once its check has passed for `QUIET` (30 min for stuck calls), with a quiet
in-app "back to normal" note. So a flapping modem or a stream of stuck calls is one alert, not fifty.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import clock
from app.calls.dispatch import DispatchError, get_dispatcher
from app.calls.lifecycle import finish_call
from app.config import get_settings
from app.db import SessionLocal
from app.models import ACTIVE_CALL_STATUSES, Call, Org, SimLine, WatchdogIncident
from app.tenancy import scope_session

log = logging.getLogger("nida.watchdog")

LOCK_KEY = 774202
WATCHED = ("voice_worker_down", "simbox_unreachable", "simbox_silent", "line_down", "stuck_calls")
SILENT_AFTER = timedelta(minutes=3)  # the SIM Box reports every 30 s
LIVE_GRACE = timedelta(minutes=2)  # a call the voice-worker doesn't know about for this long is stuck
RESTART_EVERY = timedelta(minutes=10)
MAX_RESTARTS = 3
QUIET = {"stuck_calls": timedelta(minutes=30)}
DEFAULT_QUIET = timedelta(minutes=10)


# ---------------------------------------------------------------- SIM Box control (modem restart)
class SimboxControl:
    """Asks a SIM Box to restart one modem through its gateway (services/simbox/sms_gateway.py,
    POST /modem/restart). mode = "restart" (chan_quectel channel restart) or "reset" (modem reboot)."""

    def restart(self, line: SimLine, mode: str) -> tuple[bool, str]:
        s = get_settings()
        url = s.simbox_sms_url.replace("{box}", line.box).rstrip("/") + "/modem/restart"
        try:
            r = httpx.post(
                url,
                json={"device": line.device, "mode": mode},
                headers={"X-Internal-Token": s.internal_api_token},
                timeout=15,
            )
        except httpx.HTTPError as exc:
            return False, f"sim box unreachable: {type(exc).__name__}"
        if r.status_code >= 400:
            return False, f"sim box said {r.status_code}: {r.text[:200]}"
        return True, (r.json() if r.content else {}).get("detail", "ok")[:200]


_control: SimboxControl | None = None


def get_control():
    return _control or SimboxControl()


def set_control(c) -> None:
    """Tests replace the SIM Box control here."""
    global _control
    _control = c


# ---------------------------------------------------------------- incidents
def open_incident(
    db: Session, kind: str, target: str, now: datetime, *, title: str = "", detail: str = ""
) -> tuple[WatchdogIncident, bool]:
    """The open incident for (kind, target), created if needed. Returns (incident, is_new)."""
    row = db.execute(
        select(WatchdogIncident).where(
            WatchdogIncident.kind == kind,
            WatchdogIncident.target == target,
            WatchdogIncident.status == "open",
        )
    ).scalar_one_or_none()
    if row is not None:
        row.last_bad_at = now
        row.count = (row.count or 0) + 1
        if detail:
            row.detail = detail[:2000]
        return row, False
    row = WatchdogIncident(
        kind=kind,
        target=target[:120],
        title=title[:300],
        status="open",
        opened_at=now,
        last_bad_at=now,
        count=1,
        actions=[],
        detail=detail[:2000],
    )
    db.add(row)
    db.flush()
    return row, True


def resolve_incident(
    db: Session, org: Org, kind: str, target: str, now: datetime, *, notify: bool = True
) -> bool:
    row = db.execute(
        select(WatchdogIncident).where(
            WatchdogIncident.kind == kind,
            WatchdogIncident.target == target,
            WatchdogIncident.status == "open",
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    _close(db, org, row, now, notify)
    return True


def _close(db: Session, org: Org, row: WatchdogIncident, now: datetime, notify: bool) -> None:
    from app.calls.alerts import alert_owner, text_for

    row.status, row.resolved_at = "resolved", now
    if notify and row.alerted_at is not None:
        title, body = text_for(org, "resolved", title=row.title)
        alert_owner(db, org, now, title, body, outside=False)


def _add_action(row: WatchdogIncident, now: datetime, action: str, ok: bool, detail: str = "") -> None:
    row.actions = [
        *(row.actions or []),
        {"at": now.isoformat(), "action": action, "ok": ok, "detail": detail},
    ][-20:]


# ---------------------------------------------------------------- the run
@dataclass
class Finding:
    kind: str
    target: str
    values: dict = field(default_factory=dict)
    line: SimLine | None = None


@dataclass
class OrgReport:
    org_id: str
    opened: list[str] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)
    alerts: int = 0
    stuck_ended: int = 0
    restarts: int = 0


def run(probe: dict | None, now: datetime | None = None, dispatcher=None, control=None) -> dict:
    """One watchdog pass over every active company with phone lines."""
    now = now or clock.now()
    reports: list[OrgReport] = []
    with SessionLocal() as lock_db:
        if not lock_db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar_one():
            return {"skipped": "already_running"}
        try:
            org_ids = list(
                lock_db.execute(
                    select(Org.id)
                    .where(Org.is_active.is_(True))
                    .where(
                        select(SimLine.id).where(SimLine.org_id == Org.id, SimLine.enabled.is_(True)).exists()
                    )
                ).scalars()
            )
            for org_id in org_ids:
                with scope_session(SessionLocal(), org_id) as db:
                    try:
                        reports.append(org_run(db, db.get(Org, org_id), probe, now, dispatcher, control))
                        db.commit()
                    except Exception:  # noqa: BLE001 - one company's problem must not stop the others
                        db.rollback()
                        log.exception("watchdog failed for org %s", org_id)
        finally:
            lock_db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
    return {
        "orgs": len(reports),
        "opened": sum(len(r.opened) for r in reports),
        "resolved": sum(len(r.resolved) for r in reports),
        "alerts": sum(r.alerts for r in reports),
        "stuck_ended": sum(r.stuck_ended for r in reports),
        "restarts": sum(r.restarts for r in reports),
        "voice_worker_ok": None if probe is None else bool(probe.get("ok")),
    }


def org_run(
    db: Session, org: Org, probe: dict | None, now: datetime, dispatcher=None, control=None
) -> OrgReport:
    from app.calls.alerts import alert_owner, get_phone_settings, text_for

    rep = OrgReport(org_id=str(org.id))
    settings = get_phone_settings(db)
    findings = _check(db, probe, now)
    findings += _stuck_calls(db, probe, now, dispatcher or get_dispatcher(), rep)
    seen: set[tuple[str, str]] = set()
    for f in findings:
        seen.add((f.kind, f.target))
        title, body = text_for(org, f.kind, **f.values)
        row, new = open_incident(db, f.kind, f.target, now, title=title, detail=body)
        if new:
            rep.opened.append(f.kind)
            if settings.watchdog_alerts:
                alert_owner(db, org, now, title, body)
                row.alerted_at = now
                rep.alerts += 1
        if f.kind == "stuck_calls":
            _add_action(row, now, "finish", True, f"{f.values.get('n')} call(s)")
        if f.kind == "line_down" and f.line is not None:
            rep.restarts += _self_heal(row, f.line, now, control or get_control())
    for row in db.execute(
        select(WatchdogIncident).where(WatchdogIncident.status == "open", WatchdogIncident.kind.in_(WATCHED))
    ).scalars():
        if (row.kind, row.target) in seen:
            continue
        if now - row.last_bad_at >= QUIET.get(row.kind, DEFAULT_QUIET):
            _close(db, org, row, now, notify=True)
            rep.resolved.append(row.kind)
    db.flush()
    return rep


def _check(db: Session, probe: dict | None, now: datetime) -> list[Finding]:
    out: list[Finding] = []
    if probe is not None:
        if not probe.get("ok"):
            out.append(
                Finding("voice_worker_down", "voice-worker", {"detail": str(probe.get("error") or "")[:200]})
            )
        elif probe.get("transport") == "asterisk" and probe.get("transport_ok") is False:
            out.append(
                Finding(
                    "simbox_unreachable", "ari", {"detail": str(probe.get("transport_error") or "")[:200]}
                )
            )
    lines = list(
        db.execute(select(SimLine).where(SimLine.enabled.is_(True)).order_by(SimLine.name)).scalars()
    )
    boxes: dict[str, list[SimLine]] = {}
    for line in lines:
        boxes.setdefault(line.box, []).append(line)
    silent_boxes = set()
    for box, members in boxes.items():
        seen = [ln.last_seen_at for ln in members if ln.last_seen_at is not None]
        if not seen:
            continue  # never reported: not installed yet, nothing to watch
        last = max(seen)
        if now - last > SILENT_AFTER:
            silent_boxes.add(box)
            out.append(
                Finding(
                    "simbox_silent", box, {"name": box, "minutes": int((now - last).total_seconds() // 60)}
                )
            )
    for line in lines:
        if line.box in silent_boxes or line.last_seen_at is None:
            continue
        if line.status in ("offline", "error") or line.volte is False:
            state = line.last_error or line.status
            if line.status not in ("offline", "error"):
                state = "VoLTE off"
            out.append(Finding("line_down", str(line.id), {"name": line.name, "detail": state}, line))
    return out


def _stuck_calls(db: Session, probe: dict | None, now: datetime, dispatcher, rep: OrgReport) -> list[Finding]:
    s = get_settings()
    known: set[str] | None = None
    if probe is not None and probe.get("ok") and isinstance(probe.get("calls"), list):
        known = {str(c) for c in probe["calls"]}
    stuck: list[Call] = []
    for call in db.execute(select(Call).where(Call.status.in_(ACTIVE_CALL_STATUSES))).scalars():
        started = call.answered_at or call.started_at
        if started is None:
            continue  # queued but never dispatched: the dialer's own sweep handles it
        age = now - started
        if call.status == "in_progress" and age > timedelta(minutes=s.max_call_minutes + 2):
            stuck.append(call)
        elif call.status in ("queued", "dialing", "ringing") and age > timedelta(
            seconds=s.stale_dial_seconds + 60
        ):
            stuck.append(call)
        elif known is not None and str(call.id) not in known and age > LIVE_GRACE:
            stuck.append(call)  # the voice-worker has no such call any more
    for call in stuck:
        finish_call(db, call, status="failed", end_reason="watchdog_stuck", hangup_by="system", now=now)
        try:
            dispatcher.hangup(str(call.id), "watchdog")  # frees the SIM Box channel (ARI hangup)
        except DispatchError as exc:
            log.info("watchdog hangup %s: %s", call.id, exc)
    rep.stuck_ended = len(stuck)
    return [Finding("stuck_calls", "calls", {"n": len(stuck)})] if stuck else []


def _self_heal(row: WatchdogIncident, line: SimLine, now: datetime, control) -> int:
    """Ask the SIM Box to restart the modem: first a channel restart, then a modem reset."""
    tries = [a for a in (row.actions or []) if a.get("action") in ("restart", "reset")]
    if len(tries) >= MAX_RESTARTS:
        return 0
    if tries:
        try:
            last = datetime.fromisoformat(tries[-1]["at"])
        except (KeyError, ValueError):
            last = None
        if last is not None and now - last < RESTART_EVERY:
            return 0
    mode = "restart" if not tries else "reset"
    try:
        ok, detail = control.restart(line, mode)
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, type(exc).__name__
    _add_action(row, now, mode, ok, detail)
    log.warning("watchdog %s %s/%s: %s %s", mode, line.box, line.device, ok, detail)
    return 1
