"""Fetch a public web page safely (SSRF guard) for features that read a link the user pasted.

Rules, checked on the first URL and again on every redirect hop:
  * http / https only, no user:password@ in the URL, ports 80 / 443 / 8080 / 8443 only.
  * The host name is resolved once and EVERY address must be public (`is_global`): loopback,
    private (10/8, 172.16/12, 192.168/16, fc00::/7), link-local (169.254/16 incl. the cloud metadata
    address, fe80::/10), carrier-grade NAT (100.64/10), multicast, reserved and IPv4-mapped forms of
    these are refused. Names like `localhost` / `metadata.google.internal` are refused outright.
  * The request is sent to the address we checked (DNS pinned: Host header + TLS SNI keep the real
    name), so a second DNS answer cannot point the connection somewhere private (DNS rebinding).
  * At most `max_redirects` hops, `max_bytes` read, `timeout` seconds per request; HTML/text only.

Tests set `TRANSPORT` (an httpx.MockTransport) and `RESOLVER` so no network is used.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

ALLOWED_PORTS = {80, 443, 8080, 8443}
BLOCKED_NAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
    "instance-data",
}
TEXT_TYPES = ("text/html", "application/xhtml", "text/plain", "application/json", "application/ld+json")
USER_AGENT = "Mozilla/5.0 (compatible; NidaBot/1.0; +link preview for a business profile)"

# Swapped in tests.
TRANSPORT: httpx.BaseTransport | None = None


class UnsafeUrl(Exception):
    """The link is not allowed (bad scheme, private address, ...). `code` says why."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class FetchFailed(Exception):
    """The page could not be read (network, timeout, HTTP error, not a web page)."""

    def __init__(self, code: str, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


def _system_resolve(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise FetchFailed("dns") from exc
    return list(dict.fromkeys(info[4][0] for info in infos))


RESOLVER: Callable[[str], list[str]] = _system_resolve


def is_public_ip(raw: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            ip = mapped
        elif ip.teredo:
            return False
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast:
        return False
    if ip.is_reserved or ip.is_unspecified:
        return False
    return bool(ip.is_global)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


@dataclass
class Target:
    url: str  # the URL as the user/site gave it (normalised)
    host: str
    port: int
    ip: str


def check_url(url: str) -> Target:
    """Validate a URL and resolve it to one public address. Raises UnsafeUrl / FetchFailed."""
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise UnsafeUrl("bad_url") from exc
    scheme = (parts.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise UnsafeUrl("scheme")
    if parts.username or parts.password:
        raise UnsafeUrl("userinfo")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or len(host) > 253:
        raise UnsafeUrl("bad_url")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeUrl("bad_url") from exc
    if port not in ALLOWED_PORTS:
        raise UnsafeUrl("port")
    if host in BLOCKED_NAMES or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise UnsafeUrl("private_address")
    if _is_ip(host):  # a literal IP in the URL
        addrs = [host]
    else:
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise UnsafeUrl("bad_url") from exc
        if not re.fullmatch(r"[a-z0-9.-]+", host) or host in BLOCKED_NAMES:
            raise UnsafeUrl("bad_url")
        # Numeric shorthands (127.1, 2130706433, 0x7f.0.0.1) are IPs in disguise: never resolve them.
        last = host.rsplit(".", 1)[-1]
        if last.isdigit() or last.startswith("0x") or re.fullmatch(r"[0-9x.]+", host):
            raise UnsafeUrl("private_address")
        addrs = RESOLVER(host)
    if not addrs:
        raise FetchFailed("dns")
    if not all(is_public_ip(a) for a in addrs):
        raise UnsafeUrl("private_address")
    clean = urlunsplit((scheme, parts.netloc.lower(), parts.path or "/", parts.query, ""))
    return Target(url=clean, host=host, port=port, ip=addrs[0])


def _pinned_url(t: Target) -> str:
    parts = urlsplit(t.url)
    ip = f"[{t.ip}]" if ":" in t.ip else t.ip
    default = 443 if parts.scheme == "https" else 80
    netloc = ip if t.port == default else f"{ip}:{t.port}"
    return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))


@dataclass
class Page:
    url: str  # final URL after redirects (with the real host name)
    status: int
    content_type: str
    text: str
    redirects: list[str]


def _decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.I)
    enc = m.group(1) if m else None
    if not enc:
        head = body[:2048].decode("ascii", errors="ignore")
        m2 = re.search(r"<meta[^>]+charset=[\"']?([\w-]+)", head, re.I)
        enc = m2.group(1) if m2 else "utf-8"
    try:
        return body.decode(enc, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch(
    url: str,
    *,
    timeout: float = 8.0,
    max_bytes: int = 1_500_000,
    max_redirects: int = 5,
    headers: dict | None = None,
) -> Page:
    """GET a public page following redirects safely. Raises UnsafeUrl or FetchFailed."""
    hops: list[str] = []
    send_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
        "Accept-Language": "ar,en;q=0.8",
        **(headers or {}),
    }
    with httpx.Client(
        timeout=timeout, follow_redirects=False, trust_env=False, transport=TRANSPORT, verify=True
    ) as client:
        for _ in range(max_redirects + 1):
            t = check_url(url)
            req_headers = {**send_headers, "Host": t.host if t.port in (80, 443) else f"{t.host}:{t.port}"}
            try:
                with client.stream(
                    "GET", _pinned_url(t), headers=req_headers, extensions={"sni_hostname": t.host}
                ) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        loc = r.headers.get("location")
                        if not loc:
                            raise FetchFailed("http", r.status_code)
                        hops.append(t.url)
                        url = urljoin(t.url, loc)
                        continue
                    if r.status_code >= 400:
                        raise FetchFailed("http", r.status_code)
                    ctype = r.headers.get("content-type", "text/html").lower()
                    if not any(ctype.startswith(x) for x in TEXT_TYPES):
                        raise FetchFailed("not_a_page", r.status_code)
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) >= max_bytes:
                            body = body[:max_bytes]
                            break
                    return Page(
                        url=t.url,
                        status=r.status_code,
                        content_type=ctype,
                        text=_decode(body, ctype),
                        redirects=hops,
                    )
            except httpx.TimeoutException as exc:
                raise FetchFailed("timeout") from exc
            except httpx.HTTPError as exc:
                raise FetchFailed("network") from exc
    raise FetchFailed("too_many_redirects")


def resolve_redirects(url: str, *, timeout: float = 6.0, max_redirects: int = 6) -> str:
    """Follow a short link (maps.app.goo.gl, ...) and return where it ends (reads at most 32 KB)."""
    with httpx.Client(
        timeout=timeout, follow_redirects=False, trust_env=False, transport=TRANSPORT
    ) as client:
        for _ in range(max_redirects + 1):
            t = check_url(url)
            try:
                with client.stream(
                    "GET",
                    _pinned_url(t),
                    headers={"User-Agent": USER_AGENT, "Host": t.host},
                    extensions={"sni_hostname": t.host},
                ) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        url = urljoin(t.url, r.headers["location"])
                        continue
                    head = b""
                    for chunk in r.iter_bytes():
                        head += chunk
                        if len(head) > 32_000:
                            break
            except httpx.TimeoutException as exc:
                raise FetchFailed("timeout") from exc
            except httpx.HTTPError as exc:
                raise FetchFailed("network") from exc
            # Some short links answer 200 with a meta refresh instead of a 30x.
            text = head.decode("utf-8", errors="replace")
            m = re.search(r"""<meta[^>]+http-equiv=["']?refresh[^>]+url=([^"'>]+)""", text, re.I)
            if m:
                url = urljoin(t.url, m.group(1).strip().replace("&amp;", "&"))
                continue
            return t.url
    raise FetchFailed("too_many_redirects")
