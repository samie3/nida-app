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

    # Re-importing the same file creates nothing new: everything merges into existing contacts.
    again = c.post("/imports/commit", files=files, data={"mapping": json.dumps(mapping)}).json()
    assert again["created"] == 0 and again["updated"] == 1000
    assert c.get("/contacts", params={"page_size": 1}).json()["total"] == 1000

    # Name from the first row is kept (fill-blanks merge never overwrites).
    hit = c.get("/contacts", params={"q": "0500000007"}).json()["items"]
    assert len(hit) == 1 and hit[0]["full_name"] == "عميل 7" and hit[0]["phone"] == "+966500000007"
    assert [t["name"] for t in hit[0]["tags"]] == ["حملة"]
    detail = c.get(f"/contacts/{hit[0]['id']}").json()
    assert {e["kind"] for e in detail["events"]} == {"imported", "merged"}
    assert detail["consents"] == []  # row 7 said "لا"

    assert len(c.get("/imports").json()) == 2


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
    assert s["created"] == 1 and s["updated"] == 1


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
