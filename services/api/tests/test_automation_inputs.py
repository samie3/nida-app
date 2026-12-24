"""Automation steps: text of only spaces is not text, and "minutes before" must be 0..1440."""

from tests.helpers import login, make_org

STEP = {"type": "schedule_call", "delay_minutes": 0}


def test_blank_message_and_titles():
    make_org("Auto Inputs", "autoin@example.com")
    c = login("autoin@example.com")
    r = c.post(
        "/automations",
        json={
            "name": "x",
            "trigger": "no_answer",
            "actions": [{"type": "send_sms", "delay_minutes": 0, "body": "   "}],
        },
    )
    assert r.status_code == 422 and r.json()["detail"] == "message_required"
    r = c.post(
        "/automations",
        json={
            "name": "x",
            "trigger": "no_answer",
            "actions": [
                {"type": "create_task", "delay_minutes": 0, "title": "   "},
                {"type": "notify_user", "delay_minutes": 0, "title": "  Call back  ", "body": " "},
            ],
        },
    )
    assert r.status_code == 201, r.text
    task, note = r.json()["actions"]
    assert "title" not in task  # falls back to the automation's name when it runs
    assert note["title"] == "Call back" and "body" not in note
    r = c.patch(
        f"/automations/{r.json()['id']}",
        json={"actions": [{"type": "send_whatsapp_voice", "delay_minutes": 0, "text": " "}]},
    )
    assert r.status_code == 422 and r.json()["detail"] == "message_required"


def test_minutes_before_range():
    make_org("Auto Minutes", "automin@example.com")
    c = login("automin@example.com")
    for bad in (-5, 1441, "abc", 2.5, True):
        r = c.post(
            "/automations",
            json={
                "name": "x",
                "trigger": "callback_due",
                "trigger_config": {"minutes_before": bad},
                "actions": [STEP],
            },
        )
        assert r.status_code == 422 and r.json()["detail"] == "minutes_before", (bad, r.text)
    r = c.post(
        "/automations",
        json={
            "name": "x",
            "trigger": "callback_due",
            "trigger_config": {"minutes_before": 30},
            "actions": [STEP],
        },
    )
    assert r.status_code == 201
    r = c.patch(f"/automations/{r.json()['id']}", json={"trigger_config": {"minutes_before": -1}})
    assert r.status_code == 422
