"""Email (SMTP): saved settings really drive sending (SSL vs STARTTLS by port), clear errors, test email."""

import smtplib
import ssl

import pytest

from app.config import get_settings
from app.key_manager.errors import ProviderError
from app.mailer import Mail, SmtpMailer
from app.messaging import smtp as smtp_mod
from app.messaging.channels import FAKE_OUTBOX
from tests.helpers import login, make_org
from tests.test_phase3_messaging import _contact


class FakeServer:
    """Stands in for smtplib.SMTP / SMTP_SSL; records what Nida did with it."""

    log: list = []
    fail_login: smtplib.SMTPException | None = None
    fail_connect: BaseException | None = None
    sent: list = []

    def __init__(self, host, port, timeout=None, context=None, kind="plain"):
        if FakeServer.fail_connect:
            raise FakeServer.fail_connect
        FakeServer.log.append(("connect", kind, host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        FakeServer.log.append(("quit",))

    def starttls(self, context=None):
        FakeServer.log.append(("starttls",))

    def login(self, user, password):
        FakeServer.log.append(("login", user, password))
        if FakeServer.fail_login:
            raise FakeServer.fail_login

    def send_message(self, msg):
        FakeServer.sent.append(msg)


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeServer.log, FakeServer.sent = [], []
    FakeServer.fail_login = FakeServer.fail_connect = None
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: FakeServer(*a, **k, kind="plain"))
    monkeypatch.setattr(smtplib, "SMTP_SSL", lambda *a, **k: FakeServer(*a, **k, kind="ssl"))
    return FakeServer


def _add_smtp(c, host="smtp.gmail.com", port="587", user="me@gmail.com", key="abcd efgh ijkl mnop", **extra):
    r = c.post(
        "/integrations/keys",
        json={
            "provider": "smtp",
            "key": key,
            "label": "Mail",
            "config": {"host": host, "port": port, "username": user, "from_address": "", **extra},
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_security_follows_the_port():
    assert smtp_mod.security_for(465) == "ssl"
    assert smtp_mod.security_for(587) == "starttls"
    assert smtp_mod.security_for(25) == "starttls"
    assert smtp_mod.security_for(587, "SSL") == "ssl"
    assert smtp_mod.security_for(465, "tls") == "ssl"
    assert smtp_mod.security_for(2525, "none") == "none"


def test_error_codes_explain_the_fix():
    gmail = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    assert smtp_mod.error_code(gmail, "smtp.gmail.com") == ("auth", "smtp_app_password")
    ms = smtplib.SMTPAuthenticationError(535, b"5.7.139 basic authentication is disabled")
    assert smtp_mod.error_code(ms, "smtp.office365.com")[1] == "smtp_microsoft_auth"
    assert smtp_mod.error_code(gmail, "mail.example.com")[1] == "smtp_auth"
    assert smtp_mod.error_code(ssl.SSLError("wrong version"), "x")[1] == "smtp_tls"
    import socket

    assert smtp_mod.error_code(socket.gaierror("nope"), "x")[1] == "smtp_host"
    assert smtp_mod.error_code(TimeoutError(), "x")[1] == "smtp_connect"


def test_customer_email_uses_saved_settings_starttls_587(fake_smtp, monkeypatch, at):
    monkeypatch.setattr(get_settings(), "messaging_transport", "live")
    org_id, _ = make_org("Store", "o@store.sa")
    c = login("o@store.sa")
    key = _add_smtp(c, from_name="Store Team")
    assert key["config"]["from_address"] == ""  # filled from the username when sending
    cid = _contact(org_id)
    r = c.post(
        f"/inbox/conversations/{cid}/send", json={"channel": "email", "body": "Hello", "subject": "Hi"}
    )
    assert r.json()["status"] == "sent", r.json()
    assert ("connect", "plain", "smtp.gmail.com", 587) in fake_smtp.log
    assert ("starttls",) in fake_smtp.log
    # The App Password was saved without Google's display spaces.
    assert ("login", "me@gmail.com", "abcdefghijklmnop") in fake_smtp.log
    msg = fake_smtp.sent[-1]
    assert msg["From"] == "Store Team <me@gmail.com>" and msg["To"] == "lead@example.com"
    assert not FAKE_OUTBOX.items


def test_customer_email_uses_ssl_on_465(fake_smtp, monkeypatch, at):
    monkeypatch.setattr(get_settings(), "messaging_transport", "live")
    org_id, _ = make_org("Store", "o@store.sa")
    c = login("o@store.sa")
    _add_smtp(c, host="smtp.hostinger.com", port="465", user="info@store.sa", key="S3cret-pass!")
    cid = _contact(org_id)
    r = c.post(
        f"/inbox/conversations/{cid}/send", json={"channel": "email", "body": "Hello", "subject": "Hi"}
    )
    assert r.json()["status"] == "sent"
    assert ("connect", "ssl", "smtp.hostinger.com", 465) in fake_smtp.log
    assert ("starttls",) not in fake_smtp.log
    assert fake_smtp.sent[-1]["From"] == "Store <info@store.sa>"  # company name by default


def test_send_test_email_ok_and_gmail_app_password_error(fake_smtp):
    make_org("Store", "o@store.sa")
    c = login("o@store.sa")
    cfg = {"host": "smtp.gmail.com", "port": "587", "username": "me@gmail.com"}
    r = c.post("/integrations/smtp/test", json={"config": cfg, "password": "abcd efgh ijkl mnop"})
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["to"] == "o@store.sa"
    assert fake_smtp.sent[-1]["To"] == "o@store.sa" and fake_smtp.sent[-1]["From"] == "me@gmail.com"

    fake_smtp.fail_login = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    r = c.post("/integrations/smtp/test", json={"config": cfg, "password": "my-normal-password"})
    assert r.json() == {"ok": False, "code": "smtp_app_password", "to": "o@store.sa"}
    assert "my-normal-password" not in r.text


def test_send_test_email_with_saved_key_and_errors(fake_smtp):
    make_org("Store", "o@store.sa")
    c = login("o@store.sa")
    key = _add_smtp(c, host="mail.store.sa", user="info@store.sa", key="S3cret-pass!")
    fake_smtp.fail_connect = ConnectionRefusedError()
    r = c.post("/integrations/smtp/test", json={"key_id": key["id"], "to": "x@y.sa"}).json()
    assert r == {"ok": False, "code": "smtp_connect", "to": "x@y.sa"}
    k = next(k for k in c.get("/integrations/keys").json() if k["id"] == key["id"])
    assert "smtp_connect" in k["last_error"]
    fake_smtp.fail_connect = None
    assert c.post("/integrations/smtp/test", json={"key_id": key["id"]}).json()["ok"] is True
    assert ("login", "info@store.sa", "S3cret-pass!") in fake_smtp.log
    assert c.post("/integrations/smtp/test", json={"config": {"host": "h"}}).status_code == 422


def test_key_test_button_reports_the_code(fake_smtp):
    make_org("Store", "o@store.sa")
    c = login("o@store.sa")
    key = _add_smtp(c)
    fake_smtp.fail_login = smtplib.SMTPAuthenticationError(535, b"bad")
    r = c.post(f"/integrations/keys/{key['id']}/test").json()
    assert r["ok"] is False and r["status"] == "auth" and r["message"] == "smtp_app_password"
    assert not fake_smtp.sent  # the key test only logs in


def test_platform_mailer_ssl_by_port(fake_smtp, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "smtp_host", "smtp.hostinger.com")
    monkeypatch.setattr(s, "smtp_port", 465)
    monkeypatch.setattr(s, "smtp_user", "no-reply@x.sa")
    monkeypatch.setattr(s, "smtp_password", "pw-123456")
    SmtpMailer().send(Mail(to="a@b.sa", subject="s", text="t"))
    assert ("connect", "ssl", "smtp.hostinger.com", 465) in fake_smtp.log and (
        "starttls",
    ) not in fake_smtp.log
    monkeypatch.setattr(s, "smtp_port", 587)
    SmtpMailer().send(Mail(to="a@b.sa", subject="s", text="t"))
    assert ("starttls",) in fake_smtp.log


def test_unreachable_server_raises_provider_error(fake_smtp):
    fake_smtp.fail_connect = ssl.SSLError("wrong version number")
    cfg = smtp_mod.config_from("pw", {"host": "smtp.x.com", "port": "587"})
    with pytest.raises(ProviderError) as e, smtp_mod.session(cfg):
        pass
    assert str(e.value) == "smtp_tls"


def test_only_admins_send_test_emails(fake_smtp):
    from app.models import Role
    from tests.helpers import add_user

    org_id, _ = make_org("Store", "o@store.sa")
    add_user(org_id, "a@store.sa", Role.agent)
    r = login("a@store.sa").post("/integrations/smtp/test", json={"config": {"host": "h"}, "password": "x"})
    assert r.status_code == 403
