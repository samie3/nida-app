"""Outbound URL guard for URLs a company types in (webhooks, alert targets, booking webhooks).

Only http(s) to public internet addresses: the host is resolved and EVERY address it resolves to must be
public, so a webhook can not reach the server itself, the private network or the cloud metadata service
(169.254.169.254 / fd00:ec2::254). Redirects are not followed (a public URL could redirect inside).
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.request
from collections.abc import Callable
from urllib.parse import urlsplit

BLOCKED_HOSTNAMES = {"localhost", "metadata", "metadata.google.internal", "metadata.goog"}


class UnsafeURL(ValueError):
    """The URL is not an http(s) URL to a public internet address."""


def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv6Address) and ip.sixtofour is not None:
        ip = ip.sixtofour
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global  # also 100.64.0.0/10 (carrier NAT) and other special ranges
    )


def check_public_url(url: str, resolver: Callable | None = None) -> str:
    """Return the URL when it is safe to call, else raise `UnsafeURL` (reason in the message)."""
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURL("bad_url") from exc
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL("scheme_not_allowed")
    host = (parts.hostname or "").strip().rstrip(".").lower()
    if not host:
        raise UnsafeURL("no_host")
    if host in BLOCKED_HOSTNAMES or host.endswith((".localhost", ".internal", ".local")):
        raise UnsafeURL("private_address")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        addresses = [literal]
    else:
        try:
            infos = (resolver or socket.getaddrinfo)(
                host, port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP
            )
        except (OSError, UnicodeError) as exc:
            raise UnsafeURL("does_not_resolve") from exc
        addresses = []
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0].split("%", 1)[0]))
            except (ValueError, IndexError, TypeError) as exc:
                raise UnsafeURL("bad_address") from exc
        if not addresses:
            raise UnsafeURL("does_not_resolve")
    for ip in addresses:
        if not _ip_is_public(ip):
            raise UnsafeURL("private_address")
    return raw


def is_public_url(url: str, resolver: Callable | None = None) -> bool:
    try:
        check_public_url(url, resolver)
    except UnsafeURL:
        return False
    return True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        return None  # a redirect comes back as an HTTPError with its 3xx code


_OPENER = urllib.request.build_opener(_NoRedirect)


def safe_urlopen(req: urllib.request.Request, timeout: float):
    """`urlopen` for a typed-in URL: checked right before the call, redirects not followed."""
    check_public_url(req.full_url)
    return _OPENER.open(req, timeout=timeout)
