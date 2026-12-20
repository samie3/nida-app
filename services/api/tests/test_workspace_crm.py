import io

from docx import Document

from tests.helpers import login, make_org


def _pdf_with_text(text: str) -> bytes:
    """Minimal one-page PDF containing `text` (ASCII), built by hand for tests."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def test_profile_products_instructions_team():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    p = c.put(
        "/workspace/profile",
        json={
            "name": "عيادة",
            "sector": "clinic",
            "description": "طب أسنان",
            "hours": {"sun": ["09:00", "21:00"]},
            "phone": "0112345678",
        },
    )
    assert p.status_code == 200 and p.json()["phone"] == "+966112345678"
    prod = c.post(
        "/workspace/products",
        json={
            "name": "تنظيف",
            "price_sar": "250.00",
            "offers": "خصم ١٠٪",
            "faqs": [{"q": "كم يستغرق؟", "a": "٣٠ دقيقة"}],
        },
    )
    assert prod.status_code == 201 and prod.json()["price_sar"] == "250.00"
    pid = prod.json()["id"]
    assert c.patch(f"/workspace/products/{pid}", json={"price_sar": "199.5"}).json()["price_sar"] == "199.50"
    assert c.post("/workspace/products", json={"name": "x", "price_sar": -1}).status_code == 422
    assert (
        c.post("/workspace/instructions", json={"kind": "must_not_say", "body": "لا تعد بخصم"}).status_code
        == 201
    )
    assert (
        c.post("/workspace/team", json={"name": "Huda", "phone": "0501234567"}).json()["phone"]
        == "+966501234567"
    )
    assert c.post("/workspace/team", json={"name": "Bad", "phone": "12"}).status_code == 422
    assert c.delete(f"/workspace/products/{pid}").status_code == 204
    assert c.get("/workspace/products").json() == []


def test_knowledge_upload_txt_docx_pdf_and_note():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    txt = ("سؤال: ما ساعات العمل؟ جواب: من ٩ صباحًا إلى ٩ مساءً.\n\n" * 60).encode()
    r = c.post("/knowledge", files={"file": ("faq.txt", txt, "text/plain")}, data={"title": "الأسئلة"})
    assert r.status_code == 201 and r.json()["status"] == "extracted" and r.json()["chunks"] > 1

    d = Document()
    d.add_paragraph("Our clinic offers whitening for 900 SAR.")
    buf = io.BytesIO()
    d.save(buf)
    r = c.post("/knowledge", files={"file": ("prices.docx", buf.getvalue(), "application/octet-stream")})
    assert r.json()["status"] == "extracted"
    chunks = c.get(f"/knowledge/{r.json()['id']}/chunks").json()
    assert "whitening" in chunks[0]["content"]

    r = c.post(
        "/knowledge", files={"file": ("brochure.pdf", _pdf_with_text("Hello Nida PDF"), "application/pdf")}
    )
    assert r.json()["status"] == "extracted", r.json()
    assert "Hello Nida PDF" in c.get(f"/knowledge/{r.json()['id']}/chunks").json()[0]["content"]

    r = c.post("/knowledge", files={"file": ("logo.png", b"\x89PNG....", "image/png")})
    assert r.json()["status"] == "unsupported"

    assert (
        c.post("/knowledge/note", json={"title": "سياسة", "text": "الإلغاء مجاني قبل ٢٤ ساعة"}).status_code
        == 201
    )
    docs = c.get("/knowledge").json()
    assert len(docs) == 5
    assert c.delete(f"/knowledge/{docs[0]['id']}").status_code == 204


def test_contact_crud_notes_consent_tags_dnc():
    make_org("Org A", "owner@a.com")
    c = login("owner@a.com")
    r = c.post("/contacts", json={"full_name": "Ahmed", "phone": "0501234567"})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert r.json()["stage_id"] is not None  # first pipeline stage by default
    dup = c.post("/contacts", json={"full_name": "Other", "phone": "+966501234567"})
    assert dup.status_code == 409 and dup.json()["detail"]["id"] == cid
    assert c.post("/contacts", json={"full_name": "Nobody"}).status_code == 422

    assert c.post(f"/contacts/{cid}/notes", json={"body": "Wants a call after Asr"}).status_code == 201
    assert c.post(f"/contacts/{cid}/consents", json={"proof": "Website form 2026-12-01"}).status_code == 201
    tag = c.post("/tags", json={"name": "VIP"}).json()
    assert c.put(f"/contacts/{cid}/tags/{tag['id']}").status_code == 204
    stages = c.get("/pipeline/stages").json()
    assert c.patch(f"/contacts/{cid}", json={"stage_id": stages[2]["id"]}).status_code == 200
    assert c.post("/dnc", json={"phone": "050 123 4567", "reason": "asked"}).status_code == 201

    d = c.get(f"/contacts/{cid}").json()
    assert d["has_consent"] and d["on_dnc"]
    assert [t["name"] for t in d["tags"]] == ["VIP"]
    assert {"created", "note", "consent_granted", "stage_changed", "dnc_added"} <= {
        e["kind"] for e in d["events"]
    }
    assert c.get("/contacts", params={"tag_id": tag["id"]}).json()["total"] == 1
    assert c.get("/contacts", params={"q": "ahm"}).json()["total"] == 1
    assert c.get("/contacts", params={"q": "٠٥٠١٢٣"}).json()["total"] == 1  # Arabic digits search too
    assert c.get("/dashboard/summary").json()["contacts"] == 1
    # Contact forms read every common format (Arabic digits, lost 0) and reject non-numbers.
    r2 = c.post("/contacts", json={"full_name": "Sara", "phone": "٥٥١١١٢٢٢٢"})
    assert r2.status_code == 201 and r2.json()["phone"] == "+966551112222"
    assert c.post("/contacts", json={"full_name": "X", "phone": "12"}).json()["detail"] == "invalid_phone"
    assert c.get("/contacts", params={"has_phone": False}).json()["total"] == 0
    assert c.get("/contacts", params={"has_phone": True}).json()["total"] == 2
    assert c.patch(f"/contacts/{r2.json()['id']}", json={"phone": "+966 0551112223"}).json()["phone"] == (
        "+966551112223"
    )

    deal = c.post("/deals", json={"title": "Whitening", "contact_id": cid, "value_sar": 900})
    assert deal.status_code == 201
    assert c.delete(f"/contacts/{cid}").status_code == 204
    assert c.get(f"/contacts/{cid}").status_code == 404


def test_crm_isolation_between_orgs():
    """Org A cannot read, change, tag, or reference org B's CRM data."""
    make_org("Org A", "owner@a.com")
    make_org("Org B", "owner@b.com")
    a, b = login("owner@a.com"), login("owner@b.com")
    b_contact = b.post("/contacts", json={"full_name": "Secret", "phone": "0559999999"}).json()["id"]
    b_tag = b.post("/tags", json={"name": "B-only"}).json()["id"]
    b_prod = b.post("/workspace/products", json={"name": "B product"}).json()["id"]
    b_stage = b.get("/pipeline/stages").json()[0]["id"]
    b.post("/knowledge/note", json={"title": "B doc", "text": "secret"})

    assert a.get("/contacts").json()["total"] == 0
    assert a.get(f"/contacts/{b_contact}").status_code == 404
    assert a.patch(f"/contacts/{b_contact}", json={"full_name": "hacked"}).status_code == 404
    assert a.delete(f"/contacts/{b_contact}").status_code == 404
    assert a.post(f"/contacts/{b_contact}/notes", json={"body": "x"}).status_code == 404
    assert a.post(f"/contacts/{b_contact}/consents", json={"proof": "fake proof"}).status_code == 404
    a_contact = a.post("/contacts", json={"full_name": "Mine", "phone": "0501111111"}).json()["id"]
    assert a.put(f"/contacts/{a_contact}/tags/{b_tag}").status_code == 404
    assert a.patch(f"/contacts/{a_contact}", json={"stage_id": b_stage}).status_code == 422
    assert a.post("/deals", json={"title": "x", "contact_id": b_contact}).status_code == 422
    assert a.patch(f"/workspace/products/{b_prod}", json={"name": "hacked"}).status_code == 404
    assert a.delete(f"/workspace/products/{b_prod}").status_code == 404
    assert a.get("/knowledge").json() == []
    assert a.get("/tags").json() == []
    # Same phone number may exist in both orgs independently.
    assert a.post("/contacts", json={"full_name": "Also", "phone": "0559999999"}).status_code == 201
    assert b.get(f"/contacts/{b_contact}").json()["full_name"] == "Secret"
