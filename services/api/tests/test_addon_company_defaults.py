"""Add-on defaults come from the signed-in company's own data (products, profile, Agent Studio agent).

No add-on ships another business's sample sales text; two companies get their own values; a company with
no products gets neutral wording (no prices, no business names); a value typed into an add-on still wins;
old sample text saved as a "default" by earlier builds is read as empty.
"""

import json
import pathlib
import re

import pytest

from app.addon_brand import clear_cache, current_kit, fingerprint, is_legacy_sample
from app.addon_scope import set_current_org
from tests.helpers import login, make_org


@pytest.fixture(autouse=True)
def _fresh():
    clear_cache()
    yield
    clear_cache()
    set_current_org(None)


def _company(name, email, *, website="", products=(), agent=None, description="", tone="", locations=()):
    org_id, _ = make_org(name, email)
    c = login(email)
    r = c.put(
        "/workspace/profile",
        json={
            "name": name,
            "website": website,
            "description": description,
            "tone": tone,
            "locations": list(locations),
        },
    )
    assert r.status_code == 200, r.text
    for p in products:
        r = c.post("/workspace/products", json=p)
        assert r.status_code in (200, 201), r.text
    if agent:
        r = c.post("/agents", json=agent)
        assert r.status_code == 201, r.text
    clear_cache()
    return org_id, c


def _two():
    a = _company(
        "مطعم الورد",
        "a@x.sa",
        website="alward.sa",
        products=[
            {"name": "كبسة لحم", "description": "كبسة لحم بلدي", "price_sar": "65"},
            {"name": "مندي دجاج", "description": "مندي على الفحم", "price_sar": "45"},
        ],
        agent={"name": "سارة", "persona": "ودودة ومختصرة."},
        locations=["الرياض"],
    )
    b = _company(
        "عيادة النور",
        "b@x.sa",
        website="https://alnoor.clinic",
        products=[{"name": "تنظيف أسنان", "description": "جلسة تنظيف كاملة", "price_sar": "200"}],
        agent={"name": "Lina", "persona": "Calm and clear."},
    )
    return a, b


# ---------------- the kit ----------------
def test_kit_reads_the_companys_own_products_agent_and_profile():
    (a_id, _), (b_id, _) = _two()
    set_current_org(a_id)
    ka = current_kit()
    set_current_org(b_id)
    kb = current_kit()
    assert ka["name"] == "مطعم الورد" and kb["name"] == "عيادة النور"
    assert [p["name"] for p in ka["products"]] == ["كبسة لحم", "مندي دجاج"]
    assert [p["name"] for p in kb["products"]] == ["تنظيف أسنان"]
    assert ka["price_from"] == 45 and kb["price_from"] == 200
    assert ka["agent_name"] == "سارة" and kb["agent_name"] == "Lina"
    assert ka["offer_ar"] == "كبسة لحم، مندي دجاج (تبدأ من 45 ريال)"
    assert kb["offer_en"] == "تنظيف أسنان (from 200 SAR)"
    assert "كبسة" in ka["keywords"] and "كبسة" not in kb["keywords"]  # no leak across companies
    assert ka["locations"] == ["الرياض"]


def test_kit_is_neutral_without_products_or_agent():
    org_id, _ = _company("شركة جديدة", "n@x.sa")
    set_current_org(org_id)
    k = current_kit()
    assert k["has_products"] is False and k["has_agent"] is False
    assert k["offer_ar"] == "" and k["price_from"] is None and k["products"] == []
    assert k["setup_href"] == "/workspace?tab=products" and k["agent_href"] == "/agent-studio"


def test_kit_offer_falls_back_to_the_profile_description():
    org_id, _ = _company("مكتب سند", "s@x.sa", description="نخلص معاملاتك الحكومية بسرعة. وبأسعار واضحة.")
    set_current_org(org_id)
    assert current_kit()["offer_ar"] == "نخلص معاملاتك الحكومية بسرعة."


# ---------------- A/B scripts ----------------
def test_ab_scripts_use_each_companys_agent_name_and_offer(tmp_path):
    from app.ab_hormozi_engine import BUILTIN_VARIANTS, ABHormoziEngine

    (a_id, _), (b_id, _) = _two()
    grand = next(v for v in BUILTIN_VARIANTS if v["id"] == "hormozi_grand_slam")
    set_current_org(a_id)
    ea = ABHormoziEngine(str(tmp_path / "a"))
    ta = ea.render_script(grand, "call", {"lead_name": "فهد"})
    set_current_org(b_id)
    eb = ABHormoziEngine(str(tmp_path / "b"))
    tb = eb.render_script(grand, "call", {"lead_name": "فهد"})
    assert "معك سارة من مطعم الورد" in ta and "كبسة لحم" in ta and "45 ريال" in ta
    assert "معك Lina من عيادة النور" in tb and "تنظيف أسنان" in tb
    assert "مطعم الورد" not in tb and "سارة" not in tb and "كبسة" not in tb


def test_ab_without_agent_or_products_is_neutral(tmp_path):
    from app.ab_hormozi_engine import BUILTIN_VARIANTS, ABHormoziEngine

    org_id, _ = _company("شركة جديدة", "n@x.sa")
    set_current_org(org_id)
    eng = ABHormoziEngine(str(tmp_path))
    for v in BUILTIN_VARIANTS:
        for ch in ("call", "whatsapp"):
            t = eng.render_script(v, ch, {})
            assert "{" not in t and "ريال" not in t, t
            assert not re.search(r"\d", t), t  # no prices
    t = eng.render_script(BUILTIN_VARIANTS[0], "call", {})
    assert "معك شركة جديدة" in t  # "معك {agent} من {company}" without an agent
    status = eng.get_status()
    assert status["company"]["has_products"] is False and status["company"]["has_agent"] is False
    assert status["kb"] == {"company": "", "product": "", "agent": "", "offer": ""}


def test_ab_typed_values_still_win(tmp_path):
    from app.ab_hormozi_engine import BUILTIN_VARIANTS, ABHormoziEngine

    (a_id, _), _ = _two()
    set_current_org(a_id)
    eng = ABHormoziEngine(str(tmp_path))
    eng.update_settings({"kb": {"agent": "نورة", "offer": "عرض الغداء بـ 30 ريال"}})
    grand = next(v for v in BUILTIN_VARIANTS if v["id"] == "hormozi_grand_slam")
    t = eng.render_script(grand, "call", {})
    assert "معك نورة من مطعم الورد" in t and "عرض الغداء بـ 30 ريال" in t and "كبسة" not in t


def test_ab_old_sample_defaults_and_builtins_are_replaced(tmp_path, monkeypatch):
    """A company folder written by an earlier build (sample offer/agent + old built-in texts)."""
    import sqlite3

    from app.ab_hormozi_engine import _LEGACY_BUILTINS, BUILTIN_VARIANTS, ABHormoziEngine

    (a_id, _), _ = _two()
    set_current_org(a_id)
    d = tmp_path / "old"
    eng = ABHormoziEngine(str(d))
    # Simulate the old saved kb: values whose fingerprints are the old sample ones.
    legacy_agent = "".join(chr(c) for c in (0x623, 0x628, 0x635, 0x631))  # old sample agent name
    assert is_legacy_sample(legacy_agent) and fingerprint(legacy_agent) in _legacy_text()
    s = json.loads((d / "ab_hormozi_settings.json").read_text(encoding="utf-8"))
    s["kb"] = {"company": "", "product": "", "agent": legacy_agent, "offer": ""}
    (d / "ab_hormozi_settings.json").write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    t = eng.render_script(BUILTIN_VARIANTS[0], "call", {})
    assert "معك سارة من مطعم الورد" in t
    assert eng.get_status()["kb"]["agent"] == ""
    # An unedited built-in row from the old build is refreshed; an edited one is kept.
    assert set(_LEGACY_BUILTINS) == {v["id"] for v in BUILTIN_VARIANTS}
    con = sqlite3.connect(d / "ab_hormozi.db")
    con.execute(
        "UPDATE variants SET call_script='old call', msg_script='old msg' WHERE id='hormozi_grand_slam'"
    )
    con.execute("UPDATE variants SET call_script='x-edited' WHERE id='hormozi_direct_ask'")
    con.commit()
    con.close()
    import app.ab_hormozi_engine as mod

    monkeypatch.setitem(
        mod._LEGACY_BUILTINS, "hormozi_grand_slam", (fingerprint("old call"), fingerprint("old msg"))
    )
    rows = {v["id"]: v for v in ABHormoziEngine(str(d)).list_variants()}
    grand = next(v for v in BUILTIN_VARIANTS if v["id"] == "hormozi_grand_slam")
    assert rows["hormozi_grand_slam"]["call_script"] == grand["call_script"]  # unedited old text: refreshed
    assert rows["hormozi_direct_ask"]["call_script"] == "x-edited"  # the company's edit: kept


def _legacy_text():
    from app.addon_brand import _LEGACY_TEXT

    return _LEGACY_TEXT


# ---------------- customer care quotes ----------------
def test_quotes_use_the_companys_own_products(tmp_path):
    from app.customer_care import CareStore

    (a_id, _), (b_id, _) = _two()
    set_current_org(a_id)
    qa = CareStore(tmp_path / "a").generate_quotation_pdf("فهد", "0500000000", "ابغى مندي")
    set_current_org(b_id)
    qb = CareStore(tmp_path / "b").generate_quotation_pdf("فهد", "0500000000", "تنظيف")
    assert [i["name"] for i in qa["items"]] == ["مندي دجاج"] and qa["subtotal_sar"] == 45
    assert [i["name"] for i in qb["items"]] == ["تنظيف أسنان"] and qb["subtotal_sar"] == 200


def test_quote_without_products_has_no_items_and_points_to_services(tmp_path):
    from app.customer_care import CareStore

    org_id, _ = _company("شركة جديدة", "n@x.sa")
    set_current_org(org_id)
    store = CareStore(tmp_path)
    assert store.get_settings(masked=False)["product_kb"] == []
    masked = store.get_settings(masked=True)
    assert masked["has_products"] is False and masked["setup_href"] == "/workspace?tab=products"
    b = store.prepare_profile_and_quote_bundle("فهد", "0500000000", "", "أي شي")
    assert b["quote"]["items"] == [] and b["needs_products"] is True
    assert "ريال" not in b["message_ar"]


def test_customer_care_typed_price_list_wins_and_old_sample_list_is_dropped(tmp_path):
    from app.customer_care import CareStore

    (a_id, _), _ = _two()
    set_current_org(a_id)
    store = CareStore(tmp_path)
    own = [{"sku": "L1", "name": "Lunch box", "price_sar": 30, "keywords": ["lunch"]}]
    store.update_settings({"product_kb": own})
    assert store.generate_quotation_pdf("x", "", "lunch")["items"][0]["sku"] == "L1"
    # The old sample list is recognised by its SKUs' fingerprint and read as empty.
    old = [{"sku": s, "name": "n", "price_sar": 1} for s in _old_skus()]
    assert is_legacy_sample(old)
    store.update_settings({"product_kb": old})
    assert store.get_settings(masked=False)["product_kb"] == []
    assert store.generate_quotation_pdf("x", "", "مندي")["items"][0]["name"] == "مندي دجاج"


def _old_skus():
    prefix = "".join(chr(c) for c in (85, 71, 67))  # built at run time: no sample text kept in the repo
    return [f"{prefix}-SA-01", f"{prefix}-SA-05", f"{prefix}-SA-10"]


# ---------------- KB tone / inbox / social / lead scoring ----------------
def test_kb_tone_fills_offer_from_products_and_is_neutral_without():
    from app import human_kb_tone as h

    (a_id, _), (b_id, _) = _two()
    set_current_org(a_id)
    kb = h.load_active_kb(None)
    assert kb["offer_ar"].startswith("كبسة لحم") and kb["business_name"] == "مطعم الورد"
    reply = h.generate_kb_fallback(kb, lang="ar", channel="dm", intent="price_inquiry")
    assert "45 ريال" in reply
    set_current_org(b_id)
    kb = h.load_active_kb(None)
    assert "كبسة" not in h.build_kb_system_prompt(kb, lang="ar")
    assert "تنظيف أسنان" in h.build_kb_system_prompt(kb, lang="ar")

    clear_cache()
    org_id, _ = _company("شركة جديدة", "n@x.sa")
    set_current_org(org_id)
    kb = h.load_active_kb(None)
    for intent in ("general", "price_inquiry"):
        for lang in ("ar", "en"):
            t = h.generate_kb_fallback(kb, lang=lang, channel="dm", intent=intent)
            assert not re.search(r"\d", t), t
    t = h.generate_kb_fallback(kb, lang="en", channel="dm", intent="general")
    assert not re.search(r"[\u0600-\u06FF]", t.replace("شركة جديدة", "")), t  # our words: pure English


def test_inbox_replies_and_intent_use_the_companys_products(tmp_path):
    from app.unified_inbox import UnifiedInboxStore

    (a_id, _), (b_id, _) = _two()
    set_current_org(a_id)
    st = UnifiedInboxStore(tmp_path / "a")
    st.update_settings({"use_llm_replies": False})
    r = st.ingest_message(
        channel="whatsapp", body="عندكم كبسة؟", contact_name="فهد", phone="0500000001", use_llm=False
    )
    assert r["intent"] == "interested"  # "كبسة" is one of this company's products
    reply = st.generate_reply(int(r["thread_id"]), use_llm=False)["reply"]
    assert "مطعم الورد" in reply and "كبسة لحم" in reply
    set_current_org(b_id)
    st_b = UnifiedInboxStore(tmp_path / "b")
    r = st_b.ingest_message(
        channel="whatsapp",
        body="hello what do you offer",
        contact_name="Sam",
        phone="0500000002",
        use_llm=False,
    )
    reply = st_b.generate_reply(int(r["thread_id"]), use_llm=False)["reply"]
    assert "عيادة النور" in reply and "مطعم" not in reply and "كبسة" not in reply


def test_inbox_detect_intent_counts_company_words():
    from app.unified_inbox import detect_intent

    assert detect_intent("عندكم كبسة لحم؟") == "general"
    assert detect_intent("عندكم كبسة لحم؟", ["كبسة"]) == "interested"


def test_social_outreach_uses_company_products_and_locations(tmp_path):
    from app.social_outreach import SocialOutreachStore

    (a_id, _), (b_id, _) = _two()
    set_current_org(a_id)
    sa = SocialOutreachStore(str(tmp_path / "a"))
    st = sa.get_settings()
    assert st["niche"] == "" and st["keywords"] == [] and st["locations"] == []
    plan = sa.build_dork_plan(platforms=["instagram"], limit=5)
    qs = " ".join(q["query"] for q in plan["queries"])
    assert "كبسة لحم" in qs and "الرياض" in qs
    set_current_org(b_id)
    sb = SocialOutreachStore(str(tmp_path / "b"))
    qs = " ".join(q["query"] for q in sb.build_dork_plan(platforms=["instagram"], limit=5)["queries"])
    assert "تنظيف أسنان" in qs and "كبسة" not in qs
    msg = sb.generate_unique_message("instagram", "dm", lead_name="Sam", lang="en")
    assert "()" not in msg


def test_lead_scoring_keywords_follow_the_company():
    from app.lead_scorer import GENERIC_KEYWORDS, load_kb, score_lead

    (a_id, _), (b_id, _) = _two()
    lead = {"name": "مطبخ أم فهد", "bio": "كبسة ومندي يومي", "city": "الرياض"}
    set_current_org(a_id)
    ka = load_kb()
    assert "كبسة" in ka["keywords"]
    sa = score_lead(lead, ka)["breakdown"]["niche"]
    set_current_org(b_id)
    kb = load_kb()
    assert "كبسة" not in kb["keywords"]
    assert score_lead(lead, kb)["breakdown"]["niche"] < sa
    clear_cache()
    org_id, _ = _company("شركة جديدة", "n@x.sa")
    set_current_org(org_id)
    assert load_kb()["keywords"] == GENERIC_KEYWORDS


def test_lead_kb_api_saves_only_typed_values_and_stays_per_company():
    (a_id, a), (b_id, b) = _two()
    assert "كبسة" in a.get("/api/v1/leads/kb").json()["keywords"]
    assert a.post("/api/v1/leads/kb", json={"keywords": ["عزايم"]}).status_code == 200
    assert a.get("/api/v1/leads/kb").json()["keywords"] == ["عزايم"]
    kb_b = b.get("/api/v1/leads/kb").json()["keywords"]
    assert "عزايم" not in kb_b and "كبسة" not in kb_b and "تنظيف" in " ".join(kb_b)


def test_ab_status_api_shows_company_values_per_company():
    (_, a), (_, b) = _two()
    sa = a.get("/api/v1/ab-testing/status").json()["company"]
    sb = b.get("/api/v1/ab-testing/status").json()["company"]
    assert sa["effective"]["agent"] == "سارة" and sb["effective"]["agent"] == "Lina"
    assert sa["effective"]["company"] == "مطعم الورد" and sb["effective"]["company"] == "عيادة النور"
    assert "كبسة" in sa["effective"]["offer"] and "كبسة" not in sb["effective"]["offer"]


def test_dtmf_default_greeting_welcomes_to_the_company(tmp_path):
    from app.inbound_dtmf_router import _DEFAULT_GREETING, _greeting

    (a_id, _), _ = _two()
    set_current_org(a_id)
    assert _greeting({"greeting_text": _DEFAULT_GREETING}).startswith("أهلا وسهلا في مطعم الورد،")
    assert _greeting({"greeting_text": "هلا بك"}) == "هلا بك"  # typed greeting wins


def test_call_relevance_guard_uses_company_words():
    from app.call_intelligence_ava import is_business_relevant

    (a_id, _), _ = _two()
    set_current_org(a_id)
    assert is_business_relevant("ابي مندي", {})
    assert is_business_relevant("ابي مندي", {"business_keywords": ["مندي"]})
    assert not is_business_relevant("ابي مندي", {"business_keywords": ["قهوة"]})


# ---------------- no sample business text left ----------------
# The old sample texts, spelled as code points so the words themselves are not kept in the repo.
_SAMPLE_NEEDLES = [
    "".join(map(chr, [1571, 1576, 1589, 1585])),
    "".join(map(chr, [49, 57, 52, 32, 1585, 1610, 1575, 1604])),
    "".join(map(chr, [117, 103, 99])),
    "".join(map(chr, [121, 97, 97, 106, 101, 115])),
    "".join(map(chr, [1610, 1575, 1580, 1587])),
]


@pytest.mark.parametrize("needle", _SAMPLE_NEEDLES)
def test_no_sample_business_text_in_addons(needle):
    root = pathlib.Path(__file__).resolve().parents[3]
    dirs = [
        root / "services" / "api" / "app",
        root / "services" / "voice-worker" / "voice_worker",
        root / "apps" / "web" / "public",
    ]
    hits = []
    for d in dirs:
        for p in d.rglob("*"):
            if p.suffix in (".py", ".js", ".json") and p.is_file():
                if needle in p.read_text(encoding="utf-8", errors="ignore").lower():
                    hits.append(str(p.relative_to(root)))
    assert hits == []
