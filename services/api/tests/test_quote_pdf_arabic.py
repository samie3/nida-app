"""The quote PDF prints Arabic, not blanks (embedded font + shaped letters)."""

from pypdf import PdfReader

from app.customer_care import CareStore, render_quote_pdf, visual_line


def test_latin_line_unchanged():
    assert visual_line("TOTAL: 115.00 SAR") == "TOTAL: 115.00 SAR"


def test_arabic_line_is_shaped_and_reversed():
    out = visual_line("مندي 2")
    assert "2" in out
    assert out.index("2") < len(out) - 1  # number drawn at the left of the Arabic word
    assert any(0xFE70 <= ord(ch) <= 0xFEFF for ch in out)  # joined letter forms


def test_pdf_embeds_font_and_keeps_arabic(tmp_path):
    pdf = render_quote_pdf(["QUOTATION Q-1", "Client: فهد", "1. مندي دجاج x2 = 50.00 SAR"])
    path = tmp_path / "q.pdf"
    path.write_bytes(pdf)
    reader = PdfReader(str(path))
    fonts = reader.pages[0]["/Resources"]["/Font"]
    names = [str(f.get_object()["/BaseFont"]) for f in fonts.values()]
    assert any("NidaSans" in n or "DejaVu" in n for n in names)
    assert b"FontFile2" in pdf  # TrueType font embedded


def test_generated_quote_is_valid_pdf_with_arabic_name(tmp_path):
    q = CareStore(tmp_path).generate_quotation_pdf("فهد", "0500000000", "ابغى مندي")
    reader = PdfReader(q["pdf_path"])
    assert len(reader.pages) >= 1
    assert q["bytes"] > 1000


def test_english_line_with_arabic_name_stays_left_to_right():
    out = visual_line("Client: فهد   Phone: 0500")
    assert out.startswith("Client: ") and out.endswith("Phone: 0500")


def test_quote_language_follows_the_client(tmp_path):
    store = CareStore(tmp_path)
    ar = store.generate_quotation_pdf("فهد", "0500000000", "ابغى مندي")
    assert ar["lang"] == "ar"
    assert ar["lines"][0].startswith("عرض سعر")
    assert not any(w in " ".join(ar["lines"]) for w in ("QUOTATION", "Client", "TOTAL", "SAR"))
    en = store.generate_quotation_pdf("Fahad", "", "lunch")
    assert en["lang"] == "en" and en["lines"][0].startswith("QUOTATION")
    assert store.generate_quotation_pdf("Fahad", "", "lunch", lang="ar")["lang"] == "ar"


def test_company_quote_language_setting_wins_over_guess(tmp_path):
    store = CareStore(tmp_path)
    assert store.get_settings()["quote_language"] == "auto"
    assert store.generate_quotation_pdf("Fahad", "0500", "need mandi")["lang"] == "en"
    store.update_settings({"quote_language": "ar"})
    assert store.generate_quotation_pdf("Fahad", "0500", "need mandi")["lang"] == "ar"
    store.update_settings({"quote_language": "en"})
    assert store.generate_quotation_pdf("فهد", "0500", "ابغى مندي")["lang"] == "en"
    assert store.generate_quotation_pdf("Fahad", "0500", "x", lang="ar")["lang"] == "ar"
    store.update_settings({"quote_language": "fr"})
    assert store.get_settings()["quote_language"] == "auto"
