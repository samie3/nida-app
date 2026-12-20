import io
import json

from openpyxl import Workbook

from tests.helpers import login, make_org


def _csv_1000_with_duplicates() -> str:
    lines = ["الاسم,رقم الجوال,البريد الإلكتروني,الموافقة,الوسوم"]
    for i in range(1000):
        lines.append(f"عميل {i},05{i:08d},lead{i}@example.com,{'نعم' if i % 2 == 0 else 'لا'},حملة")
    # 100 duplicates in different formats (+966 / spaces / upper-case email)
    for i in range(100):
        lines.append(f"Dup {i},+966 5{i:08d},LEAD{i}@EXAMPLE.COM,,")
    return "\n".join(lines)


def test_1000_leads_import_with_duplicates_merged():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    text = _csv_1000_with_duplicates()
    files = {"file": ("leads.csv", text.encode("utf-8"), "text/csv")}
    prev = c.post("/imports/preview", files=files)
    assert prev.status_code == 200, prev.text
    body = prev.json()
    assert body["row_count"] == 1100
    mapping = body["mapping"]
    assert mapping["رقم الجوال"] == "phone" and mapping["الموافقة"] == "consent"

    r = c.post("/imports/commit", files=files, data={"mapping": json.dumps(mapping)})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["total_rows"] == 1100
    assert s["created"] == 1000
    assert s["merged_in_file"] == 100
    assert s["with_consent"] == 500
    assert c.get("/contacts", params={"page_size": 1}).json()["total"] == 1000
    assert c.get("/contacts", params={"consent": True, "page_size": 1}).json()["total"] == 500

    assert s["duplicates"] == 100 and s["invalid"] == 0
    assert s["duplicate_rows"][0]["reason"] == "in_file"

    # Re-importing the same file skips everything by default (listed as duplicates of existing contacts).
    skip = c.post("/imports/commit", files=files, data={"mapping": json.dumps(mapping)}).json()
    assert skip["created"] == 0 and skip["updated"] == 0 and skip["skipped_existing"] == 1000
    assert skip["duplicates"] == 1100
    assert {d["reason"] for d in skip["duplicate_rows"]} == {"in_file", "existing"}
    # ... or, when asked, merges into the existing contacts (fill blanks only).
    again = c.post(
        "/imports/commit", files=files, data={"mapping": json.dumps(mapping), "on_existing": "merge"}
    ).json()
    assert again["created"] == 0 and again["updated"] == 1000
    assert c.get("/contacts", params={"page_size": 1}).json()["total"] == 1000

    # Name from the first row is kept (fill-blanks merge never overwrites).
    hit = c.get("/contacts", params={"q": "0500000007"}).json()["items"]
    assert len(hit) == 1 and hit[0]["full_name"] == "عميل 7" and hit[0]["phone"] == "+966500000007"
    assert [t["name"] for t in hit[0]["tags"]] == ["حملة"]
    detail = c.get(f"/contacts/{hit[0]['id']}").json()
    assert {e["kind"] for e in detail["events"]} == {"imported", "merged"}
    assert detail["consents"] == []  # row 7 said "لا"

    assert len(c.get("/imports").json()) == 3


def test_import_report_fixed_invalid_and_reimport():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    text = (
        "name,phone\n"
        "Fix1,501234567\n"  # missing leading 0 -> fixed
        "Fix2,+966 0551112222\n"  # extra 0 after +966 -> fixed
        "Fix3,٠٥٠٣٣٣٤٤٤٤\n"  # Arabic digits -> fixed
        "Plain,0504445555\n"  # normal national number: imported, not "fixed"
        "Bad,12345\n"
        "Bad2,05012\n"
    )
    mapping = json.dumps({"name": "full_name", "phone": "phone"})
    dry = c.post("/imports/commit", data={"text": text, "mapping": mapping, "dry_run": "true"}).json()
    assert dry["dry_run"] is True and dry["job_id"] is None and dry["created"] == 4
    assert c.get("/contacts", params={"page_size": 1}).json()["total"] == 0  # nothing saved

    r = c.post("/imports/commit", data={"text": text, "mapping": mapping}).json()
    assert r["created"] == 4 and r["fixed"] == 3 and r["invalid"] == 2 and r["duplicates"] == 0
    before_after = {f["before"]: f["after"] for f in r["fixed_rows"]}
    assert before_after == {
        "501234567": "+966501234567",
        "+966 0551112222": "+966551112222",
        "٠٥٠٣٣٣٤٤٤٤": "+966503334444",
    }
    assert [(x["row"], x["value"]) for x in r["invalid_rows"]] == [(6, "12345"), (7, "05012")]

    # Fix one invalid row inline and import only that row.
    fixed = c.post(
        "/imports/commit",
        data={"text": text, "mapping": mapping, "rows": "[6]", "overrides": json.dumps({"6": "0506667777"})},
    ).json()
    assert fixed["created"] == 1 and fixed["invalid"] == 0 and fixed["total_rows"] == 6
    # Import the other one anyway: the contact is created without a phone, the typed value kept aside.
    anyway = c.post(
        "/imports/commit", data={"text": text, "mapping": mapping, "rows": "[7]", "allow_invalid": "true"}
    ).json()
    assert anyway["created"] == 1
    hit = [x for x in c.get("/contacts", params={"q": "Bad2"}).json()["items"] if x["full_name"] == "Bad2"]
    assert len(hit) == 1 and hit[0]["phone"] is None
    assert c.get(f"/contacts/{hit[0]['id']}").json()["custom"] == {"phone_raw": "05012"}
    assert c.get("/contacts", params={"page_size": 1}).json()["total"] == 6


def test_phone_region_from_company_profile():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    prof = c.get("/workspace/profile").json()
    assert prof["phone_region"] == "SA"
    assert c.put("/workspace/profile", json={**prof, "phone_region": "ae"}).json()["phone_region"] == "AE"
    # 050 1234567 is a UAE mobile for this company now.
    r = c.post("/contacts", json={"full_name": "UAE", "phone": "050 123 4567"})
    assert r.status_code == 201, r.text
    assert r.json()["phone"] == "+971501234567"
    out = c.post(
        "/imports/commit", data={"text": "phone\n0551112222", "mapping": json.dumps({"phone": "phone"})}
    ).json()
    assert out["created"] == 1
    assert c.get("/contacts", params={"q": "551112222"}).json()["items"][0]["phone"] == "+971551112222"
    bad = c.put("/workspace/profile", json={**prof, "phone_region": "XX"})
    assert bad.status_code == 422
    # A profile save without the field keeps the region.
    assert c.put("/workspace/profile", json={"name": "Org A"}).json()["phone_region"] == "AE"


def test_xlsx_import_and_paste():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Mobile", "Email", "Company", "Opt-in"])
    ws.append(["Sara", 551112222, "sara@x.com", "Acme", "yes"])
    ws.append(["Omar", "0552223333", "", "Acme", ""])
    buf = io.BytesIO()
    wb.save(buf)
    files = {
        "file": (
            "leads.xlsx",
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }
    mapping = c.post("/imports/preview", files=files).json()["mapping"]
    assert mapping == {
        "Name": "full_name",
        "Mobile": "phone",
        "Email": "email",
        "Company": "company",
        "Opt-in": "consent",
    }
    s = c.post("/imports/commit", files=files, data={"mapping": json.dumps(mapping), "tag": "expo"}).json()
    assert s["created"] == 2 and s["with_consent"] == 1
    items = c.get("/contacts").json()["items"]
    assert {i["company_name"] for i in items} == {"Acme"}
    assert all(any(t["name"] == "expo" for t in i["tags"]) for i in items)
    assert len(c.get("/companies").json()) == 1

    pasted = "Ali\t0553334444\nSara\t0551112222"
    prev = c.post("/imports/preview", data={"text": pasted}).json()
    assert prev["has_header"] is False and prev["row_count"] == 2
    s = c.post("/imports/commit", data={"text": pasted, "mapping": json.dumps(prev["mapping"])}).json()
    assert s["created"] == 1 and s["updated"] == 0 and s["skipped_existing"] == 1  # Sara already exists


def test_import_validation_errors():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    assert c.post("/imports/preview", data={}).status_code == 422
    bad = {"file": ("x.exe", b"MZ", "application/octet-stream")}
    assert c.post("/imports/preview", files=bad).json()["detail"] == "unsupported_file_type"
    r = c.post("/imports/commit", data={"text": "a,b\n1,2", "mapping": json.dumps({"a": "full_name"})})
    assert r.json()["detail"] == "phone_or_email_column_required"
    r = c.post("/imports/commit", data={"text": "a,b\n1,2", "mapping": json.dumps({"a": "drop table"})})
    assert r.json()["detail"] == "invalid_mapping"


def test_viewer_cannot_import():
    from app.models import Role
    from tests.helpers import add_user

    org, _ = make_org("Org A", "owner@a.com")
    add_user(org, "v@a.com", Role.viewer)
    r = login("v@a.com").post("/imports/preview", data={"text": "phone\n0501234567"})
    assert r.status_code == 403
