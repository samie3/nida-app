"""Error paths: bad headers, odd bodies, unreadable settings, odd API answers."""

import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import health_reporter as hr
import sms_gateway as gw


def _serve(srv):
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv.server_address[1]


def test_bad_content_length_is_400_not_a_dropped_connection():
    srv = gw.make_server("tok", 0, "127.0.0.1")
    port = _serve(srv)
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.putrequest("POST", "/sms/send")
        c.putheader("X-Internal-Token", "tok")
        c.putheader("Content-Length", "abc")
        c.endheaders()
        r = c.getresponse()
        assert r.status == 400 and json.loads(r.read())["error"] == "bad_body"
    finally:
        srv.shutdown()


def test_non_text_sms_body_is_refused():
    calls = []
    code, data = gw.handle_send({"device": "quectel0", "to": "+966500000000", "text": {"a": 1}}, calls.append)
    assert code == 400 and data["error"] == "bad_text" and calls == []


def test_reporter_env_int(monkeypatch):
    monkeypatch.setenv("HEARTBEAT_SECONDS", "x")
    assert hr.env_int("HEARTBEAT_SECONDS", 30, low=5) == 30
    monkeypatch.setenv("HEARTBEAT_SECONDS", "0")
    assert hr.env_int("HEARTBEAT_SECONDS", 30, low=5) == 5


def test_post_with_list_or_empty_answer_returns_dict(monkeypatch):
    for k in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    answers = [b"[1, 2]", b""]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            raw = answers.pop(0)
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = _serve(srv)
    try:
        assert hr.post(f"http://127.0.0.1:{port}/x", "t", {}) == {}
        assert hr.post(f"http://127.0.0.1:{port}/x", "t", {}) == {}
    finally:
        srv.shutdown()
