"""MAC 读取与适配器 hint 单测（不触碰真实蓝牙栈）。"""

from __future__ import annotations

import subprocess
import sys
import types

import pytest

from toilet_sim import mac


class TestClean:
    @pytest.mark.parametrize("raw,expected", [
        ("AA:BB:CC:DD:EE:FF", "aa:bb:cc:dd:ee:ff"),
        (" aa:bb:cc:dd:ee:ff ", "aa:bb:cc:dd:ee:ff"),
    ])
    def test_valid_mac_normalized(self, raw, expected):
        assert mac._clean(raw) == expected

    @pytest.mark.parametrize("raw", [
        None, "", "00:00:00:00:00:00", "not-a-mac", "aa:bb:cc:dd:ee",
    ])
    def test_invalid_rejected(self, raw):
        assert mac._clean(raw) is None


class TestAdapterHint:
    def test_default_hci0(self, monkeypatch):
        monkeypatch.delenv("TOILET_SIM_ADAPTER", raising=False)
        assert mac.adapter_hint() == "hci0"

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("TOILET_SIM_ADAPTER", "hci1")
        assert mac.adapter_hint() == "hci1"


class TestAdapterMac:
    def test_linux_priority_order(self, monkeypatch):
        monkeypatch.setattr(mac.platform, "system", lambda: "Linux")
        monkeypatch.setattr(mac, "_mac_from_sysfs", lambda hint: None)
        monkeypatch.setattr(mac, "_mac_from_bluez", lambda hint: "aa:bb:cc:dd:ee:ff")
        monkeypatch.setattr(mac, "_mac_from_bluetoothctl", lambda hint: "11:22:33:44:55:66")
        monkeypatch.setattr(mac, "_mac_from_hciconfig", lambda hint: "77:88:99:aa:bb:cc")
        assert mac.adapter_mac("hci0") == "aa:bb:cc:dd:ee:ff"

    def test_darwin_falls_back(self, monkeypatch):
        monkeypatch.setattr(mac.platform, "system", lambda: "Darwin")
        monkeypatch.setattr(mac, "_mac_from_system_profiler", lambda: None)
        monkeypatch.setattr(mac, "_mac_from_ioreg", lambda: "aa:bb:cc:dd:ee:ff")
        assert mac.adapter_mac() == "aa:bb:cc:dd:ee:ff"

    def test_unknown_platform_returns_none(self, monkeypatch):
        monkeypatch.setattr(mac.platform, "system", lambda: "Windows")
        assert mac.adapter_mac() is None


def _fake_run(stdout):
    return types.SimpleNamespace(stdout=stdout)


class TestLinuxSources:
    def test_sysfs_reads_address_file(self, tmp_path):
        device = tmp_path / "hci0"
        device.mkdir()
        (device / "address").write_text("AA:BB:CC:DD:EE:FF\n", encoding="ascii")
        assert mac._mac_from_sysfs("hci0", base=str(tmp_path)) == "aa:bb:cc:dd:ee:ff"

    def test_sysfs_missing_base(self, tmp_path):
        assert mac._mac_from_sysfs("hci0", base=str(tmp_path / "nope")) is None

    def test_sysfs_skips_non_matching_and_missing_file(self, tmp_path):
        (tmp_path / "hci1").mkdir()
        assert mac._mac_from_sysfs("hci0", base=str(tmp_path)) is None

    def test_bluez_reads_managed_objects(self, monkeypatch):
        class FakeObjectManager:
            def GetManagedObjects(self):
                return {"/org/bluez/hci0": {"org.bluez.Adapter1":
                                            {"Address": "AA:BB:CC:DD:EE:FF"}}}

        fake_dbus = types.SimpleNamespace(
            SystemBus=lambda: types.SimpleNamespace(
                get_object=lambda service, path: object()),
            Interface=lambda obj, name: FakeObjectManager(),
        )
        monkeypatch.setitem(sys.modules, "dbus", fake_dbus)
        assert mac._mac_from_bluez("hci0") == "aa:bb:cc:dd:ee:ff"

    def test_bluez_import_failure_returns_none(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "dbus", None)
        assert mac._mac_from_bluez("hci0") is None

    def test_bluetoothctl_parses_controller_line(self, monkeypatch):
        monkeypatch.setattr(mac.subprocess, "run",
                            lambda *a, **k: _fake_run(
                                "Controller AA:BB:CC:DD:EE:FF My Adapter\n"))
        assert mac._mac_from_bluetoothctl("hci0") == "aa:bb:cc:dd:ee:ff"

    def test_bluetoothctl_oserror(self, monkeypatch):
        def boom(*a, **k):
            raise OSError("missing")
        monkeypatch.setattr(mac.subprocess, "run", boom)
        assert mac._mac_from_bluetoothctl("hci0") is None

    def test_hciconfig_sorts_adapters(self, monkeypatch):
        out = ("hci1: Type: Primary  Bus: USB\n"
               "        BD Address: 11:22:33:44:55:66\n\n"
               "hci0: Type: Primary  Bus: USB\n"
               "        BD Address: AA:BB:CC:DD:EE:FF\n")
        monkeypatch.setattr(mac.subprocess, "run", lambda *a, **k: _fake_run(out))
        assert mac._mac_from_hciconfig("hci") == "aa:bb:cc:dd:ee:ff"

    def test_hciconfig_timeout(self, monkeypatch):
        def boom(*a, **k):
            raise subprocess.TimeoutExpired("hciconfig", 5)
        monkeypatch.setattr(mac.subprocess, "run", boom)
        assert mac._mac_from_hciconfig("hci") is None


class TestDarwinSources:
    def test_system_profiler_dash_format(self, monkeypatch):
        monkeypatch.setattr(mac.subprocess, "run",
                            lambda *a, **k: _fake_run("  Address: AA-BB-CC-DD-EE-FF\n"))
        assert mac._mac_from_system_profiler() == "aa:bb:cc:dd:ee:ff"

    def test_system_profiler_no_match(self, monkeypatch):
        monkeypatch.setattr(mac.subprocess, "run", lambda *a, **k: _fake_run("nothing"))
        assert mac._mac_from_system_profiler() is None

    def test_ioreg_bd_addr(self, monkeypatch):
        monkeypatch.setattr(mac.subprocess, "run",
                            lambda *a, **k: _fake_run('"BD_ADDR" = <aabbccddeeff>'))
        assert mac._mac_from_ioreg() == "aa:bb:cc:dd:ee:ff"

    def test_ioreg_no_match(self, monkeypatch):
        monkeypatch.setattr(mac.subprocess, "run", lambda *a, **k: _fake_run("x"))
        assert mac._mac_from_ioreg() is None

    @pytest.mark.parametrize("func", ["_mac_from_system_profiler", "_mac_from_ioreg"])
    def test_darwin_oserror(self, monkeypatch, func):
        def boom(*a, **k):
            raise OSError("missing")
        monkeypatch.setattr(mac.subprocess, "run", boom)
        assert getattr(mac, func)() is None


@pytest.mark.parametrize("func", [
    "_mac_from_bluetoothctl", "_mac_from_hciconfig",
    "_mac_from_system_profiler", "_mac_from_ioreg",
])
def test_subprocess_decoding_tolerates_non_utf8(monkeypatch, func):
    """CI 的 macOS runner 上 system_profiler 可能输出非 UTF-8 字节。"""
    captured = {}

    def fake_run(*args, **kwargs):
        captured.update(kwargs)
        return _fake_run("")

    monkeypatch.setattr(mac.subprocess, "run", fake_run)
    call_args = () if func in ("_mac_from_system_profiler", "_mac_from_ioreg") else ("hci0",)
    assert getattr(mac, func)(*call_args) is None
    assert captured["text"] is True
    assert captured["errors"] == "replace"
