"""6.1 CRM screens: pipeline board + drag-and-drop move, stage order, deals with totals, companies."""

from app.models import Role
from tests.helpers import add_user, login, make_org


def _stages(c):
    r = c.get("/pipeline/stages")
    assert r.status_code == 200
    return r.json()


def test_board_groups_leads_by_stage_and_move_adds_timeline():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    stages = _stages(c)
    assert len(stages) >= 3
    ids = [
        c.post("/contacts", json={"full_name": f"Lead {i}", "phone": f"050000000{i}"}).json()["id"]
        for i in range(3)
    ]
    board = c.get("/crm/board").json()
    assert board["total"] == 3
    first = board["columns"][0]
    assert first["stage"]["id"] == stages[0]["id"] and first["count"] == 3  # new leads start in stage 1
    # drag lead 0 to stage 2
    r = c.post(f"/crm/contacts/{ids[0]}/move", json={"stage_id": stages[1]["id"]})
    assert r.status_code == 200 and r.json()["stage_id"] == stages[1]["id"]
    board = c.get("/crm/board").json()
    by_stage = {col["stage"]["id"]: col for col in board["columns"] if col["stage"]}
    assert by_stage[stages[1]["id"]]["count"] == 1
    assert by_stage[stages[0]["id"]]["count"] == 2
    detail = c.get(f"/contacts/{ids[0]}").json()
    assert any(e["kind"] == "stage_changed" and e["title"] == stages[1]["name"] for e in detail["events"])
    # search filters every column
    assert c.get("/crm/board", params={"q": "Lead 2"}).json()["total"] == 1
    # moving to an unknown stage is refused
    assert c.post(f"/crm/contacts/{ids[0]}/move", json={"stage_id": ids[1]}).status_code == 422
    # no stage = its own column
    c.post(f"/crm/contacts/{ids[2]}/move", json={"stage_id": None})
    cols = c.get("/crm/board").json()["columns"]
    assert cols[-1]["stage"] is None and cols[-1]["count"] == 1


def test_stage_reorder_and_viewer_cannot_move():
    org_id, _ = make_org("Org A", "owner@a.com")
    add_user(org_id, "viewer@a.com", Role.viewer)
    c = login("owner@a.com")
    stages = _stages(c)
    order = [s["id"] for s in reversed(stages)]
    r = c.put("/crm/stages/order", json={"stage_ids": order})
    assert r.status_code == 200
    assert [s["id"] for s in _stages(c)] == order
    assert c.put("/crm/stages/order", json={"stage_ids": order[:1]}).status_code == 422
    lead = c.post("/contacts", json={"full_name": "X", "phone": "0500000009"}).json()["id"]
    v = login("viewer@a.com")
    assert v.post(f"/crm/contacts/{lead}/move", json={"stage_id": order[0]}).status_code == 403
    assert v.get("/crm/board").status_code == 200


def test_deals_list_totals_and_move_to_won_stage():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    stages = _stages(c)
    won = next(s for s in stages if s["is_won"])
    comp = c.post("/companies", json={"name": "شركة النخبة", "industry": "clinic"}).json()
    lead = c.post(
        "/contacts", json={"full_name": "سارة", "phone": "0500000001", "company_id": comp["id"]}
    ).json()
    d1 = c.post(
        "/deals",
        json={
            "title": "باقة سنوية",
            "contact_id": lead["id"],
            "value_sar": "1200",
            "stage_id": stages[0]["id"],
        },
    ).json()
    c.post("/deals", json={"title": "Extra", "value_sar": "300"})
    lst = c.get("/crm/deals").json()
    assert lst["totals"]["open_count"] == 2 and lst["totals"]["open_value"] == "1500.00"
    row = next(x for x in lst["items"] if x["id"] == d1["id"])
    assert row["contact_name"] == "سارة" and row["company_name"] == "شركة النخبة"
    r = c.post(f"/crm/deals/{d1['id']}/move", json={"stage_id": won["id"]})
    assert r.status_code == 200 and r.json()["status"] == "won"
    lst = c.get("/crm/deals").json()
    assert lst["totals"]["won_value"] == "1200.00" and lst["totals"]["open_count"] == 1
    assert c.get("/crm/deals", params={"status": "won"}).json()["totals"]["count"] == 1
    assert c.get("/crm/deals", params={"q": "سنوية"}).json()["totals"]["count"] == 1
    assert c.get("/crm/deals", params={"company_id": comp["id"]}).json()["totals"]["count"] == 1
    # back to an open stage re-opens it
    assert (
        c.post(f"/crm/deals/{d1['id']}/move", json={"stage_id": stages[0]["id"]}).json()["status"] == "open"
    )
    # deal events land on the contact timeline
    assert any(e["kind"] == "deal_moved" for e in c.get(f"/contacts/{lead['id']}").json()["events"])


def test_companies_with_counts_and_detail_isolated_between_orgs():
    make_org("Org A", "owner@a.com")
    make_org("Org B", "owner@b.com")
    a, b = login("owner@a.com"), login("owner@b.com")
    comp = a.post("/companies", json={"name": "Acme", "website": "acme.sa"}).json()
    lead = a.post(
        "/contacts", json={"full_name": "Ali", "phone": "0500000002", "company_id": comp["id"]}
    ).json()
    a.post("/deals", json={"title": "Deal", "contact_id": lead["id"], "value_sar": "500"})
    rows = a.get("/crm/companies").json()
    assert rows[0]["contacts"] == 1 and rows[0]["open_deals"] == 1 and rows[0]["open_value"] == "500.00"
    assert a.get("/crm/companies", params={"q": "acm"}).json()[0]["id"] == comp["id"]
    detail = a.get(f"/crm/companies/{comp['id']}").json()
    assert detail["people"][0]["full_name"] == "Ali" and detail["deals"][0]["title"] == "Deal"
    assert b.get(f"/crm/companies/{comp['id']}").status_code == 404
    assert b.get("/crm/companies").json() == []
    assert b.post(f"/crm/contacts/{lead['id']}/move", json={"stage_id": None}).status_code == 404
