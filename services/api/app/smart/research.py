"""6.5: pre-call research. Public *business* information only, summarised, stored in contact memory.

Pluggable providers: each is `fn(ctx: ResearchInput) -> dict | None` registered in `PROVIDERS`.
Built in (free):
  * "company": what the CRM already knows (company name, industry, website, city).
  * "website": fetches the company's public website (one page, robots.txt respected, private
    addresses refused) and keeps the title, description and a few headings.
Paid sources can be added later as more providers (per org, through Integrations & Keys).

PDPL rules built in:
  * Off by default (Smart upgrades → Research). Admins switch it on per company.
  * Individuals are not researched: free-mail addresses (gmail, hotmail, ...) and contacts without a
    company or website are skipped. Health sectors (clinic, hospital) are skipped entirely.
  * A contact can opt out (`custom.no_research = true`).
  * Only a short summary + hooks are kept (no raw pages), with the source URL and an expiry date.
    Deleting the contact deletes the research (ON DELETE CASCADE).
"""

import ipaddress
import json
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models import Company, Contact, ContactMemory, ContactResearch, Org, SmartSettings

FREE_MAIL = {
    "gmail.com",
    "googlemail.com",
    "hotmail.com",
    "outlook.com",
    "live.com",
    "yahoo.com",
    "icloud.com",
    "me.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "msn.com",
    "mail.com",
    "yandex.com",
}
SENSITIVE_SECTORS = {"clinic", "hospital", "health", "healthcare", "medical", "dental", "pharmacy"}
MAX_BYTES = 600_000
USER_AGENT = "NidaResearchBot/1.0 (+business info before a sales call)"


@dataclass
class ResearchInput:
    contact: Contact
    company: Company | None
    website: str  # normalised https URL or ""


# ---------------------------------------------------------------------------- fetching (safe)
class UnsafeUrl(Exception):
    pass


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
        if ip.is_unspecified:
            return False
    return True


def safe_get(url: str, timeout: float = 8.0, host_check: Callable[[str], bool] = _public_host) -> str:
    """GET a public page: http(s) only, no private/internal addresses, ≤3 redirects, ≤600 KB."""
    for _ in range(4):
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise UnsafeUrl("scheme")
        if not host_check(parsed.hostname):
            raise UnsafeUrl("private_address")
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as c:
            with c.stream("GET", url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"}) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return body.decode(r.encoding or "utf-8", errors="replace")
    raise UnsafeUrl("too_many_redirects")


def robots_allows(fetch: Callable[[str], str], url: str) -> bool:
    p = urlparse(url)
    try:
        txt = fetch(f"{p.scheme}://{p.netloc}/robots.txt")
    except Exception:  # noqa: BLE001 - no robots.txt = allowed
        return True
    applies, path = False, p.path or "/"
    for raw in txt.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            applies = v == "*" or "nida" in v.lower()
        elif k == "disallow" and applies and v and path.startswith(v):
            return False
    return True


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.meta: dict[str, str] = {}
        self.headings: list[str] = []
        self.paragraphs: list[str] = []
        self._tag = ""
        self._skip = 0
        self._buf = ""

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        if tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key in ("description", "og:description", "og:title", "og:site_name", "keywords"):
                self.meta[key] = a.get("content", "")[:500]
        if tag in ("title", "h1", "h2", "p"):
            self._tag, self._buf = tag, ""

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1
        if tag == self._tag:
            text = re.sub(r"\s+", " ", self._buf).strip()
            if text:
                if tag == "title":
                    self.title = text[:200]
                elif tag in ("h1", "h2") and len(self.headings) < 8:
                    self.headings.append(text[:160])
                elif tag == "p" and len(self.paragraphs) < 6 and len(text) > 40:
                    self.paragraphs.append(text[:400])
            self._tag = ""

    def handle_data(self, data):
        if self._tag and not self._skip:
            self._buf += data


def parse_page(html: str) -> dict:
    p = _Page()
    try:
        p.feed(html[:MAX_BYTES])
    except Exception:  # noqa: BLE001, S110 - broken HTML: keep what we have
        pass
    return {
        "title": p.title or p.meta.get("og:title", ""),
        "description": p.meta.get("description") or p.meta.get("og:description", ""),
        "site_name": p.meta.get("og:site_name", ""),
        "headings": p.headings,
        "paragraphs": p.paragraphs,
    }


# ---------------------------------------------------------------------------- providers
def company_provider(inp: ResearchInput) -> dict | None:
    c = inp.company
    data = {}
    if c is not None:
        data = {"company": c.name, "industry": c.industry, "website": c.website}
    if inp.contact.city:
        data["city"] = inp.contact.city
    data = {k: v for k, v in data.items() if v}
    return {"data": data, "url": ""} if data else None


FETCH: Callable[[str], str] = safe_get  # tests replace this


def website_provider(inp: ResearchInput) -> dict | None:
    if not inp.website:
        return None
    if not robots_allows(FETCH, inp.website):
        return {"skipped": "robots"}
    page = parse_page(FETCH(inp.website))
    if not (page["title"] or page["description"] or page["paragraphs"]):
        return None
    return {"page": page, "url": inp.website}


PROVIDERS: dict[str, Callable[[ResearchInput], dict | None]] = {
    "company": company_provider,
    "website": website_provider,
}


# ---------------------------------------------------------------------------- orchestration
def website_for(contact: Contact, company: Company | None) -> str:
    raw = (company.website if company else "") or str((contact.custom or {}).get("website") or "")
    if not raw and contact.email and "@" in contact.email:
        domain = contact.email.split("@", 1)[1].lower()
        if domain not in FREE_MAIL:
            raw = domain
    raw = raw.strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    p = urlparse(raw)
    return f"{p.scheme}://{p.netloc}{p.path or '/'}" if p.netloc else ""


def skip_reason(org: Org, settings: SmartSettings, contact: Contact, company: Company | None) -> str | None:
    if not settings.enrichment_enabled:
        return "disabled"
    if (org.sector or "").lower() in SENSITIVE_SECTORS:
        return "sensitive_sector"
    if (contact.custom or {}).get("no_research"):
        return "opted_out"
    if company is None and not website_for(contact, company):
        return "individual"
    return None


SUMMARY_SYSTEM = (
    "You prepare a sales caller in 20 seconds. From public business info, return JSON: "
    '{"summary": "2 short sentences about the business", "category": "...", '
    '"size_hint": "small|medium|large|unknown", "hooks": ["up to 3 short conversation openers"]}. '
    "Business facts only. Never include personal data about individuals. Write in {lang}."
)


def _summarise(db: Session, org: Org, parts: dict) -> dict:
    page = (parts.get("website") or {}).get("page") or {}
    data = (parts.get("company") or {}).get("data") or {}
    fallback = {
        "summary": " ".join(x for x in [page.get("title", ""), page.get("description", "")] if x)[:400]
        or ", ".join(f"{k}: {v}" for k, v in data.items())[:400],
        "category": data.get("industry", ""),
        "size_hint": "unknown",
        "hooks": [h for h in page.get("headings", [])[:2]],
        "mode": "basic",
    }
    try:
        from app.ai.providers import complete_json

        lang = "Arabic" if (org.locale or "ar") == "ar" else "English"
        out = complete_json(
            db,
            SUMMARY_SYSTEM.replace("{lang}", lang),
            json.dumps({"crm": data, "website": page}, ensure_ascii=False)[:6000],
            operation="research",
        )
        return {
            "summary": str(out.get("summary", ""))[:600] or fallback["summary"],
            "category": str(out.get("category", ""))[:120],
            "size_hint": str(out.get("size_hint", "unknown"))[:16],
            "hooks": [str(h)[:200] for h in (out.get("hooks") or [])][:3],
            "mode": "ai",
        }
    except Exception:  # noqa: BLE001 - no AI key or provider down: keep the plain summary
        return fallback


def research_contact(db: Session, org: Org, settings: SmartSettings, contact: Contact, now: datetime):
    company = db.get(Company, contact.company_id) if contact.company_id else None
    row = db.execute(
        select(ContactResearch).where(ContactResearch.contact_id == contact.id)
    ).scalar_one_or_none()
    if row is None:
        row = ContactResearch(contact_id=contact.id)
        db.add(row)
    reason = skip_reason(org, settings, contact, company)
    if reason:
        row.status, row.skip_reason, row.fetched_at = "skipped", reason, now
        row.expires_at = now + timedelta(days=30)
        return row
    inp = ResearchInput(contact=contact, company=company, website=website_for(contact, company))
    parts, sources, errors = {}, [], []
    for name in settings.enrichment_providers or ["company", "website"]:
        fn = PROVIDERS.get(name)
        if fn is None:
            continue
        try:
            res = fn(inp)
        except Exception as exc:  # noqa: BLE001 - one source failing must not stop the others
            errors.append(f"{name}: {type(exc).__name__}")
            continue
        if res and "skipped" not in res:
            parts[name] = res
            sources.append({"provider": name, "url": res.get("url", ""), "fetched_at": now.isoformat()})
    if not parts:
        row.status = "failed" if errors else "skipped"
        row.skip_reason = None if errors else "nothing_found"
        row.error = "; ".join(errors)[:500] or None
        row.fetched_at, row.expires_at = now, now + timedelta(days=7)
        return row
    s = _summarise(db, org, parts)
    data = (parts.get("company") or {}).get("data") or {}
    row.status, row.skip_reason, row.error = "done", None, "; ".join(errors)[:500] or None
    row.summary, row.hooks = s["summary"], s["hooks"]
    row.data = {
        "company": data.get("company", ""),
        "category": s["category"] or data.get("industry", ""),
        "size_hint": s["size_hint"],
        "website": inp.website,
        "mode": s["mode"],
    }
    row.sources = sources
    row.fetched_at = now
    row.expires_at = now + timedelta(days=max(1, settings.enrichment_retention_days))
    _store_in_memory(db, contact, row)
    return row


def _store_in_memory(db: Session, contact: Contact, row: ContactResearch) -> None:
    mem = db.execute(select(ContactMemory).where(ContactMemory.contact_id == contact.id)).scalar_one_or_none()
    if mem is None:
        mem = ContactMemory(contact_id=contact.id, summary="", facts=[])
        db.add(mem)
    facts = [f for f in (mem.facts or []) if not (isinstance(f, dict) and f.get("type") == "research")]
    text = row.summary
    if row.hooks:
        text += " | " + " · ".join(row.hooks)
    facts.append({"type": "research", "text": text[:800], "at": (row.fetched_at or clock.now()).isoformat()})
    mem.facts = facts


def purge_expired(db: Session, now: datetime) -> int:
    rows = list(
        db.execute(
            select(ContactResearch).where(
                ContactResearch.expires_at.is_not(None), ContactResearch.expires_at < now
            )
        ).scalars()
    )
    for r in rows:
        mem = db.execute(
            select(ContactMemory).where(ContactMemory.contact_id == r.contact_id)
        ).scalar_one_or_none()
        if mem is not None:
            mem.facts = [
                f for f in (mem.facts or []) if not (isinstance(f, dict) and f.get("type") == "research")
            ]
        db.delete(r)
    return len(rows)


def prompt_block(db: Session, contact_id) -> str:
    row = db.execute(
        select(ContactResearch).where(ContactResearch.contact_id == contact_id)
    ).scalar_one_or_none()
    if row is None or row.status != "done" or not row.summary:
        return ""
    hooks = "".join(f"\n- {h}" for h in row.hooks or [])
    return (
        "Pre-call research (public business info; use it lightly and naturally, never read it out,"
        " and never say you researched them):\n"
        + row.summary
        + (f"\nPossible openers:{hooks}" if hooks else "")
    )
