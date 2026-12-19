"""5.11 PDPL export / erase of one person, 5.12 sensitive mode (clinics, hospitals)."""

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.calls import recordings
from app.db import SessionLocal
from app.models import AuditLog, Call, ComplianceSettings, Contact, ContactEvent, DncEntry, Org, Role
from tests.calls_helpers import scoped
from tests.helpers import add_user, login, make_org

WAV = b"RIFF" + b"\x00" * 4 + b"WAVEfmt " + b"\x00" * 40


def _person_with_call(org_id, transcript=None, ended_days_ago=1):
    with scoped(org_id) as db:
        c = Contact(full_name="نورة", phone="+966500000001", email="noura@example.com")
        db.add(c)
        db.flush()
        call = Call(
            contact_id=c.id,
            remote_number=c.phone,
            status="completed",
            transcript=transcript or [{"role": "customer", "text": "عندي موعد عند طبيب الأسنان"}],
            summary="أكدت الموعد",
            ai_status="done",
            ended_at=datetime.now(UTC) - timedelta(days=ended_days_ago),
        )
        db.add(call)
        db.flush()
        rel, size = recordings.save(org_id, call.id, WAV, datetime.now(UTC))
        call.recording_path, call.recording_bytes = rel, size
        db.add(ContactEvent(contact_id=c.id, kind="note", body="private note"))
        db.add(DncEntry(phone=c.phone, reason="asked", source="call"))
        db.commit()
        return str(c.id), str(call.id), rel


def test_export_zip_has_json_csv_and_recording_and_is_audited():
    org_id, _ = make_org("Clinic", "owner@a.com")
    cid, call_id, _ = _person_with_call(org_id)
    c = login("owner@a.com")
    summary = c.get(f"/privacy/contacts/{cid}/summary").json()
    assert summary["calls"] == 1 and summary["recordings"] == 1 and summary["on_dnc"]
    r = c.get(f"/privacy/contacts/{cid}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"README.txt", "data.json", "csv/contact.csv", "csv/calls.csv", "csv/contact_events.csv"} <= names
    assert f"recordings/{call_id}.wav" in names
    data = json.loads(z.read("data.json"))
    assert data["contact"][0]["full_name"] == "نورة"
    assert data["calls"][0]["transcript"][0]["text"].startswith("عندي")
    assert "org_id" not in data["contact"][0]
    assert z.read("csv/contact.csv").startswith("\ufeff".encode())  # Excel opens Arabic correctly
    with SessionLocal() as db:
        log = db.execute(select(AuditLog).where(AuditLog.action == "contact.exported")).scalar_one()
        assert log.entity_id == cid and log.meta["counts"]["recordings"] == 1


def test_erase_removes_person_calls_transcripts_recording_files_but_keeps_dnc():
    org_id, _ = make_org("Clinic", "owner@a.com")
    cid, call_id, rel = _person_with_call(org_id)
    assert recordings.path_for(org_id, rel) is not None
    c = login("owner@a.com")
    assert c.post(f"/privacy/contacts/{cid}/erase", json={"confirm": "nope"}).status_code == 422
    r = c.post(f"/privacy/contacts/{cid}/erase", json={"confirm": "حذف"})
    assert r.status_code == 200, r.text
    counts = r.json()["counts"]
    assert counts["calls"] == 1 and counts["recording_files"] == 1 and counts["contact_events"] == 1
    assert recordings.path_for(org_id, rel) is None  # file gone from disk
    with scoped(org_id) as db:
        assert db.get(Contact, cid) is None
        assert db.get(Call, call_id) is None
        assert db.execute(select(ContactEvent)).first() is None
        assert db.execute(select(DncEntry)).scalar_one().phone == "+966500000001"  # opt-out still honoured
    with SessionLocal() as db:
        log = db.execute(select(AuditLog).where(AuditLog.action == "contact.erased")).scalar_one()
        assert log.meta["counts"]["calls"] == 1
        assert "نورة" not in json.dumps(log.meta, ensure_ascii=False)  # audit holds no personal data
    assert c.get(f"/contacts/{cid}").status_code == 404


def test_plain_delete_also_removes_recording_files():
    org_id, _ = make_org("Org", "owner@a.com")
    cid, _, rel = _person_with_call(org_id)
    c = login("owner@a.com")
    assert c.delete(f"/contacts/{cid}").status_code == 204
    assert recordings.path_for(org_id, rel) is None


def test_only_admins_export_or_erase_and_other_orgs_cannot():
    org_id, _ = make_org("Org A", "owner@a.com")
    make_org("Org B", "owner@b.com")
    add_user(org_id, "agent@a.com", Role.agent)
    cid, _, _ = _person_with_call(org_id)
    agent = login("agent@a.com")
    assert agent.get(f"/privacy/contacts/{cid}/export").status_code == 403
    assert agent.post(f"/privacy/contacts/{cid}/erase", json={"confirm": "ERASE"}).status_code == 403
    other = login("owner@b.com")
    assert other.get(f"/privacy/contacts/{cid}/export").status_code == 404
    assert other.post(f"/privacy/contacts/{cid}/erase", json={"confirm": "ERASE"}).status_code == 404


def test_sensitive_mode_switches_recording_off_and_masks_for_non_admins():
    org_id, _ = make_org("Org", "owner@a.com")
    add_user(org_id, "agent@a.com", Role.agent)
    cid, call_id, _ = _person_with_call(org_id)
    owner, agent = login("owner@a.com"), login("agent@a.com")
    s = owner.get("/privacy/settings").json()
    assert s["sensitive_mode"] is False and s["effective_transcript_days"] is None
    assert agent.patch("/privacy/settings", json={"sensitive_mode": True}).status_code == 403
    s = owner.patch("/privacy/settings", json={"sensitive_mode": True, "sensitive_retention_days": 14}).json()
    assert s["sensitive_mode"] and s["recording_enabled"] is False
    assert s["effective_recording_days"] == 14 and s["effective_transcript_days"] == 14
    # admin may turn recording back on explicitly; sensitive mode stays on
    assert owner.patch("/compliance/rules", json={"recording_enabled": True}).json()["recording_enabled"]
    # masked for the agent, full for the owner
    row = agent.get("/contacts").json()["items"][0]
    assert row["masked"] and row["phone"] == "+9665•••••001" and row["email"] == "n•••@example.com"
    assert owner.get("/contacts").json()["items"][0]["phone"] == "+966500000001"
    assert agent.get(f"/calls/{call_id}").json()["transcript"] == []
    assert agent.get("/calls").json()["items"][0]["remote_number"].startswith("+9665•")
    assert owner.get(f"/calls/{call_id}").json()["transcript"]
    board = agent.get("/crm/board").json()
    assert (
        board["columns"][-1]["items"][0]["phone"].endswith("001")
        and "•" in board["columns"][-1]["items"][0]["phone"]
    )


def test_clinic_and_hospital_start_in_sensitive_mode_with_recording_off():
    org_id, _ = make_org("Clinic", "owner@a.com")
    with SessionLocal() as db:
        db.get(Org, org_id).sector = "clinic"
        db.commit()
    c = login("owner@a.com")
    s = c.get("/privacy/settings").json()
    assert s["sensitive_mode"] and s["suggested"] and s["recording_enabled"] is False
    # choosing the hospital pack in onboarding does the same for an org whose rules already exist
    org2, _ = make_org("Hosp", "owner@h.com")
    h = login("owner@h.com")
    assert h.get("/compliance/rules").json()["recording_enabled"] is True
    r = h.post("/onboarding/sector", json={"sector": "hospital"})
    assert r.status_code == 200, r.text
    assert h.get("/privacy/settings").json()["sensitive_mode"] is True
    assert h.get("/compliance/rules").json()["recording_enabled"] is False


def test_sensitive_retention_clears_old_transcripts_and_recordings():
    from app.calls.after_call import purge_old_recordings
    from app.privacy import purge_sensitive_transcripts

    org_id, _ = make_org("Clinic", "owner@a.com")
    _, old_call, rel = _person_with_call(org_id, ended_days_ago=40)
    with scoped(org_id) as db:
        row = db.execute(select(ComplianceSettings)).scalar_one_or_none() or ComplianceSettings()
        row.sensitive_mode, row.sensitive_retention_days, row.recording_retention_days = True, 30, 90
        db.add(row)
        db.commit()
    now = datetime.now(UTC)
    assert purge_old_recordings(now) == 1  # 40 days > 30 (sensitive) although normal retention is 90
    assert purge_sensitive_transcripts(now) == 1
    with scoped(org_id) as db:
        call = db.get(Call, old_call)
        assert call.transcript == [] and call.summary == "" and call.recording_path is None
        assert call.flags["transcript_purged"]


@pytest.mark.usefixtures("internal_token")
def test_after_call_in_sensitive_mode_never_puts_call_text_in_the_timeline(client, at, monkeypatch):
    from app.ai import providers
    from app.calls.after_call import process_pending
    from app.key_manager import CallResult
    from tests.test_after_call import _add_gemini_key, _answered_call

    systems: list[str] = []

    def gemini(key, config, system, user, timeout):
        systems.append(system)
        return CallResult(
            value=json.dumps({"summary": "أكد الموعد", "outcome": "interested", "facts": []}),
            units=10,
            unit_type="tokens",
        )

    monkeypatch.setitem(providers.LLM_CALLERS, "gemini", gemini)
    org_id, _ = make_org("Clinic", "owner@a.com")
    _add_gemini_key(org_id)
    owner = login("owner@a.com")
    owner.patch("/privacy/settings", json={"sensitive_mode": True})
    call_id, contact_id = _answered_call(client, org_id, [{"role": "customer", "text": "عندي ألم في الضرس"}])
    process_pending()
    assert systems and "SENSITIVE MODE" in systems[0]
    with scoped(org_id) as db:
        ev = db.execute(select(ContactEvent).where(ContactEvent.kind == "call_summary")).scalar_one()
        assert ev.body == "" and ev.title == "interested"
