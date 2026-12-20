from app.services.importer import norm_header, parse_consent, parse_text, prepare, suggest_mapping
from app.services.phone import normalize_phone


def test_phone_normalization_saudi_formats():
    for raw in [
        "0501234567",
        "٠٥٠١٢٣٤٥٦٧",
        "966501234567",
        "+966 50 123 4567",
        "00966501234567",
        "501234567",
        "501234567.0",
        "050-123-4567",
    ]:
        assert normalize_phone(raw) == "+966501234567", raw
    assert normalize_phone("+14155550100") == "+14155550100"
    assert normalize_phone("123") is None
    assert normalize_phone("hello") is None
    assert normalize_phone(None) is None


def test_header_normalization_arabic():
    assert norm_header("رقم الجوّال") == norm_header("رقم الجوال")
    assert norm_header("البريد الإلكتروني") == norm_header("البريد الالكتروني")
    assert norm_header("Phone_Number") == "phone number"


def test_mapping_arabic_and_english_headers():
    t = parse_text(
        "الاسم,رقم الجوال,البريد الإلكتروني,المدينة,الموافقة,اللون المفضل\nأحمد,0501234567,a@x.sa,الرياض,نعم,أزرق"
    )
    m = suggest_mapping(t)
    assert m == {
        "الاسم": "full_name",
        "رقم الجوال": "phone",
        "البريد الإلكتروني": "email",
        "المدينة": "city",
        "الموافقة": "consent",
        "اللون المفضل": "custom",
    }
    t2 = parse_text("Customer Name\tMobile No\tE-mail\tCompany\nSara\t+966551112222\ts@y.com\tAcme")
    assert suggest_mapping(t2) == {
        "Customer Name": "full_name",
        "Mobile No": "phone",
        "E-mail": "email",
        "Company": "company",
    }


def test_headerless_paste_detects_columns_by_content():
    t = parse_text("Ahmed, 0501234567, a@x.sa\nSara, 0551112222, s@x.sa")
    assert t.has_header is False
    m = suggest_mapping(t)
    assert sorted(m.values()) == ["email", "full_name", "phone"]


def test_consent_values():
    assert parse_consent("نعم") is True and parse_consent("Yes") is True and parse_consent("✓") is True
    assert parse_consent("لا") is False and parse_consent("no") is False
    assert parse_consent("") is None and parse_consent("maybe") is None


def test_prepare_merges_duplicates_and_counts_invalid():
    text = "name,phone,email,tags\nA,0501234567,,vip\nA again,+966501234567,a@x.sa,new\nB,12,,\nC,,c@x.sa,\nC2,0559998888,C@X.SA,"
    t = parse_text(text)
    p = prepare(t, suggest_mapping(t))
    assert p.total_rows == 5
    assert p.invalid_phones == 1 and p.skipped_empty == 0  # "B,12" is listed as invalid, not as empty
    assert p.invalid == [{"row": 4, "value": "12", "name": "B"}]
    assert p.merged_in_file == 2  # A twice (phone) + C twice (email)
    assert len(p.leads) == 2
    a = next(lead for lead in p.leads if lead.phone == "+966501234567")
    assert a.full_name == "A" and a.email == "a@x.sa" and a.tags == ["vip", "new"]
    c = next(lead for lead in p.leads if lead.email == "c@x.sa")
    assert c.phone == "+966559998888"
