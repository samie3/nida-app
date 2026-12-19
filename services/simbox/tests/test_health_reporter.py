# ruff: noqa: E501
import health_reporter as hr

SAMPLE = """ID           Group State      RSSI Mode Submode Provider Name  Model      Firmware          IMEI             IMSI             Number
quectel0     0     Free       24   0    0       STC            EC25       EC25EUXGAR08A15M  866000000000001  420010000000001  +966501234567
quectel1     0     Not connec 0    0    0       NONE           EC25       EC25EUXGAR08A15M  866000000000002                   Unknown
quectel2     0     Outgoing   99   0    0       Mobily KSA     EC25       EC25EUXGAR08A15M  866000000000003  420030000000001  Unknown
"""


def test_parse_devices_columns():
    rows = hr.parse_devices("Some banner\n" + SAMPLE)
    assert [r["ID"] for r in rows] == ["quectel0", "quectel1", "quectel2"]
    assert rows[0]["Provider Name"] == "STC" and rows[2]["Provider Name"] == "Mobily KSA"
    assert rows[0]["Number"] == "+966501234567"


def test_mapping():
    assert hr.map_state("Free") == "online"
    assert hr.map_state("Outgoing") == "busy"
    assert hr.map_state("Not connected") == "offline"
    assert hr.map_state("") == "offline"
    assert hr.rssi_to_percent("31") == 100 and hr.rssi_to_percent("99") is None
    assert hr.volte_from({"access technology": "LTE"}) is True
    assert hr.volte_from({"access technology": "GSM"}) is False
    assert hr.volte_from({}) is None


def test_collect_with_fake_cli(monkeypatch):
    def fake(cmd):
        if cmd == "quectel show devices":
            return SAMPLE
        return "  Access technology       : LTE\n"

    monkeypatch.setattr(hr, "run_cli", fake)
    devs = hr.collect()
    assert devs[0] == {
        "device": "quectel0",
        "status": "online",
        "signal": 77,
        "volte": True,
        "operator": "STC",
        "phone_number": "+966501234567",
        "error": None,
    }
    assert devs[1]["status"] == "offline" and devs[1]["phone_number"] is None
    assert devs[2]["status"] == "busy" and devs[2]["signal"] is None
