"""One SMTP connection helper for every email Nida sends (customer messages, key tests, platform mail).

* Security follows the port unless set: 465 -> implicit SSL, anything else -> STARTTLS (587/25/2525).
  "none" is allowed only when chosen explicitly (local test servers).
* Errors are turned into short codes the web app explains with a fix, e.g. Gmail's 535 means
  "use an App Password" (`smtp_app_password`).
"""

from __future__ import annotations

import smtplib
import socket
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from app.key_manager.errors import ProviderError

GMAIL_HOSTS = ("smtp.gmail.com", "smtp.googlemail.com")
MICROSOFT_HOSTS = ("smtp.office365.com", "smtp-mail.outlook.com", "smtp.live.com")


@dataclass
class SmtpConfig:
    host: str
    port: int
    security: str  # ssl | starttls | none
    username: str
    password: str
    from_address: str
    from_name: str = ""


def security_for(port: int, explicit: str | None = None) -> str:
    value = (explicit or "").strip().lower()
    if value in ("ssl", "starttls", "none"):
        return value
    if value == "tls":  # people often call implicit SSL "TLS"
        return "ssl"
    return "ssl" if port == 465 else "starttls"


def config_from(key: str, config: dict) -> SmtpConfig:
    """Build the connection settings from a saved `smtp` key (password) and its config."""
    config = config or {}
    host = (config.get("host") or "").strip()
    if not host:
        raise ProviderError("bad_request", "smtp_host_missing")
    try:
        port = int(str(config.get("port") or 587).strip())
    except ValueError as exc:
        raise ProviderError("bad_request", "smtp_port_invalid") from exc
    user = (config.get("username") or config.get("from_address") or "").strip()
    from_addr = (config.get("from_address") or user).strip()
    return SmtpConfig(
        host=host,
        port=port,
        security=security_for(port, config.get("security")),
        username=user,
        password=key or "",
        from_address=from_addr,
        from_name=(config.get("from_name") or "").strip(),
    )


def error_code(exc: BaseException, host: str) -> tuple[str, str]:
    """(ProviderError kind, short code the web app translates) for an SMTP failure."""
    h = host.lower()
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        detail = (exc.smtp_error or b"").decode("utf-8", "replace").lower()
        if h in GMAIL_HOSTS or h.endswith(".gmail.com") or "application-specific password" in detail:
            return "auth", "smtp_app_password"
        if h in MICROSOFT_HOSTS or "basic authentication is disabled" in detail:
            return "auth", "smtp_microsoft_auth"
        return "auth", "smtp_auth"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "bad_request", "smtp_sender_refused"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "bad_request", "smtp_recipient_refused"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return "bad_request", "smtp_tls"
    if isinstance(exc, (ssl.SSLError, smtplib.SMTPServerDisconnected)):
        return "server", "smtp_tls"
    if isinstance(exc, socket.gaierror):
        return "bad_request", "smtp_host"
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionRefusedError)):
        return "timeout", "smtp_connect"
    if isinstance(exc, OSError):
        return "network", "smtp_connect"
    return "server", "smtp_error"


@contextmanager
def session(cfg: SmtpConfig, timeout: float = 20) -> Iterator[smtplib.SMTP]:
    """An open, logged-in SMTP connection. Every failure is raised as ProviderError(kind, code)."""
    try:
        ctx = ssl.create_default_context()
        if cfg.security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=timeout, context=ctx)
        else:
            server = smtplib.SMTP(cfg.host, cfg.port, timeout=timeout)
    except (OSError, smtplib.SMTPException) as exc:
        kind, code = error_code(exc, cfg.host)
        raise ProviderError(kind, code) from exc
    try:
        with server:
            if cfg.security == "starttls":
                server.starttls(context=ctx)
            if cfg.username and cfg.password:
                server.login(cfg.username, cfg.password)
            yield server
    except ProviderError:
        raise
    except (OSError, smtplib.SMTPException) as exc:
        kind, code = error_code(exc, cfg.host)
        raise ProviderError(kind, code) from exc
