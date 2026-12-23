"""A name made only of spaces is not a name: the API answers 422 instead of saving an empty record."""

from tests.helpers import login, make_org


def test_blank_names_are_rejected_and_names_are_trimmed():
    make_org("Blank Co", "blank@example.com")
    c = login("blank@example.com")
    for path in ("/agents", "/companies", "/campaigns", "/lines", "/automations"):
        r = c.post(path, json={"name": "   "})
        assert r.status_code == 422, (path, r.status_code, r.text[:200])
    r = c.post("/agents", json={"name": "  Sara  "})
    assert r.status_code in (200, 201), r.text[:200]
    assert r.json()["name"] == "Sara"
