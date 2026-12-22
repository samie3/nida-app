"""Webhook / alert URLs a company types in may only reach public http(s) addresses."""

import socket
import urllib.request

import pytest

from app.event_alerts_webhooks import EventAlertsWebhooks
from app.net_guard import UnsafeURL, check_public_url, is_public_url, safe_urlopen


def _resolver(*ips):
    def resolve(host, port, proto=0):  # noqa: ARG001
        return [
            (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
            for ip in ips
        ]

    return resolve


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x",
        "gopher://example.com",
        "javascript:alert(1)",
        "http://127.0.0.1:8000/internal",
        "http://localhost/",
        "http://api.localhost/",
        "http://10.0.0.5/",
        "http://172.16.1.1/",
        "http://192.168.1.10/",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://[fd00:ec2::254]/",
        "http://[::ffff:127.0.0.1]/",
        "http://0.0.0.0/",
        "http://100.64.0.1/",
        "https://",
    ],
)
def test_blocked(url):
    with pytest.raises(UnsafeURL):
        check_public_url(url, _resolver("93.184.216.34"))


def test_every_resolved_address_must_be_public():
    assert (
        check_public_url("https://hooks.example.com/x", _resolver("93.184.216.34"))
        == "https://hooks.example.com/x"
    )
    # one private address among public ones (DNS rebinding style) is enough to block
    with pytest.raises(UnsafeURL):
        check_public_url("https://hooks.example.com/x", _resolver("93.184.216.34", "10.1.2.3"))
    with pytest.raises(UnsafeURL):
        check_public_url("https://evil.example.com/", _resolver("169.254.169.254"))


def test_unresolvable_is_blocked():
    def fail(*_a, **_k):
        raise socket.gaierror("nope")

    assert is_public_url("https://no-such-host.example/", fail) is False


def test_safe_urlopen_checks_before_calling():
    req = urllib.request.Request("http://127.0.0.1:9/", data=b"{}", method="POST")
    with pytest.raises(UnsafeURL):
        safe_urlopen(req, timeout=1)


def test_alerts_drop_private_webhook_urls_and_never_send_to_them(tmp_path, monkeypatch):
    import app.net_guard as ng

    monkeypatch.setattr(ng.socket, "getaddrinfo", _resolver("93.184.216.34"))
    alerts = EventAlertsWebhooks(str(tmp_path))
    alerts.save_settings(
        {
            "webhooks": {
                "enabled": True,
                "urls": [
                    "https://hooks.example.com/nida",
                    "http://169.254.169.254/latest/meta-data/",
                    "http://127.0.0.1:8000/internal/calls",
                    "file:///etc/passwd",
                ],
            }
        }
    )
    assert alerts._load_raw_settings()["webhooks"]["urls"] == ["https://hooks.example.com/nida"]

    # The name later points inside (DNS rebinding): the delivery is blocked, nothing is sent.
    alerts.enqueue_event("call_completed", {"call_id": "x"})
    monkeypatch.setattr(ng.socket, "getaddrinfo", _resolver("10.0.0.7"))
    sent = []
    monkeypatch.setattr(ng._OPENER, "open", lambda *a, **k: sent.append(a))
    results = alerts.process_due_deliveries()
    assert results and sent == []
    assert all(r["status"] == "retry" for r in results)
    assert all("blocked_url" in d["last_error"] for d in alerts.list_deliveries()), alerts.list_deliveries()
