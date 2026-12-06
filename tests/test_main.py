"""CLI 入口单测：参数解析、适配器环境变量、Web 服务装配、Ctrl-C。"""

from __future__ import annotations

import os
import sys

from toilet_sim import __main__ as cli


class FakeSim:
    created: list["FakeSim"] = []

    def __init__(self, advertise_name):
        self.advertise_name = advertise_name
        self.use_mgmt_adv = False
        self.ran = []
        FakeSim.created.append(self)

    async def run(self, with_ble=True):
        self.ran.append(with_ble)


class InterruptingSim(FakeSim):
    async def run(self, with_ble=True):
        raise KeyboardInterrupt


def _invoke(monkeypatch, argv):
    FakeSim.created.clear()
    monkeypatch.setattr(sys, "argv", ["toilet_sim", *argv])
    monkeypatch.setattr(cli, "Simulator", FakeSim)
    monkeypatch.setattr(cli, "default_advertise_name", lambda: "JJZD:TEST")
    return cli.main()


def test_default_flags(monkeypatch):
    code = _invoke(monkeypatch, ["--no-ble", "--web-port", "0", "--no-log-file"])
    assert code == 0
    sim = FakeSim.created[-1]
    assert sim.ran == [False]
    assert sim.use_mgmt_adv is False


def test_custom_name_and_mgmt_adv(monkeypatch):
    _invoke(monkeypatch, ["--no-ble", "--web-port", "0", "--no-log-file",
                          "--name", "JJZD:TEST", "--mgmt-adv"])
    sim = FakeSim.created[-1]
    assert sim.advertise_name == "JJZD:TEST"
    assert sim.use_mgmt_adv is True


def test_adapter_sets_env(monkeypatch):
    monkeypatch.delenv("TOILET_SIM_ADAPTER", raising=False)
    try:
        _invoke(monkeypatch, ["--no-ble", "--web-port", "0", "--no-log-file",
                              "--adapter", "hci2"])
        assert os.environ["TOILET_SIM_ADAPTER"] == "hci2"
    finally:
        os.environ.pop("TOILET_SIM_ADAPTER", None)


def test_web_task_is_started(monkeypatch):
    calls = []

    async def fake_serve(sim, port, host, uuid):
        calls.append((port, host, uuid))

    monkeypatch.setattr("toilet_sim.web.serve", fake_serve)
    code = _invoke(monkeypatch, ["--no-ble", "--web-port", "8081",
                                 "--web-host", "127.0.0.1", "--no-log-file"])
    assert code == 0
    assert calls and calls[0][0] == 8081 and calls[0][1] == "127.0.0.1"


def test_keyboard_interrupt_exits_cleanly(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["toilet_sim", "--no-ble", "--web-port", "0",
                                      "--no-log-file"])
    monkeypatch.setattr(cli, "Simulator", InterruptingSim)
    monkeypatch.setattr(cli, "default_advertise_name", lambda: "JJZD:TEST")
    assert cli.main() == 0
