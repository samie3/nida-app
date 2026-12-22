"""Magic fill: SSRF guard, Google Maps link parsing, JSON-LD extraction, the endpoint (no live network)."""

import json

import httpx
import pytest

from app.ai import providers
from app.crypto import encrypt
from app.key_manager import CallResult
from app.models import ApiKey, ProductService
from app.services import magic_fill as mf
from app.services import safe_fetch
from tests.helpers import add_user, login, make_org

PUBLIC_IP = "93.184.216.34"

RESTAURANT_HTML = """<!doctype html><html lang="ar"><head>
<title>مطعم البيت | الرياض</title>
<meta name="description" content="مطعم شعبي في الرياض">
<meta property="og:site_name" content="مطعم البيت">
<script type="application/ld+json">
{"@context": "https://schema.org", "@graph": [
 {"@type": "WebSite", "name": "Site"},
 {"@type": "Restaurant", "name": "مطعم البيت", "description": "أكل بيت سعودي",
  "telephone": "011 234 5678",
  "address": {"@type": "PostalAddress", "streetAddress": "طريق الملك فهد", "addressLocality": "الرياض"},
  "openingHoursSpecification": [
    {"@type": "OpeningHoursSpecification", "dayOfWeek": ["https://schema.org/Sunday", "Monday"],
     "opens": "12:00", "closes": "23:00"},
    {"@type": "OpeningHoursSpecification", "dayOfWeek": "Friday", "opens": "16:00", "closes": "23:30"}],
  "hasMenu": {"@type": "Menu", "hasMenuSection": [{"@type": "MenuSection", "hasMenuItem": [
    {"@type": "MenuItem", "name": "كبسة لحم", "description": "مع رز بشاور",
     "offers": {"@type": "Offer", "price": "55", "priceCurrency": "SAR"}},
    {"@type": "MenuItem", "name": "مندي دجاج", "offers": {"price": 35}}]}]}}
]}
</script></head><body><h1>مطعم البيت</h1><p>أهلًا فيكم</p>
<a href="/menu">المنيو</a> <a href="/about-us">من نحن</a> <a href="/blog/post-1">مدونة</a>
<a href="https://other.example/x">x</a> <a href="tel:+966112345678">اتصل</a>
<a href="https://wa.me/966501234567">واتساب</a>
</body></html>"""

MENU_HTML = (
    "<html><body><h2>المنيو</h2><ul><li>كبسة لحم 55 ريال</li><li>مندي دجاج 35 ريال</li></ul></body></html>"
)
ABOUT_HTML = "<html><body><h1>من نحن</h1><p>من ٢٠١٠ نطبخ أكل البيت.</p></body></html>"


def _resolver(host: str) -> list[str]:
    return {"evil.test": ["10.0.0.5"], "rebind.test": [PUBLIC_IP, "127.0.0.1"]}.get(host, [PUBLIC_IP])


@pytest.fixture
def net(monkeypatch):
    """Fake internet keyed by Host header. Returns the routes dict and the list of requests seen."""
    routes: dict[str, httpx.Response | object] = {}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        key = f"{request.headers['host']}{request.url.raw_path.decode()}"
        resp = routes.get(key) or routes.get(key.split("?", 1)[0])
        if resp is None:
            return httpx.Response(404, text="nope")
        return resp() if callable(resp) else resp

    monkeypatch.setattr(safe_fetch, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(safe_fetch, "RESOLVER", _resolver)
    return routes, seen


def html(body: str) -> httpx.Response:
    return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})


# ---------------------------------------------------------------------------- SSRF guard
@pytest.mark.parametrize(
    "ip,ok",
    [
        ("93.184.216.34", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("172.16.5.4", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),  # cloud metadata
        ("100.64.0.1", False),  # carrier-grade NAT
        ("0.0.0.0", False),  # noqa: S104
        ("::1", False),
        ("fe80::1", False),
        ("fd00:ec2::254", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:169.254.169.254", False),
        ("224.0.0.1", False),
        ("not-an-ip", False),
    ],
)
def test_public_ip(ip, ok):
    assert safe_fetch.is_public_ip(ip) is ok


@pytest.mark.parametrize(
    "url,code",
    [
        ("file:///etc/passwd", "scheme"),
        ("ftp://example.com/", "scheme"),
        ("gopher://example.com/", "scheme"),
        ("http://user:pw@example.com/", "userinfo"),
        ("http://example.com:22/", "port"),
        ("http://localhost/", "private_address"),
        ("http://metadata.google.internal/", "private_address"),
        ("http://printer.local/", "private_address"),
        ("http://169.254.169.254/latest/meta-data/", "private_address"),
        ("http://[::1]/", "private_address"),
        ("http://127.1/", "private_address"),
        ("http://2130706433/", "private_address"),
        ("http://0x7f.0.0.1/", "private_address"),
        ("http://evil.test/", "private_address"),  # name resolves to a private address
        ("http://rebind.test/", "private_address"),  # one of the answers is private
    ],
)
def test_check_url_blocks(monkeypatch, url, code):
    monkeypatch.setattr(safe_fetch, "RESOLVER", _resolver)
    with pytest.raises(safe_fetch.UnsafeUrl) as e:
        safe_fetch.check_url(url)
    assert e.value.code == code


def test_check_url_allows_public(monkeypatch):
    monkeypatch.setattr(safe_fetch, "RESOLVER", _resolver)
    t = safe_fetch.check_url("https://Example.com/a?b=1#frag")
    assert (t.host, t.port, t.ip) == ("example.com", 443, PUBLIC_IP)
    assert t.url == "https://example.com/a?b=1"


def test_fetch_pins_the_checked_address(net):
    routes, seen = net
    routes["shop.example/"] = html("<title>hi</title>")
    page = safe_fetch.fetch("https://shop.example/")
    assert page.text == "<title>hi</title>" and page.url == "https://shop.example/"
    req = seen[0]
    assert req.url.host == PUBLIC_IP  # connects to the address we checked...
    assert req.headers["host"] == "shop.example"  # ...while keeping the real name
    assert req.extensions["sni_hostname"] == "shop.example"


def test_redirect_to_private_address_is_blocked(net):
    routes, _ = net
    routes["shop.example/"] = httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"})
    with pytest.raises(safe_fetch.UnsafeUrl):
        safe_fetch.fetch("https://shop.example/")


def test_redirect_loop_and_limits(net):
    routes, _ = net
    routes["loop.example/"] = httpx.Response(302, headers={"location": "/"})
    with pytest.raises(safe_fetch.FetchFailed) as e:
        safe_fetch.fetch("https://loop.example/", max_redirects=3)
    assert e.value.code == "too_many_redirects"
    routes["big.example/"] = html("x" * 50_000)
    assert len(safe_fetch.fetch("https://big.example/", max_bytes=1000).text) == 1000
    routes["img.example/"] = httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
    with pytest.raises(safe_fetch.FetchFailed) as e:
        safe_fetch.fetch("https://img.example/")
    assert e.value.code == "not_a_page"
    with pytest.raises(safe_fetch.FetchFailed) as e:
        safe_fetch.fetch("https://missing.example/")
    assert e.value.code == "http" and e.value.status == 404


# ---------------------------------------------------------------------------- classify + Maps links
@pytest.mark.parametrize(
    "raw,kind",
    [
        ("https://maps.app.goo.gl/AbC123xyz", "maps"),
        ("شوف موقعنا https://maps.app.goo.gl/AbC123xyz", "maps"),
        ("https://www.google.com/maps/place/Al+Baik/@24.7,46.6,17z", "maps"),
        ("https://maps.google.com/?cid=123456", "maps"),
        ("https://goo.gl/maps/xyz", "maps"),
        ("https://www.google.com.sa/maps/place/X", "maps"),
        ("https://www.google.com/search?q=x", "website"),
        ("https://www.instagram.com/albaik/", "social"),
        ("https://x.com/albaik", "social"),
        ("albaik.com", "website"),
        ("www.example.sa/menu", "website"),
        ("مطعم مندي في الرياض", "text"),
        ("@albaik", "text"),
    ],
)
def test_classify(raw, kind):
    assert mf.classify(raw)[0] == kind


def test_classify_empty():
    with pytest.raises(mf.MagicFillError):
        mf.classify("   ")


def test_parse_maps_place_url():
    url = (
        "https://www.google.com/maps/place/%D9%85%D8%B7%D8%B9%D9%85+%D8%A7%D9%84%D8%A8%D9%8A%D8%AA/"
        "@24.7136,46.6753,17z/data=!3m1!4b1!4m6!3m5!1s0x0:0x1!8m2!3d24.7140!4d46.6760"
    )
    out = mf.parse_maps_url(url)
    assert out["name"] == "مطعم البيت"
    assert (out["lat"], out["lng"]) == (24.714, 46.676)  # the pin (!3d!4d), not the camera (@)


def test_parse_maps_query_and_coords():
    assert (
        mf.parse_maps_url("https://maps.google.com/maps?q=Kingdom+Centre,+Riyadh")["query"]
        == "Kingdom Centre, Riyadh"
    )
    out = mf.parse_maps_url("https://maps.google.com/?q=24.7,46.6&cid=987")
    assert "query" not in out and out["lat"] == 24.7 and out["cid"] == "987"


def test_short_maps_link_is_followed(net):
    routes, _ = net
    routes["maps.app.goo.gl/AbC123"] = httpx.Response(
        302, headers={"location": "https://www.google.com/maps/place/Cafe+Najd/@24.1,46.2,15z?entry=ttu"}
    )
    final = safe_fetch.resolve_redirects("https://maps.app.goo.gl/AbC123")
    assert mf.parse_maps_url(final)["name"] == "Cafe Najd"


# ---------------------------------------------------------------------------- deterministic extraction
def test_jsonld_extraction():
    page = mf.parse_html(RESTAURANT_HTML, "https://bait.example/")
    d = mf.deterministic([page])
    assert d["name"] == "مطعم البيت"
    assert d["description"] == "أكل بيت سعودي"
    assert d["phones"][0] == "011 234 5678" and "+966501234567" in d["phones"]
    assert d["locations"] == ["طريق الملك فهد, الرياض"]
    assert d["hours"]["sun"] == ["12:00", "23:00"] and d["hours"]["mon"] == ["12:00", "23:00"]
    assert d["hours"]["fri"] == ["16:00", "23:30"] and d["hours"]["sat"] is None
    names = {p["name"]: p for p in d["products"]}
    assert names["كبسة لحم"]["price"] == "55" and names["كبسة لحم"]["currency"] == "SAR"
    assert "مندي دجاج" in names


def test_opening_hours_strings():
    h = mf.full_week(mf.parse_opening_hours(["Su-Th 09:00-23:00", "Fr 16:00-23:00"]))
    assert h["sun"] == h["thu"] == ["09:00", "23:00"] and h["fri"] == ["16:00", "23:00"] and h["sat"] is None
    assert mf.parse_opening_hours("Mo,We 10:00-14:00") == {
        "mon": ["10:00", "14:00"],
        "wed": ["10:00", "14:00"],
    }
    assert mf.full_week({"sun": ["9:00", "17:00"], "mon": ["bad", "x"]}) == {
        "sun": ["09:00", "17:00"], "mon": None, "tue": None, "wed": None, "thu": None, "fri": None, "sat": None
    }  # fmt: skip


def test_open_graph_fallback_and_candidate_pages():
    page = mf.parse_html(
        RESTAURANT_HTML.replace("application/ld+json", "text/plain"), "https://bait.example/"
    )
    d = mf.deterministic([page])
    assert d["name"] == "مطعم البيت" and d["description"] == "مطعم شعبي في الرياض"
    assert mf.candidate_pages(page) == ["https://bait.example/menu", "https://bait.example/about-us"]


def test_external_website_skips_google_and_social():
    text = 'x "https://www.gstatic.com/a.js" "https://instagram.com/x" "https://www.google.com/url?q=https://bait.example/home&sa=U" '
    assert mf.external_website(text) == "https://bait.example/"


# ---------------------------------------------------------------------------- the endpoint
def _owner():
    org_id, _ = make_org("Bait", "owner@bait.example")
    return org_id, login("owner@bait.example")


def _add_key(org_id):
    from tests.calls_helpers import scoped

    with scoped(org_id) as db:
        db.add(ApiKey(provider="gemini", encrypted_key=encrypt("fake-key-1234"), key_hint="1234"))
        db.commit()


@pytest.fixture
def site(net):
    routes, seen = net
    routes["bait.example/"] = html(RESTAURANT_HTML)
    routes["bait.example/menu"] = html(MENU_HTML)
    routes["bait.example/about-us"] = html(ABOUT_HTML)
    return routes, seen


def test_website_without_ai_key_returns_basics(client, site):
    _org_id, c = _owner()
    r = c.post("/workspace/magic-fill", json={"input": "bait.example", "locale": "ar"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["kind"] == "website" and out["mode"] == "basic" and out["notice"] == "no_ai_key"
    f = out["fields"]
    assert f["name"] == "مطعم البيت" and f["phone"] == "+966112345678"
    assert f["website"] == "https://bait.example/" and f["hours"]["sun"] == ["12:00", "23:00"]
    assert {p["name"] for p in out["products"]} == {"كبسة لحم", "مندي دجاج"}
    assert next(p for p in out["products"] if p["name"] == "كبسة لحم")["price_sar"] == "55.00"
    assert out["sources"][:3] == [
        "https://bait.example/",
        "https://bait.example/menu",
        "https://bait.example/about-us",
    ]
    # nothing was saved
    assert c.get("/workspace/products").json() == []
    assert c.get("/workspace/profile").json()["description"] == ""


def test_website_with_ai_uses_key_pool_and_guards_invented_values(client, site, monkeypatch):
    org_id, c = _owner()
    _add_key(org_id)
    seen_prompts: list[tuple[str, str]] = []

    def gemini(key, config, system, user, timeout):
        seen_prompts.append((system, user))
        return CallResult(
            value=json.dumps(
                {
                    "name": "مطعم البيت",
                    "description": "مطعم أكل بيت سعودي في الرياض، كبسة ومندي.",
                    "products": [
                        {"name": "كبسة لحم", "description": "مع رز", "price": 55, "currency": "SAR"},
                        {
                            "name": "جريش",
                            "description": "",
                            "price": 999,
                            "currency": "SAR",
                        },  # price not on the site
                    ],
                    "phone": "0559998877",  # not on the site -> ignored (site phone wins anyway)
                    "hours": {"sun": ["10:00", "20:00"]},
                    "tone": "ودود وبسيط",
                    "locations": ["الرياض - حي العليا"],
                }
            ),
            units=10,
            unit_type="tokens",
        )

    monkeypatch.setitem(providers.LLM_CALLERS, "gemini", gemini)
    out = c.post("/workspace/magic-fill", json={"input": "https://bait.example/", "locale": "ar"}).json()
    assert out["mode"] == "ai" and out["notice"] is None
    assert "Saudi Arabic" in seen_prompts[0][0] and "المنيو" in seen_prompts[0][1]
    f = out["fields"]
    assert f["description"].startswith("مطعم أكل بيت") and f["tone"] == "ودود وبسيط"
    assert f["phone"] == "+966112345678"
    assert f["hours"]["sun"] == ["12:00", "23:00"]  # the site's structured hours beat the AI's guess
    prices = {p["name"]: p["price_sar"] for p in out["products"]}
    assert prices == {"كبسة لحم": "55.00", "جريش": None}
    assert f["locations"][0] == "الرياض - حي العليا" and "طريق الملك فهد, الرياض" in f["locations"]


def test_ai_failure_keeps_basics_and_never_deletes_keys(client, site, monkeypatch):
    from app.key_manager import ProviderError

    org_id, c = _owner()
    _add_key(org_id)

    def gemini(key, config, system, user, timeout):
        raise ProviderError("rate_limit", "quota", status=429)

    monkeypatch.setitem(providers.LLM_CALLERS, "gemini", gemini)
    out = c.post("/workspace/magic-fill", json={"input": "bait.example"}).json()
    assert out["mode"] == "basic" and out["notice"] == "ai_unavailable"
    keys = c.get("/integrations/keys").json()
    assert len(keys) == 1  # the key stays in the pool (cooling down), never deleted


def test_google_maps_short_link(client, net):
    routes, _ = net
    routes["maps.app.goo.gl/AbC"] = httpx.Response(
        302, headers={"location": "https://www.google.com/maps/place/Cafe+Najd/@24.1,46.2,15z"}
    )
    maps_page = (
        '<html><head><meta content="Cafe Najd · Olaya St, Riyadh" property="og:title">'
        '<meta content="★★★★☆ · Coffee shop" property="og:description"></head><body><script>'
        'window.APP_INITIALIZATION_STATE=[["Cafe Najd","+966 11 555 1234","https:\\/\\/najd.example\\/",'
        '"https://www.gstatic.com/x.png"]]</script></body></html>'
    )
    routes["www.google.com/maps/place/Cafe+Najd/@24.1,46.2,15z"] = html(maps_page)
    routes["najd.example/"] = html(
        "<html><head><title>Najd Coffee</title></head><body><p>Specialty coffee.</p></body></html>"
    )
    _org_id, c = _owner()
    out = c.post(
        "/workspace/magic-fill", json={"input": "https://maps.app.goo.gl/AbC", "locale": "en"}
    ).json()
    assert out["kind"] == "maps"
    f = out["fields"]
    assert f["name"] == "Cafe Najd" and f["locations"][0] == "Olaya St, Riyadh"
    assert f["phone"] == "+966115551234" and f["website"] == "https://najd.example/"


def test_few_words_without_key(client):
    _org_id, c = _owner()
    out = c.post("/workspace/magic-fill", json={"input": "مغسلة سيارات متنقلة في جدة ٠٥٠١٢٣٤٥٦٧"}).json()
    assert out["kind"] == "text" and out["notice"] == "no_ai_key"
    assert (
        out["fields"]["description"].startswith("مغسلة سيارات") and out["fields"]["phone"] == "+966501234567"
    )


def test_errors_are_codes(client, net):
    routes, _ = net
    _org_id, c = _owner()
    assert (
        c.post("/workspace/magic-fill", json={"input": "http://169.254.169.254/"}).json()["detail"]
        == "magic_fill_blocked"
    )
    assert (
        c.post("/workspace/magic-fill", json={"input": "http://evil.test/"}).json()["detail"]
        == "magic_fill_blocked"
    )
    assert (
        c.post("/workspace/magic-fill", json={"input": "https://down.example/"}).json()["detail"]
        == "magic_fill_unreachable"
    )
    routes["empty.example/"] = html("<html></html>")
    assert (
        c.post("/workspace/magic-fill", json={"input": "https://empty.example/"}).status_code == 200
    )  # website itself is filled
    assert c.post("/workspace/magic-fill", json={"input": "  "}).status_code == 422


def test_magic_fill_needs_admin_and_login(client):
    org_id, _ = make_org("Bait", "owner@bait.example")
    from app.models import Role

    add_user(org_id, "viewer@bait.example", Role.viewer)
    assert client.post("/workspace/magic-fill", json={"input": "x"}).status_code == 401
    assert login("viewer@bait.example").post("/workspace/magic-fill", json={"input": "x"}).status_code == 403


def test_products_bulk_saves_reviewed_items_once(client):
    org_id, c = _owner()
    items = [{"name": "كبسة لحم", "description": "مع رز", "price_sar": "55.00"}, {"name": "مندي دجاج"}]
    r = c.post("/workspace/products/bulk", json={"items": items})
    assert r.json() == {"created": 2, "skipped": 0}
    r = c.post("/workspace/products/bulk", json={"items": [{"name": "كبسة لحم "}, {"name": "جريش"}]})
    assert r.json() == {"created": 1, "skipped": 1}
    rows = c.get("/workspace/products").json()
    assert [p["name"] for p in rows] == ["كبسة لحم", "مندي دجاج", "جريش"]
    from tests.calls_helpers import scoped

    with scoped(org_id) as db:
        assert {p.source for p in db.query(ProductService).all()} == {"magic_fill"}
    # other companies never see them
    make_org("Other", "owner@other.example")
    assert login("owner@other.example").get("/workspace/products").json() == []


def test_onboarding_business_takes_magic_fill_extras(client):
    _org_id, c = _owner()
    hours = {"sun": ["12:00", "23:00"], "mon": None}
    r = c.put(
        "/onboarding/business",
        json={
            "name": "مطعم البيت",
            "city": "الرياض",
            "tone": "ودود",
            "hours": hours,
            "locations": ["الرياض", "جدة"],
        },
    )
    assert r.status_code == 200, r.text
    p = c.get("/workspace/profile").json()
    assert p["tone"] == "ودود" and p["hours"] == hours and p["locations"] == ["الرياض", "جدة"]


def test_social_login_wall_is_a_clear_error_and_page_links_are_not_followed(client, net):
    routes, seen = net
    wall = (
        '<html><head><meta property="og:title" content="Login &#x2022; Instagram"></head><body>'
        '<a href="https://about.meta.com/">Meta</a></body></html>'
    )
    routes["www.instagram.com/bait/"] = html(wall)
    _org_id, c = _owner()
    assert c.post("/workspace/magic-fill", json={"input": "https://www.instagram.com/bait/"}).json()[
        "detail"
    ] == ("magic_fill_social_wall")
    assert all(r.headers["host"] != "about.meta.com" for r in seen)


def test_social_profile_reads_bio_link(client, site):
    routes, seen = site
    profile = (
        '<html><head><meta property="og:title" content="مطعم البيت (@bait) • Instagram photos and videos">'
        '<meta property="og:description" content="1,000 Followers - أكل بيت https://bait.example/">'
        '</head><body><a href="https://about.meta.com/">Meta</a></body></html>'
    )
    routes["www.instagram.com/bait/"] = html(profile)
    _org_id, c = _owner()
    out = c.post("/workspace/magic-fill", json={"input": "https://www.instagram.com/bait/"}).json()
    assert out["kind"] == "social" and out["fields"]["website"] == "https://bait.example/"
    assert out["fields"]["name"] == "مطعم البيت" and out["tip"] is None
    assert seen[0].headers["user-agent"].startswith("facebookexternalhit")
    assert all(r.headers["host"] != "about.meta.com" for r in seen)


def test_maps_with_generic_title_falls_back_to_the_link_name(client, net):
    routes, _ = net
    routes["www.google.com/maps/place/Kingdom+Centre/@24.7,46.6,17z"] = html(
        '<html><head><meta content="خرائط Google" property="og:title"></head></html>'
    )
    _org_id, c = _owner()
    out = c.post(
        "/workspace/magic-fill",
        json={"input": "https://www.google.com/maps/place/Kingdom+Centre/@24.7,46.6,17z"},
    ).json()
    assert out["fields"]["name"] == "Kingdom Centre" and out["tip"] == "add_website"
