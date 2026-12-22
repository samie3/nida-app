"""Magic fill: one pasted thing (Google Maps link, website, social profile, or a few words) -> a
pre-filled business profile + products/services list. Nothing is saved here; the user reviews it.

Pipeline:
  1. `classify(raw)`: maps | social | website | text (a bare domain counts as a website).
  2. Read the source safely (`safe_fetch`, SSRF guard):
       * maps: follow the short link, read name / address / coordinates from the URL, then the place
         page (meta tags + the strings in its data blob); if a website shows up, read it too.
       * website: the home page + up to 3 likely pages (about / services / products / menu / prices).
       * social: the profile page (Open Graph tags + bio), then the website linked from it if any.
  3. Deterministic extraction first: JSON-LD (LocalBusiness / Organization / Product / Service / Menu),
     Open Graph, meta description, headings, tel: / wa.me links, schema.org opening hours.
  4. The org's LLM chain (key pool with rotation, `app.ai.providers.complete_json`) turns the text into
     the same JSON shape. Arabic output when the screen is Arabic, else the page's own language.
     Guards: a phone or a price from the AI is kept only if its digits are in the source text.
  5. Without a working AI key the deterministic result is returned with `notice`
     (`no_ai_key` / `ai_unavailable`) so the screen can link to the keys page.
"""

from __future__ import annotations

import html as htmllib
import json
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, unquote_plus, urljoin, urlsplit

from app.services import safe_fetch
from app.services.phone import normalize_phone

DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
_DAY_ALIASES = {
    "su": "sun", "sun": "sun", "sunday": "sun",
    "mo": "mon", "mon": "mon", "monday": "mon",
    "tu": "tue", "tue": "tue", "tues": "tue", "tuesday": "tue",
    "we": "wed", "wed": "wed", "wednesday": "wed",
    "th": "thu", "thu": "thu", "thur": "thu", "thurs": "thu", "thursday": "thu",
    "fr": "fri", "fri": "fri", "friday": "fri",
    "sa": "sat", "sat": "sat", "saturday": "sat",
    "الأحد": "sun", "الاحد": "sun", "الإثنين": "mon", "الاثنين": "mon", "الثلاثاء": "tue",
    "الأربعاء": "wed", "الاربعاء": "wed", "الخميس": "thu", "الجمعة": "fri", "السبت": "sat",
}  # fmt: skip
_SCHEMA_DAY_ORDER = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]  # schema.org "Mo-Fr" ranges
SOCIAL_HOSTS = (
    "instagram.com", "tiktok.com", "x.com", "twitter.com", "facebook.com", "fb.com", "snapchat.com",
    "linktr.ee", "linkedin.com", "youtube.com", "threads.net",
)  # fmt: skip
NOT_A_WEBSITE = (
    "google.", "gstatic.com", "googleapis.com", "ggpht.com", "googleusercontent.com", "goo.gl", "g.page",
    "schema.org", "w3.org", "cdninstagram.com", "fbcdn.net", "apple.com", "play.google", "whatsapp.com",
    "wa.me", "gmail.com", "youtube.com", "youtu.be", "doubleclick.net", "gravatar.com", "wordpress.org",
    "cloudflare.com", "jquery.com", "bootstrapcdn.com", "facebook.net", "tiktokcdn.com", "twimg.com",
    "share.google",
) + SOCIAL_HOSTS  # fmt: skip
PAGE_HINTS = re.compile(
    r"about|services?|products?|menu|prices?|pricing|packages?|offers?|shop|store|catalog|treatments?|"
    r"من-?نحن|عن-?نا|خدمات|منتجات|المنيو|قائمة|الأسعار|اسعار|باقات|عروض|المتجر",
    re.I,
)
# Link-preview fetchers get the place / profile summary (name · address) that chat apps show; the
# full pages need JavaScript. Same purpose here: a preview of a link the user pasted.
PREVIEW_UA = "facebookexternalhit/1.1 (compatible; NidaBot/1.0; +link preview)"
GENERIC_TITLES = re.compile(
    r"^(google maps|خرائط google|خرائط جوجل|instagram|tiktok|x|twitter|facebook|snapchat|linktree|"
    r"log ?in|sign ?in|login|تسجيل الدخول)\b",
    re.I,
)
LOGIN_WALL = re.compile(r"log ?in|sign ?in|تسجيل الدخول|/accounts/login|/login", re.I)
TOTAL_DEADLINE = 22.0  # seconds for all fetches together
TEXT_PER_PAGE = 5000
_URL_RE = re.compile(r"https?://[^\s\"'<>\\)]+", re.I)
_DOMAIN_RE = re.compile(
    r"^(?:www\.)?[a-z0-9\u0600-\u06ff-]+(?:\.[a-z0-9\u0600-\u06ff-]+)+(?:[/?#].*)?$", re.I
)
_PHONE_RE = re.compile(r"(?:\+|00)?\d[\d\s\-().\u00a0]{6,}\d")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


class MagicFillError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------------------- 1. classify
def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _host_is(host: str, domains: tuple[str, ...] | str) -> bool:
    domains = (domains,) if isinstance(domains, str) else domains
    return any(host == d or host.endswith("." + d) for d in domains)


def is_maps_url(url: str) -> bool:
    h = _host(url)
    path = urlsplit(url).path if h else ""
    if h in ("maps.app.goo.gl", "g.page", "maps.google.com") or h.startswith("maps.google."):
        return True
    if h == "goo.gl" and path.startswith("/maps"):
        return True
    if h == "g.co" and path.startswith("/kgs"):
        return True
    if h == "share.google":
        return True
    return bool(re.fullmatch(r"google\.[a-z.]{2,6}", h)) and path.startswith("/maps")


def is_social_url(url: str) -> bool:
    return _host_is(_host(url), SOCIAL_HOSTS)


def classify(raw: str) -> tuple[str, str]:
    """Return (kind, value): kind = maps | social | website | text. URLs come back with a scheme."""
    text = (raw or "").strip()
    if not text:
        raise MagicFillError("magic_fill_empty")
    m = _URL_RE.search(text)
    url = m.group(0).rstrip(".,،") if m else ""
    if not url and " " not in text and _DOMAIN_RE.match(text) and not text.startswith("@"):
        url = "https://" + text
    if not url:
        return "text", text[:2000]
    if is_maps_url(url):
        return "maps", url
    if is_social_url(url):
        return "social", url
    return "website", url


# ---------------------------------------------------------------------------- 2. Google Maps URL parsing
def parse_maps_url(url: str) -> dict:
    """Name / query / coordinates / ids that a full Google Maps URL carries (no network)."""
    out: dict = {}
    try:
        parts = urlsplit(url)
    except ValueError:
        return out
    path = unquote(parts.path)
    m = re.search(r"/maps/place/([^/@]+)", path)
    if m:
        out["name"] = unquote_plus(m.group(1)).replace("+", " ").strip()
    m = re.search(r"/maps/search/([^/@]+)", path)
    if m and "name" not in out:
        out["query"] = unquote_plus(m.group(1)).strip()
    qs = parse_qs(parts.query)
    for key in ("q", "query"):
        if qs.get(key) and "query" not in out:
            out["query"] = qs[key][0].strip()
    if qs.get("cid"):
        out["cid"] = qs["cid"][0]
    if qs.get("ftid"):
        out["ftid"] = qs["ftid"][0]
    m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", path) or re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", path)
    if m:
        out["lat"], out["lng"] = float(m.group(1)), float(m.group(2))
    q = out.get("query", "")
    if q and re.fullmatch(r"-?\d+\.\d+,\s*-?\d+\.\d+", q):  # coordinates only, not a name
        lat, lng = (float(x) for x in q.split(","))
        out.setdefault("lat", lat)
        out.setdefault("lng", lng)
        out.pop("query")
    return out


# ---------------------------------------------------------------------------- 3. HTML extraction
class _Html(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: dict[str, str] = {}
        self.headings: list[str] = []
        self.text: list[str] = []
        self.links: list[tuple[str, str]] = []  # (href, anchor text)
        self.ld: list[str] = []
        self._skip = 0
        self._in_ld = False
        self._in_title = False
        self._heading: str | None = None
        self._buf = ""
        self._a: str | None = None
        self._a_text = ""

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._in_ld, self._buf = True, ""
            return
        if tag in ("script", "style", "noscript", "svg", "template", "iframe"):
            self._skip += 1
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"][:1000]
        elif tag == "title":
            self._in_title = True
        elif tag in ("h1", "h2", "h3"):
            self._heading, self._buf = tag, ""
        elif tag == "a" and a.get("href"):
            self._a, self._a_text = a["href"], ""
        elif tag in ("br", "p", "li", "div", "tr", "section"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self.ld.append(self._buf)
            self._in_ld, self._buf = False, ""
            return
        if tag in ("script", "style", "noscript", "svg", "template", "iframe") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == self._heading:
            h = re.sub(r"\s+", " ", self._buf).strip()
            if h and len(self.headings) < 25:
                self.headings.append(h[:200])
            self._heading = None
        elif tag == "a" and self._a is not None:
            if len(self.links) < 400:
                self.links.append((self._a, re.sub(r"\s+", " ", self._a_text).strip()[:80]))
            self._a = None

    def handle_data(self, data):
        if self._in_ld:
            self._buf += data
            return
        if self._skip:
            return
        if self._in_title:
            self.title += data
        if self._heading:
            self._buf += data
        if self._a is not None:
            self._a_text += data
        self.text.append(data)


@dataclass
class PageData:
    url: str
    title: str = ""
    meta: dict = field(default_factory=dict)
    headings: list = field(default_factory=list)
    text: str = ""
    links: list = field(default_factory=list)
    ld: list = field(default_factory=list)  # parsed JSON-LD nodes (flattened)


def _flatten_ld(node, out: list, depth: int = 0) -> None:
    """Every typed node, nested ones too (a Menu inside a Restaurant, a Product inside an Offer)."""
    if depth > 8 or len(out) > 300:
        return
    if isinstance(node, list):
        for x in node:
            _flatten_ld(x, out, depth + 1)
    elif isinstance(node, dict):
        if "@type" in node:
            out.append(node)
        for k, v in node.items():
            if k != "@context" and isinstance(v, dict | list):
                _flatten_ld(v, out, depth + 1)


def parse_html(html: str, url: str) -> PageData:
    p = _Html()
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001, S110 - broken HTML: keep what was read
        pass
    nodes: list = []
    for raw in p.ld:
        raw = raw.strip().strip(";")
        try:
            _flatten_ld(json.loads(raw), nodes)
        except ValueError:
            try:  # some sites leave raw newlines inside strings
                _flatten_ld(json.loads(re.sub(r"[\r\n\t]+", " ", raw)), nodes)
            except ValueError:
                continue
    text = re.sub(r"[ \t\u00a0]+", " ", "".join(p.text))
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return PageData(
        url=url,
        title=re.sub(r"\s+", " ", p.title).strip()[:300],
        meta=p.meta,
        headings=p.headings,
        text=text,
        links=[(urljoin(url, h), t) for h, t in p.links if not h.startswith(("javascript:", "#"))],
        ld=nodes,
    )


def _types(node: dict) -> list[str]:
    t = node.get("@type") or []
    return [str(x) for x in (t if isinstance(t, list) else [t])]


_BUSINESS_HINT = re.compile(
    r"Organization|Business|Store|Restaurant|Cafe|Clinic|Dentist|Physician|Hospital|Hotel|Shop|Agency|"
    r"Salon|Spa|Center|Office|School|College|Bakery|Gym|Place|Attorney|Dealer|Service$",
    re.I,
)


def _s(v) -> str:
    if isinstance(v, dict):
        v = v.get("name") or v.get("@value") or v.get("text") or ""
    if isinstance(v, list):
        v = v[0] if v else ""
    return htmllib.unescape(re.sub(r"\s+", " ", str(v or ""))).strip()


def _address(v) -> str:
    if isinstance(v, list):
        return "، ".join(a for a in (_address(x) for x in v) if a)
    if isinstance(v, dict):
        parts = [
            _s(v.get(k)) for k in ("streetAddress", "addressLocality", "addressRegion", "addressCountry")
        ]
        return ", ".join(x for x in parts if x)
    return _s(v)


def _expand_days(spec: str) -> list[str]:
    spec = spec.strip().lower()
    if "-" in spec:
        a, b = (x.strip() for x in spec.split("-", 1))
        da, db = _DAY_ALIASES.get(a), _DAY_ALIASES.get(b)
        if not da or not db:
            return []
        i, j = _SCHEMA_DAY_ORDER.index(da), _SCHEMA_DAY_ORDER.index(db)
        idx = list(range(i, j + 1)) if i <= j else list(range(i, 7)) + list(range(0, j + 1))
        return [_SCHEMA_DAY_ORDER[k] for k in idx]
    d = _DAY_ALIASES.get(spec)
    return [d] if d else []


def _hhmm(v: str) -> str | None:
    v = str(v or "").strip().translate(_ARABIC_DIGITS)[:5]
    m = _TIME_RE.match(v)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def parse_opening_hours(value) -> dict:
    """schema.org openingHours ("Mo-Fr 09:00-17:00", list) -> {day: [open, close]}."""
    out: dict = {}
    text = " ; ".join(str(x) for x in value) if isinstance(value, list) else str(value or "")
    pat = r"([A-Za-z]{2,9}(?:\s*[-,]\s*[A-Za-z]{2,9})*)\s+(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})"
    for m in re.finditer(pat, text):
        o, c = _hhmm(m.group(2)), _hhmm(m.group(3))
        if not (o and c):
            continue
        for chunk in m.group(1).split(","):
            for d in _expand_days(chunk):
                out[d] = [o, c]
    return out


def parse_hours_spec(value) -> dict:
    out: dict = {}
    for spec in value if isinstance(value, list) else [value]:
        if not isinstance(spec, dict):
            continue
        o, c = _hhmm(spec.get("opens", "")), _hhmm(spec.get("closes", ""))
        if not (o and c):
            continue
        days = spec.get("dayOfWeek") or []
        for d in days if isinstance(days, list) else [days]:
            key = _DAY_ALIASES.get(str(d).rsplit("/", 1)[-1].lower())
            if key:
                out[key] = [o, "23:59" if c == "00:00" and o == "00:00" else c]
    return out


def full_week(hours: dict) -> dict:
    """Days with hours keep them; the rest are closed (null). Empty input stays empty."""
    clean = {}
    for d, v in (hours or {}).items():
        if d in DAYS and isinstance(v, list | tuple) and len(v) == 2:
            o, c = _hhmm(v[0]), _hhmm(v[1])
            if o and c:
                clean[d] = [o, c]
    if not clean:
        return {}
    return {d: clean.get(d) for d in DAYS}


def _price(offers) -> tuple[str, str]:
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict):
        return "", ""
    p = offers.get("price") or offers.get("lowPrice") or ""
    if not p and isinstance(offers.get("priceSpecification"), dict):
        p = offers["priceSpecification"].get("price", "")
    return str(p), _s(offers.get("priceCurrency"))


def _product(node: dict) -> dict | None:
    name = _s(node.get("name"))
    if not name:
        return None
    price, cur = _price(node.get("offers"))
    return {
        "name": name[:200],
        "description": _s(node.get("description"))[:500],
        "price": price,
        "currency": cur,
    }


def deterministic(pages: list[PageData]) -> dict:
    """Everything we can read without AI: JSON-LD first, then Open Graph / meta / title / links."""
    res: dict = {
        "name": "",
        "description": "",
        "phones": [],
        "website": "",
        "locations": [],
        "hours": {},
        "products": [],
    }
    seen_products: set[str] = set()

    def add_product(p: dict | None) -> None:
        if p and p["name"].lower() not in seen_products and len(res["products"]) < 40:
            seen_products.add(p["name"].lower())
            res["products"].append(p)

    for page in pages:
        for node in page.ld:
            types = _types(node)
            if any(t in ("Product", "Service", "MenuItem", "Course") for t in types):
                add_product(_product(node))
            if any(t == "Offer" for t in types) and isinstance(node.get("itemOffered"), dict):
                add_product(_product({**node["itemOffered"], "offers": node}))
            for sec in (
                (node.get("hasMenuSection") or []) if isinstance(node.get("hasMenuSection"), list) else []
            ):
                for item in sec.get("hasMenuItem") or [] if isinstance(sec, dict) else []:
                    if isinstance(item, dict):
                        add_product(_product(item))
            catalog = node.get("hasOfferCatalog")
            if isinstance(catalog, dict):
                for el in catalog.get("itemListElement") or []:
                    if isinstance(el, dict):
                        inner = el.get("itemOffered") if isinstance(el.get("itemOffered"), dict) else el
                        add_product(_product({**inner, "offers": el.get("offers") or el}))
            if not any(_BUSINESS_HINT.search(t) for t in types) or any(
                t in ("WebSite", "WebPage") for t in types
            ):
                continue
            res["name"] = res["name"] or _s(node.get("name"))
            res["description"] = res["description"] or _s(node.get("description"))
            tel = _s(node.get("telephone"))
            if tel:
                res["phones"].append(tel)
            if not res["website"] and _s(node.get("url")).startswith("http"):
                res["website"] = _s(node.get("url"))
            addr = _address(node.get("address"))
            if addr and addr not in res["locations"]:
                res["locations"].append(addr)
            for loc in node.get("location") or [] if isinstance(node.get("location"), list) else []:
                a = _address(loc.get("address")) if isinstance(loc, dict) else ""
                if a and a not in res["locations"]:
                    res["locations"].append(a)
            hours = parse_hours_spec(node.get("openingHoursSpecification")) or parse_opening_hours(
                node.get("openingHours")
            )
            if hours and not res["hours"]:
                res["hours"] = hours
        m = page.meta
        res["name"] = res["name"] or _s(m.get("og:site_name")) or _s(m.get("og:title")) or page.title
        res["description"] = res["description"] or _s(m.get("description")) or _s(m.get("og:description"))
        for href, _t in page.links:
            if href.lower().startswith("tel:"):
                res["phones"].append(unquote(href[4:]))
            elif _host(href) in ("wa.me", "api.whatsapp.com"):
                digits = (
                    re.sub(r"\D", "", urlsplit(href).path)
                    or (parse_qs(urlsplit(href).query).get("phone") or [""])[0]
                )
                if digits:
                    res["phones"].append("+" + digits.lstrip("+"))
    res["hours"] = full_week(res["hours"])
    res["name"] = re.split(r"\s+[|\-–—·]\s+", res["name"])[0].strip()[:200] if res["name"] else ""
    res["description"] = res["description"][:1500]
    return res


def candidate_pages(page: PageData, limit: int = 3) -> list[str]:
    """Up to `limit` same-site pages that likely list what the business offers."""
    base = _host(page.url)
    scored: dict[str, int] = {}
    for href, text in page.links:
        if _host(href) != base or not href.startswith("http"):
            continue
        clean = href.split("#", 1)[0].rstrip("/")
        if clean == page.url.rstrip("/") or re.search(
            r"\.(jpg|jpeg|png|gif|pdf|zip|webp|svg|mp4)$", clean, re.I
        ):
            continue
        path = unquote(urlsplit(clean).path)
        score = (3 if PAGE_HINTS.search(path) else 0) + (2 if PAGE_HINTS.search(text or "") else 0)
        if score and path.count("/") <= 3:
            scored[clean] = max(scored.get(clean, 0), score)
    return [u for u, _ in sorted(scored.items(), key=lambda kv: (-kv[1], len(kv[0])))[:limit]]


def external_website(text_or_links, exclude_host: str = "") -> str:
    """First link that looks like the business's own website (not Google, social, CDN...)."""
    urls = text_or_links if isinstance(text_or_links, list) else _URL_RE.findall(text_or_links)
    for u in urls:
        u = htmllib.unescape(u).rstrip(".,;")
        if "/url?q=" in u:
            u = unquote(parse_qs(urlsplit(u).query).get("q", [""])[0])
        h = _host(u)
        if not h or h == exclude_host or any(x in h for x in NOT_A_WEBSITE):
            continue
        if re.search(r"\.(js|css|png|jpg|jpeg|gif|svg|webp|woff2?|ico)(\?|$)", u, re.I):
            continue
        parts = urlsplit(u)
        return f"{parts.scheme}://{parts.netloc}/"
    return ""


def maps_strings(html: str, limit: int = 500) -> list[str]:
    """Readable strings from a Google Maps place page's data blob (name, address, phone, hours...)."""
    blob = (
        html.replace("\\u003d", "=").replace("\\u0026", "&").replace("\\u003c", "<").replace("\\u003e", ">")
    )
    blob = blob.replace('\\"', '"').replace("\\/", "/")
    out: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r'"([^"\\]{3,160})"', blob):
        s = m.group(1).strip()
        if s in seen or s.startswith(("0x", "/", "http", "data:")) or re.fullmatch(r"[\w\-.:=+/]{20,}", s):
            continue
        if re.fullmatch(r"[A-Za-z0-9_\-]+", s) and not re.search(r"\d{2}", s):
            continue  # internal identifiers / css names
        seen.add(s)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _decode_escapes(s: str) -> str:
    try:
        return json.loads(f'"{s}"') if "\\u" in s else s
    except ValueError:
        return s


# ---------------------------------------------------------------------------- 4. AI extraction
SYSTEM = """You turn public information about ONE business into a profile for its phone/chat assistant.
Return ONLY a JSON object:
{"name": "", "description": "",
 "products": [{"name": "", "description": "", "price": null, "currency": ""}],
 "phone": "", "website": "", "locations": [""],
 "hours": {"sun": ["09:00","17:00"] or null, "mon": ..., "tue": ..., "wed": ...,
           "thu": ..., "fri": ..., "sat": ...},
 "tone": ""}
Rules:
- Use only facts in the sources. Unknown -> "" / [] / null. Never invent prices, phones, hours or branches.
- description: 2-3 short sentences: what they offer, for whom, what stands out (as the owner would
  tell a new employee).
- products: the products/services/menu items/packages they sell (max 25), name + one short line; price as a
  number only if written in the sources, with its currency code (SAR for ريال / ر.س / SR).
- hours: 24h "HH:MM"; a day they are closed = null; if hours are unknown return {}.
- locations: branch addresses or areas (city, district), max 10.
- tone: a short suggestion for how the assistant should talk, fitting this business (max 12 words).
- {lang}
"""
LANG_AR = (
    "Write every text value in natural everyday Saudi Arabic (simple, friendly; not formal MSA), keeping "
    "brand and product proper names as written."
)
LANG_PAGE = "Write text values in the same language as the sources."
WORDS_NOTE = (
    "\nThe source is only a few words the owner typed about the business: write name/description/tone from "
    "them; leave products, phone, hours and locations empty unless the words state them."
)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", str(s or "").translate(_ARABIC_DIGITS))


def _in_source(value: str, source_digits: str, min_len: int = 7) -> bool:
    d = _digits(value)
    if len(d) < min_len:
        return False
    return d[-min_len:] in source_digits


def _price_in_source(price, source_text: str) -> Decimal | None:
    try:
        p = Decimal(str(price).replace(",", "").translate(_ARABIC_DIGITS))
    except (InvalidOperation, ValueError):
        return None
    if p < 0 or p > 10_000_000:
        return None
    norm = source_text.translate(_ARABIC_DIGITS).replace(",", "").replace("٬", "")
    whole = str(int(p)) if p == int(p) else f"{p.normalize()}"
    if not re.search(rf"(?<![\d.]){re.escape(whole)}(?![\d])", norm):
        return None
    return p.quantize(Decimal("0.01"))


def ai_extract(db, sources: dict, locale: str, words_only: bool) -> dict:
    from app.ai.providers import complete_json

    system = SYSTEM.replace("{lang}", LANG_AR if locale == "ar" else LANG_PAGE)
    if words_only:
        system += WORDS_NOTE
    return complete_json(db, system, json.dumps(sources, ensure_ascii=False)[:24000], operation="magic_fill")


def _has_llm_key(db) -> bool:
    """Is any text-AI key saved (maybe cooling down)? Keys are never deleted on quota, only rested."""
    from sqlalchemy import select

    from app.ai.providers import LLM_CALLERS
    from app.models import ApiKey

    return (
        db.execute(select(ApiKey.id).where(ApiKey.provider.in_(list(LLM_CALLERS))).limit(1)).first()
        is not None
    )


# ---------------------------------------------------------------------------- 5. orchestration
@dataclass
class Reader:
    """Fetches with one overall deadline; remembers every URL read."""

    deadline: float = field(default_factory=lambda: time.monotonic() + TOTAL_DEADLINE)
    urls: list = field(default_factory=list)

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def page(self, url: str, **kw) -> safe_fetch.Page:
        if self.left() < 1:
            raise safe_fetch.FetchFailed("timeout")
        p = safe_fetch.fetch(url, timeout=min(8.0, self.left()), **kw)
        self.urls.append(p.url)
        return p


def _read_site(reader: Reader, url: str, first: safe_fetch.Page | None = None) -> list[PageData]:
    home = first or reader.page(url)
    pages = [parse_html(home.text, home.url)]
    for extra in candidate_pages(pages[0]):
        if reader.left() < 2:
            break
        try:
            p = reader.page(extra, max_bytes=800_000)
        except (safe_fetch.FetchFailed, safe_fetch.UnsafeUrl):
            continue
        pages.append(parse_html(p.text, p.url))
    return pages


def _page_source(p: PageData) -> dict:
    return {
        "url": p.url,
        "title": p.title,
        "meta": {
            k: v
            for k, v in p.meta.items()
            if k in ("description", "og:title", "og:description", "og:site_name", "name", "keywords")
        },
        "headings": p.headings[:15],
        "text": p.text[:TEXT_PER_PAGE],
        "structured": p.ld[:8],
    }


def gather(kind: str, value: str, reader: Reader, locale: str = "ar") -> tuple[list[PageData], dict, str]:
    """Read the source. Returns (pages, extra source data for the AI, the source's own url)."""
    extra: dict = {}
    if kind == "text":
        return [], {"owner_words": value}, ""
    if kind == "maps":
        full = value
        info = parse_maps_url(value)
        if not (info.get("name") or info.get("query") or info.get("cid")):
            full = safe_fetch.resolve_redirects(value, timeout=min(6.0, reader.left()))
            reader.urls.append(full)
            info = parse_maps_url(full)
        extra["maps_link"] = info
        if not is_maps_url(full) and _host(full):  # a g.page link can land on the business's own site
            return _read_site(reader, full), extra, full
        page = None
        try:
            sep = "&" if "?" in full else "?"
            page = reader.page(
                full + f"{sep}hl={'ar' if locale == 'ar' else 'en'}",
                headers={"Cookie": "CONSENT=YES+", "User-Agent": PREVIEW_UA},
                max_bytes=2_500_000,
            )
        except (safe_fetch.FetchFailed, safe_fetch.UnsafeUrl):
            if not info:
                raise
        pages: list[PageData] = []
        if page is not None:
            pd = parse_html(page.text, page.url)
            pd.ld = []  # Google's own markup, not the business's
            pages.append(pd)
            strings = [_decode_escapes(s) for s in maps_strings(page.text)]
            extra["maps_place"] = {
                "meta": {
                    k: v
                    for k, v in pd.meta.items()
                    if k in ("og:title", "og:description", "description", "name")
                },
                "strings": strings[:400],
            }
            site = external_website(
                page.text.replace("\\u003d", "=").replace("\\u0026", "&").replace("\\/", "/")
            )
            extra["maps_website"] = site
            if site and reader.left() > 3:
                try:
                    pages += _read_site(reader, site)
                except (safe_fetch.FetchFailed, safe_fetch.UnsafeUrl):
                    pass
        return pages, extra, full
    if kind == "social":
        page = reader.page(value, headers={"User-Agent": PREVIEW_UA})
        pd = parse_html(page.text, page.url)
        title = _s(pd.meta.get("og:title")) or pd.title
        if (
            not title
            or GENERIC_TITLES.match(title.replace("\u2022", "").strip())
            or LOGIN_WALL.search(page.url)
        ):
            raise MagicFillError("magic_fill_social_wall")  # the platform hid the profile behind a login
        pd.ld = [n for n in pd.ld if any(_BUSINESS_HINT.search(t) for t in _types(n))]
        pages = [pd]
        raw = page.text.replace("\\/", "/").replace("\\u0026", "&")
        m = re.search(r'"external_url"\s*:\s*"([^"]+)"', raw)
        # Only the profile's own link / bio: links around the page belong to the platform.
        bio = " ".join(pd.meta.get(k, "") for k in ("og:description", "description"))
        site = m.group(1) if m else external_website(bio, exclude_host=_host(page.url))
        extra["social_website"] = site
        if site and reader.left() > 3:
            try:
                pages += _read_site(reader, site)
            except (safe_fetch.FetchFailed, safe_fetch.UnsafeUrl):
                pass
        return pages, extra, page.url
    return _read_site(reader, value), extra, value


def _social_name(title: str) -> str:
    t = re.sub(r"\s*\(@[\w.]+\).*$", "", title or "")
    t = re.sub(r"\s*[|•·-]\s*(Instagram|TikTok|X|Facebook|Snapchat|Linktree).*$", "", t, flags=re.I)
    return t.strip()


def _maps_name_address(extra: dict) -> tuple[str, str]:
    place = (extra.get("maps_place") or {}).get("meta") or {}
    title = _s(place.get("og:title") or place.get("name"))
    name, addr = "", ""
    if GENERIC_TITLES.match(title):
        title = ""
    if "·" in title:
        name, addr = (x.strip() for x in title.split("·", 1))
    elif title:
        name = title
    info = extra.get("maps_link") or {}
    return name or info.get("name") or info.get("query") or "", addr


def run(db, raw: str, locale: str, phone_region: str | None = None) -> dict:
    kind, value = classify(raw)
    reader = Reader()
    try:
        pages, extra, source_url = gather(kind, value, reader, locale)
    except safe_fetch.UnsafeUrl as exc:
        raise MagicFillError(
            "magic_fill_blocked" if exc.code == "private_address" else "magic_fill_bad_link"
        ) from exc
    except safe_fetch.FetchFailed as exc:
        raise MagicFillError("magic_fill_unreachable") from exc

    # The Maps page itself is Google's markup: read the business from the website pages only.
    det = deterministic(pages[1:] if kind == "maps" and pages else pages)
    if kind == "maps":
        n, a = _maps_name_address(extra)
        det["name"] = n or det["name"]
        if a and a not in det["locations"]:
            det["locations"].insert(0, a)
        det["website"] = det["website"] or extra.get("maps_website", "")
        strings = (extra.get("maps_place") or {}).get("strings") or []
        for s in strings:
            if re.fullmatch(r"(?:\+|0)[\d\s\-]{7,18}", s.translate(_ARABIC_DIGITS)):
                det["phones"].append(s)
                break
    elif kind == "social":
        det["name"] = _social_name(det["name"]) or det["name"]
        det["website"] = extra.get("social_website") or det["website"]
    elif kind == "website":
        parts = urlsplit(pages[0].url if pages else value)
        det["website"] = det["website"] or f"{parts.scheme}://{parts.netloc}/"
    else:  # a few words
        det["description"] = value[:1500]
        det["phones"] += _PHONE_RE.findall(value)

    # Source text for the AI and for the "is it really in the source?" checks.
    source = {
        "kind": kind,
        "url": source_url,
        **{k: v for k, v in extra.items() if v},
        "pages": [_page_source(p) for p in pages[:4]],
    }
    source_text = json.dumps(source, ensure_ascii=False)
    source_digits = _digits(source_text)

    mode, notice, ai = "basic", None, {}
    if kind == "text" or pages or extra.get("maps_link"):
        try:
            ai = ai_extract(db, source, locale, words_only=(kind == "text"))
            mode = "ai"
        except Exception as exc:  # noqa: BLE001 - no key / provider down / bad JSON: keep the basics
            from app.key_manager import AllProvidersFailed

            notice = "ai_unavailable"
            if isinstance(exc, AllProvidersFailed) and not exc.attempts and not _has_llm_key(db):
                notice = "no_ai_key"

    region = phone_region or None
    phone = ""
    for cand in det["phones"]:
        phone = normalize_phone(cand, region) or ""
        if phone:
            break
    if not phone and ai.get("phone") and _in_source(str(ai["phone"]), source_digits):
        phone = normalize_phone(str(ai["phone"]), region) or ""

    website = det["website"]
    if (
        not website
        and isinstance(ai.get("website"), str)
        and ai["website"].startswith("http")
        and _host(ai["website"]) in source_text
    ):
        website = ai["website"]
    if website and any(x in _host(website) for x in NOT_A_WEBSITE):
        website = ""

    hours = det["hours"] or full_week(ai.get("hours") if isinstance(ai.get("hours"), dict) else {})

    products = []
    raw_products = (
        ai.get("products") if isinstance(ai.get("products"), list) and ai.get("products") else det["products"]
    )
    seen: set[str] = set()
    for p in raw_products[:25]:
        if not isinstance(p, dict) or not _s(p.get("name")):
            continue
        name = _s(p["name"])[:200]
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        desc = _s(p.get("description"))[:500]
        price = _price_in_source(p.get("price"), source_text) if p.get("price") not in (None, "") else None
        cur = (_s(p.get("currency")) or "SAR").upper()
        if price is not None and cur not in ("SAR", "SR", "ر.س", "ريال"):
            desc = (desc + " " if desc else "") + f"({price.normalize()} {cur})"
            price = None
        products.append(
            {"name": name, "description": desc, "price_sar": str(price) if price is not None else None}
        )

    locations = (
        [str(x).strip()[:200] for x in (ai.get("locations") or []) if str(x).strip()]
        if isinstance(ai.get("locations"), list)
        else []
    )
    for loc in det["locations"]:
        if loc not in locations:
            locations.append(loc[:200])

    fields = {
        "name": (_s(ai.get("name")) or det["name"])[:200],
        "description": (_s(ai.get("description")) or det["description"])[:5000],
        "phone": phone,
        "website": website[:300],
        "locations": locations[:10],
        "hours": hours,
        "tone": _s(ai.get("tone"))[:200],
    }
    if kind == "text" and not fields["description"]:
        fields["description"] = value[:1500]
    for k in ("name",):
        if GENERIC_TITLES.match(fields[k]):
            fields[k] = ""
    filled = [k for k, v in fields.items() if v]
    # A Maps link only shares the name and address: suggest pasting the website for the rest.
    tip = "add_website" if kind in ("maps", "social") and not fields["website"] and not products else None
    if not filled and not products:
        raise MagicFillError("magic_fill_nothing")
    return {
        "kind": kind,
        "mode": mode,
        "notice": notice,
        "tip": tip,
        "fields": fields,
        "filled": filled,
        "products": products,
        "sources": list(dict.fromkeys(reader.urls))[:6],
    }
