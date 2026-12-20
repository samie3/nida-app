"""Static checks of the dialplan template (Asterisk itself only runs on the SIM Box)."""

import re
from pathlib import Path

CONF = (Path(__file__).resolve().parent.parent / "config" / "extensions.conf").read_text()


def _context(name: str) -> str:
    m = re.search(rf"^\[{re.escape(name)}\]\n(.*?)(?=^\[|\Z)", CONF, re.S | re.M)
    assert m, name
    return m.group(1)


def test_every_goto_label_exists_in_the_inbound_context():
    body = _context("quectel-incoming")
    targets = set(re.findall(r"\?(\w+)\)", body))
    labels = set(re.findall(r"same => n\((\w+)\)", body))
    assert targets and targets <= labels, (targets, labels)


def test_unreachable_voice_worker_reports_a_missed_call_to_the_api():
    """3.10: no answer decision (voice-worker down) -> the API records a missed call for the callback."""
    body = _context("quectel-incoming")
    assert '$["${NIDA_RES}" = ""]?missed' in body
    missed = body[body.index("n(missed)") :]
    assert "@@API_HTTP@@/internal/calls/missed?device=${QUECTELNAME}&box=@@BOX@@" in missed
    assert "X-Internal-Token: @@TOKEN@@" in missed  # the token travels as a header
    assert "token=" not in missed
    assert missed.index("CURL(") < missed.index("Hangup(21)")


def test_every_context_is_defined_once():
    names = re.findall(r"^\[([\w-]+)\]", CONF, re.M)
    assert len(names) == len(set(names)), names
