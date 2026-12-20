"""Modem auto-detect + AT setup against a fake sysfs tree and a simulated EC25."""

import os

import health_reporter as hr
import modem


def make_sys(tmp_path, ports=("ttyUSB0", "ttyUSB1", "ttyUSB2", "ttyUSB3"), vid="2c7c", pid="0125"):
    root = tmp_path / "sys"
    dev = root / "bus/usb/devices/1-1.3"
    dev.mkdir(parents=True)
    (dev / "idVendor").write_text(vid + "\n")
    (dev / "idProduct").write_text(pid + "\n")
    for i, tty in enumerate(ports):
        intf = root / f"bus/usb/devices/1-1.3:1.{i}"
        (intf / tty).mkdir(parents=True)
        (intf / "bInterfaceNumber").write_text(f"{i:02x}\n")
    # an unrelated USB device
    other = root / "bus/usb/devices/2-1"
    other.mkdir(parents=True)
    (other / "idVendor").write_text("046d\n")
    return str(root)


class FakeEC25:
    """A simulated modem: answers the AT commands Nida sends and keeps the settings it is given."""

    def __init__(self, cpin="READY", ims=(0, 0), pcm=(0, 0), csq=22, op='0,0,"STC",7', autosel=0):
        self.cpin, self.ims, self.pcm, self.csq, self.op, self.autosel = (
            cpin,
            list(ims),
            pcm,
            csq,
            op,
            autosel,
        )
        self.sent: list[str] = []
        self.reboots = 0

    def answer(self, cmd: str) -> list[str]:
        self.sent.append(cmd)
        if cmd in ("AT", "ATE0", 'AT+QGPSCFG="outport","none"'):
            return []
        if cmd == "ATI":
            return ["Quectel", "EC25", "Revision: EC25EUXGAR08A15M"]
        if cmd == "AT+GSN":
            return ["866000000000001"]
        if cmd == "AT+CPIN?":
            if self.cpin is None:
                raise modem.ATError("+CME ERROR: 10")
            return [f"+CPIN: {self.cpin}"]
        if cmd == 'AT+QCFG="ims"':
            return [f'+QCFG: "ims",{self.ims[0]},{self.ims[1]}']
        if cmd == 'AT+QCFG="ims",1':
            self.ims[0] = 1
            return []
        if cmd == 'AT+QMBNCFG="AutoSel"':
            return [f'+QMBNCFG: "AutoSel",{self.autosel}']
        if cmd == 'AT+QMBNCFG="AutoSel",1':
            self.autosel = 1
            return []
        if cmd == "AT+QPCMV?":
            return [f"+QPCMV: {self.pcm[0]},{self.pcm[1]}"]
        if cmd == "AT+QPCMV=1,0":
            self.pcm = (1, 0)
            return []
        if cmd == "AT+CSQ":
            return [f"+CSQ: {self.csq},99"]
        if cmd == "AT+COPS?":
            return [f"+COPS: {self.op}"]
        if cmd == "AT+CFUN=1,1":
            self.reboots += 1
            self.ims[1] = 1 if self.ims[0] else 0  # after a restart IMS registers
            return []
        raise modem.ATError("ERROR")


def opener_for(fakes: dict):
    class Port:
        def __init__(self, port, timeout=3.0):
            self.port = port

        def __enter__(self):
            if self.port not in fakes:
                raise modem.ATError("timeout")
            return self

        def __exit__(self, *exc):
            return None

        def command(self, cmd, timeout=None):
            return fakes[self.port].answer(cmd)

    return Port


def test_find_modems_maps_ports_by_usb_interface(tmp_path):
    root = make_sys(tmp_path)
    [m] = modem.find_modems(root, "/dev")
    assert (m.model, m.at, m.audio, m.usb_path) == ("EC25", "/dev/ttyUSB2", "/dev/ttyUSB1", "1-1.3")
    assert len(m.ports) == 4
    assert modem.usb_present(root)


def test_find_modems_ignores_other_vendors(tmp_path):
    root = make_sys(tmp_path, vid="1199")
    assert modem.find_modems(root, "/dev") == []
    assert not modem.usb_present(root)


def test_setup_turns_on_volte_and_usb_voice_and_reports_checks(tmp_path):
    root = make_sys(tmp_path)
    ec25 = FakeEC25()
    res = modem.diagnose(apply=True, sys_root=root, opener=opener_for({"/dev/ttyUSB2": ec25}))
    [r] = res["modems"]
    assert 'AT+QCFG="ims",1' in ec25.sent and 'AT+QMBNCFG="AutoSel",1' in ec25.sent
    assert "AT+QPCMV=1,0" in ec25.sent and 'AT+QGPSCFG="outport","none"' in ec25.sent
    assert set(r["changed"]) == {"ims", "mbn_autosel", "usb_voice"} and r["reboot_needed"]
    checks = {c["id"]: c for c in r["checks"]}
    assert checks["sim"]["ok"] and checks["network"]["detail"] == "STC LTE"
    assert checks["signal"]["ok"] and r["signal"] == 71
    assert checks["volte"]["ok"] is False and checks["volte"]["detail"] == "reboot_needed"
    assert checks["audio"]["ok"]
    # after the restart VoLTE registers and nothing else needs changing
    assert modem.reboot("/dev/ttyUSB2", opener_for({"/dev/ttyUSB2": ec25}))
    again = modem.diagnose(apply=True, sys_root=root, opener=opener_for({"/dev/ttyUSB2": ec25}))
    [r2] = again["modems"]
    assert r2["changed"] == [] and not r2["reboot_needed"] and r2["volte"] is True
    assert all(c["ok"] for c in r2["checks"]), r2["checks"]


def test_sim_missing_and_weak_signal_fail_their_checks(tmp_path):
    root = make_sys(tmp_path)
    ec25 = FakeEC25(cpin=None, csq=4, op="0", ims=(1, 1), pcm=(1, 0), autosel=1)
    [r] = modem.diagnose(apply=True, sys_root=root, opener=opener_for({"/dev/ttyUSB2": ec25}))["modems"]
    checks = {c["id"]: c for c in r["checks"]}
    assert checks["sim"]["ok"] is False and checks["sim"]["detail"] == "no_sim"
    assert checks["signal"]["ok"] is False and checks["network"]["ok"] is False


def test_at_port_found_by_probing_when_interface_numbers_lie(tmp_path):
    root = make_sys(tmp_path)
    ec25 = FakeEC25(ims=(1, 1), pcm=(1, 0), autosel=1)
    [r] = modem.diagnose(sys_root=root, opener=opener_for({"/dev/ttyUSB3": ec25}))["modems"]
    assert r["at_port"] == "/dev/ttyUSB3"


def test_no_modem_on_usb(tmp_path):
    res = modem.diagnose(sys_root=str(tmp_path), dev_root=str(tmp_path), opener=opener_for({}))
    assert res == {**res, "usb_found": False, "modems": []}


def test_write_conf_one_section_per_modem_and_fallback():
    template = "[general]\ninterval=15\n\n[defaults]\ncontext=x\n\n[quectel0]\ndata=@@DATA_PORT@@\n"
    out = modem.write_conf(
        template,
        [
            {"device": "quectel0", "at_port": "/dev/ttyUSB2", "audio_port": "/dev/ttyUSB1"},
            {"device": "quectel1", "at_port": "/dev/ttyUSB6", "audio_port": "/dev/ttyUSB5"},
        ],
        ("/dev/x", "/dev/y"),
    )
    assert "[quectel1]\ndata=/dev/ttyUSB6\naudio=/dev/ttyUSB5" in out and "@@" not in out
    assert out.count("[quectel") == 2 and "[defaults]" in out
    fb = modem.write_conf(template, [], ("/dev/ttyUSB2", "/dev/ttyUSB1"))
    assert "[quectel0]\ndata=/dev/ttyUSB2\naudio=/dev/ttyUSB1" in fb


def test_parsers():
    assert modem.parse_cops(['+COPS: 0,0,"STC KSA",7']) == ("STC KSA", 7)
    assert modem.parse_cops(["+COPS: 0"]) == (None, None)
    assert modem.parse_qcfg(['+QCFG: "ims",1,0'], "ims") == ["1", "0"]
    assert modem.parse_csq(["+CSQ: 99,99"]) is None


def test_cli_main_prints_checklist(tmp_path, monkeypatch, capsys):
    root = make_sys(tmp_path)
    ec25 = FakeEC25(ims=(1, 1), pcm=(1, 0), autosel=1)
    real = modem.diagnose
    monkeypatch.setattr(
        modem,
        "diagnose",
        lambda apply=False: real(apply=apply, sys_root=root, opener=opener_for({"/dev/ttyUSB2": ec25})),
    )
    out_json = tmp_path / "setup.json"
    assert modem.main(["setup", "--json-out", str(out_json)]) == 0
    assert "PASS  volte" in capsys.readouterr().out
    assert hr.load_setup(str(out_json))["quectel0"]["volte"] is True


# ---------------------------------------------------------------------------- reporter self-heal
def test_healer_escalates_with_backoff_and_resets_when_back_online():
    calls = []
    h = hr.Healer(cli=lambda c: calls.append(c) or "", offline_cycles=2, max_backoff=2)
    off = [{"device": "quectel0", "status": "offline"}]
    plan = []
    for _ in range(12):
        for dev, action in h.observe(off):
            plan.append(action)
            h.run(dev, action, rewrite_conf=lambda apply=False: False)
    assert plan[:3] == ["reprobe", "reinit", "restart_modem"]
    assert len(plan) < 12  # pauses between attempts
    assert "quectel restart now quectel0" in calls and "quectel reset quectel0" in calls
    assert "quectel stop now quectel0" in calls and "quectel start quectel0" in calls
    assert h.observe([{"device": "quectel0", "status": "online"}]) == []
    assert h.step == {} and h.events[-1]["device"] == "quectel0"


def test_healer_reloads_when_ports_changed():
    calls = []
    h = hr.Healer(cli=lambda c: calls.append(c) or "")
    assert h.run("quectel0", "reprobe", rewrite_conf=lambda apply=False: True) == "ports_changed"
    assert calls == ["quectel reload now"]


def test_cli_checks_from_chan_quectel_state():
    row = {"ID": "quectel0", "State": "Free", "RSSI": "24", "Provider Name": "STC"}
    details = {
        "gsm registration status": "Registered, home network",
        "voice": "Yes",
        "access technology": "LTE",
    }
    checks = {c["id"]: c["ok"] for c in hr.cli_checks(row, details, {"volte": None})}
    assert checks == {
        "modem": True,
        "at": True,
        "sim": True,
        "network": True,
        "signal": True,
        "volte": True,
        "audio": True,
    }
    row2 = {"ID": "quectel0", "State": "SIM not inserted", "RSSI": "0", "Provider Name": "NONE"}
    c2 = {c["id"]: c["ok"] for c in hr.cli_checks(row2, {}, {})}
    assert c2["sim"] is False and c2["network"] is False


def test_diagnostics_marks_missing_usb(tmp_path):
    rows = [{"ID": "quectel0", "State": "Not connected", "RSSI": "0", "Provider Name": "NONE"}]
    d = hr.diagnostics(rows, {}, str(tmp_path / "none.json"), sys_root=str(tmp_path))
    assert d["usb_found"] is False and d["modems"][0]["checks"][0] == {
        "id": "modem",
        "ok": False,
        "detail": "not_on_usb",
    }


def test_conf_rewriter_detects_port_change(tmp_path, monkeypatch):
    conf, tpl, setup = tmp_path / "q.conf", tmp_path / "t.conf", tmp_path / "s.json"
    tpl.write_text("[general]\n\n[quectel0]\ndata=@@DATA_PORT@@\n")
    conf.write_text(modem.write_conf(tpl.read_text(), [], ("/dev/ttyUSB2", "/dev/ttyUSB1")))
    monkeypatch.setattr(
        modem,
        "diagnose",
        lambda apply=False: {
            "modems": [{"device": "quectel0", "at_port": "/dev/ttyUSB6", "audio_port": "/dev/ttyUSB5"}]
        },
    )
    rewrite = hr.make_conf_rewriter(str(conf), str(tpl), str(setup))
    assert rewrite() is True and "ttyUSB6" in conf.read_text()
    assert rewrite() is False
    assert os.path.exists(setup)
