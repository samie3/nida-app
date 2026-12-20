"""SIM Box pairing + live checklist: code -> box token -> reports -> lines appear -> fixes reach the box."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import Call, Role, SimBox, SimLine
from app.routers.simbox import normalize_code, pair_limiter
from tests.calls_helpers import OPEN, add_line, scoped
from tests.helpers import add_user, login, make_org

pytestmark = pytest.mark.usefixtures("at")

GOOD_CHECKS = [
    {"id": c, "ok": True, "detail": ""} for c in ("modem", "at", "sim", "network", "signal", "volte", "audio")
]


@pytest.fixture(autouse=True)
def _limiter():
    pair_limiter.clear()
    yield
    pair_limiter.clear()


def _pair(client, owner_client):
    r = owner_client.post("/simboxes/pair")
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    r2 = client.post("/simbox/pair", json={"code": code.lower(), "hostname": "office-pc", "os": "windows"})
    assert r2.status_code == 200, r2.text
    return r.json(), r2.json()


def _report(client, token, devices=None, checks=None, usb=True):
    devices = (
        devices
        if devices is not None
        else [{"device": "quectel0", "status": "online", "signal": 70, "volte": True, "operator": "STC"}]
    )
    diag = {
        "usb_found": usb,
        "modems": [
            {"device": d["device"], "model": "EC25", "checks": checks or GOOD_CHECKS} for d in devices
        ],
        "events": [],
        "version": "2026.12.20",
        "os": "windows",
    }
    return client.post(
        "/simbox/report", json={"devices": devices, "diagnostics": diag}, headers={"X-Box-Token": token}
    )


def test_pair_report_autocreates_line_and_checklist(client):
    org, _ = make_org("Box Co", "box@example.com")
    owner = login("box@example.com")
    pairing, box = _pair(client, owner)
    assert pairing["commands"]["linux"].startswith("bash scripts/install-simbox.sh ")
    assert pairing["code"] in pairing["commands"]["windows"] and pairing["api_url"].endswith("/api")
    assert box["box"] == "main" and box["token"].startswith("nbx_")

    # paired but silent: box is waiting, nothing else yet
    [b] = owner.get("/simboxes").json()
    assert b["checklist"][0] == {"id": "box", "state": "wait", "detail": "never", "device": ""}
    assert not b["online"] and b["os"] == "windows" and b["hostname"] == "office-pc"

    r = _report(client, box["token"])
    assert r.status_code == 200 and r.json()["created"] == 1
    [line] = owner.get("/lines").json()
    assert (line["box"], line["device"], line["operator"], line["status"]) == (
        "main",
        "quectel0",
        "STC",
        "online",
    )

    [b] = owner.get("/simboxes").json()
    states = {i["id"]: i["state"] for i in b["checklist"]}
    assert states == {
        "box": "ok",
        "modem": "ok",
        "at": "ok",
        "sim": "ok",
        "network": "ok",
        "signal": "ok",
        "volte": "ok",
        "audio": "ok",
        "line": "ok",
        "test_call": "todo",
    }
    assert b["ready"] and b["online"] and b["modems"][0]["model"] == "EC25"

    # an answered call on the line completes the checklist
    with scoped(org) as db:
        db.add(
            Call(
                line_id=uuid.UUID(line["id"]),
                remote_number="+966551234567",
                status="completed",
                answered_at=OPEN,
            )
        )
        db.commit()
    [b] = owner.get("/simboxes").json()
    assert b["checklist"][-1] == {"id": "test_call", "state": "ok", "detail": "", "device": ""}


def test_failing_items_and_fix_action_round_trip(client):
    make_org("Fix Co", "fix@example.com")
    owner = login("fix@example.com")
    _, box = _pair(client, owner)
    checks = [dict(c) for c in GOOD_CHECKS]
    checks[2] = {"id": "sim", "ok": False, "detail": "no_sim"}
    checks[5] = {"id": "volte", "ok": None, "detail": ""}
    _report(client, box["token"], checks=checks)
    [b] = owner.get("/simboxes").json()
    states = {i["id"]: (i["state"], i["detail"]) for i in b["checklist"]}
    assert states["sim"] == ("fail", "no_sim") and states["volte"] == ("wait", "") and not b["ready"]

    r = owner.post(f"/simboxes/{b['id']}/action", json={"action": "reinit"})
    assert r.status_code == 200 and r.json()["pending_action"] == "reinit"
    assert _report(client, box["token"]).json()["action"] == "reinit"
    assert _report(client, box["token"]).json()["action"] is None  # handed over once
    assert owner.post(f"/simboxes/{b['id']}/action", json={"action": "format_disk"}).status_code == 422


def test_modem_missing_and_at_failure_block_the_rest(client):
    make_org("Usb Co", "usb@example.com")
    owner = login("usb@example.com")
    _, box = _pair(client, owner)
    r = client.post(
        "/simbox/report",
        json={"devices": [], "diagnostics": {"usb_found": False, "modems": []}},
        headers={"X-Box-Token": box["token"]},
    )
    assert r.status_code == 200
    [b] = owner.get("/simboxes").json()
    assert {"id": "modem", "state": "fail", "detail": "not_on_usb", "device": ""} in b["checklist"]
    assert {"id": "line", "state": "fail", "detail": "missing", "device": ""} in b["checklist"]

    checks = [dict(c) for c in GOOD_CHECKS]
    checks[1] = {"id": "at", "ok": False, "detail": "Not connected"}
    _report(client, box["token"], checks=checks)
    [b] = owner.get("/simboxes").json()
    states = {i["id"]: i["state"] for i in b["checklist"] if i["device"]}
    assert states["at"] == "fail" and states["sim"] == "wait" and states["audio"] == "wait"


def test_codes_are_single_use_expire_and_tokens_are_checked(client, at):
    make_org("Once Co", "once@example.com")
    owner = login("once@example.com")
    code = owner.post("/simboxes/pair").json()["code"]
    assert client.post("/simbox/pair", json={"code": code}).status_code == 200
    assert client.post("/simbox/pair", json={"code": code}).json()["detail"] == "bad_or_expired_code"
    code2 = owner.post("/simboxes/pair").json()["code"]
    at(OPEN + timedelta(minutes=31))
    assert client.post("/simbox/pair", json={"code": code2}).status_code == 404
    assert client.post("/simbox/report", json={}, headers={"X-Box-Token": "nbx_nope"}).status_code == 401
    assert client.get("/simbox/status").status_code == 401
    assert normalize_code(" ab cd-23 45 ") == "ABCD2345"


def test_pairing_is_rate_limited(client):
    for _ in range(10):
        assert client.post("/simbox/pair", json={"code": "AAAA-AAAA"}).status_code == 404
    assert client.post("/simbox/pair", json={"code": "AAAA-AAAA"}).status_code == 429


def test_existing_lines_keep_their_box_name_and_other_companies_get_unique_names(client):
    org_a, _ = make_org("A Co", "a@example.com")
    add_line(org_a, box="office", device="quectel0")
    a = login("a@example.com")
    _, box_a = _pair(client, a)
    assert box_a["box"] == "office"
    _report(client, box_a["token"])
    assert len(a.get("/lines").json()) == 1  # the report found the existing line, no duplicate

    org_b, _ = make_org("B Co", "b@example.com")
    b = login("b@example.com")
    _, box_b1 = _pair(client, b)
    assert box_b1["box"] == "main"
    _, box_b2 = _pair(client, b)
    assert box_b2["box"].startswith("box-")
    # tenant isolation: A never sees B's boxes or lines
    assert [x["name"] for x in a.get("/simboxes").json()] == ["office"]
    _report(client, box_b1["token"])
    with scoped(org_a) as db:
        assert [ln.box for ln in db.execute(select(SimLine)).scalars()] == ["office"]


def test_roles_and_unpair(client):
    org, _ = make_org("Role Co", "role@example.com")
    add_user(org, "viewer@example.com", Role.viewer)
    viewer = login("viewer@example.com")
    assert viewer.post("/simboxes/pair").status_code == 403
    assert viewer.get("/simboxes").status_code == 200
    owner = login("role@example.com")
    _, box = _pair(client, owner)
    [b] = owner.get("/simboxes").json()
    assert viewer.delete(f"/simboxes/{b['id']}").status_code == 403
    assert owner.delete(f"/simboxes/{b['id']}").status_code == 204
    assert _report(client, box["token"]).status_code == 401
    with scoped(org) as db:
        assert db.execute(select(SimBox)).first() is None


def test_status_endpoint_for_the_install_script(client):
    make_org("Stat Co", "stat@example.com")
    owner = login("stat@example.com")
    _, box = _pair(client, owner)
    _report(client, box["token"])
    r = client.get("/simbox/status", headers={"X-Box-Token": box["token"]})
    assert r.status_code == 200 and r.json()["name"] == "main" and r.json()["ready"]
