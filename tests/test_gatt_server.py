"""BLE 外设壳单测：UUID 派生、广播名、写回调桥接（不启动真实 BLE）。"""

from __future__ import annotations

import asyncio
import unittest

import pytest

from toilet_sim import gatt_server
from toilet_sim.events import RxFrame, SubscriptionStarted


class FakeSim:
    def __init__(self):
        self.events = []

    def post(self, event):
        self.events.append(event)


class FakeBlessServer:
    def __init__(self, name, adapter):
        self.name = name
        self.adapter = adapter
        self.write_request_func = None


@pytest.fixture
def patched_bless(monkeypatch):
    monkeypatch.setattr(gatt_server, "BlessServer", FakeBlessServer)


class TestDeriveUuid:
    def test_write_and_notify_offsets(self):
        base = "0000f1d0-0000-1000-8000-00805f9b34fb"
        assert gatt_server.derive_uuid(base, 1) == "0000f1d1-0000-1000-8000-00805f9b34fb"
        assert gatt_server.derive_uuid(base, 2) == "0000f1d2-0000-1000-8000-00805f9b34fb"


class TestAdvertiseName:
    def test_uses_adapter_mac(self, monkeypatch):
        monkeypatch.setattr(gatt_server, "adapter_mac", lambda: "aa:bb:cc:dd:ee:ff")
        assert gatt_server.default_advertise_name() == "JJZD:AABBCCDDEEFF"

    def test_falls_back_when_mac_unknown(self, monkeypatch):
        monkeypatch.setattr(gatt_server, "adapter_mac", lambda: None)
        assert gatt_server.default_advertise_name() == "JJZD:SIM-01"

    def test_custom_prefix(self, monkeypatch):
        monkeypatch.setattr(gatt_server, "adapter_mac", lambda: "11:22:33:44:55:66")
        assert gatt_server.default_advertise_name("TEST:") == "TEST:112233445566"


class TestGattServer:
    def test_uuids_and_name_wiring(self, patched_bless, monkeypatch):
        monkeypatch.setenv("TOILET_SIM_ADAPTER", "hci2")
        server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
        assert server.name == "JJZD:ABC"
        assert server.write_char_uuid == "0000f1d1-0000-1000-8000-00805f9b34fb"
        assert server.notify_char_uuid == "0000f1d2-0000-1000-8000-00805f9b34fb"
        assert server.server.adapter == "hci2"

    def test_custom_service_uuid_derives_chars(self, patched_bless):
        server = gatt_server.GattServer(
            FakeSim(), service_uuid="0000ab00-0000-1000-8000-00805f9b34fb")
        assert server.write_char_uuid == "0000ab01-0000-1000-8000-00805f9b34fb"
        assert server.notify_char_uuid == "0000ab02-0000-1000-8000-00805f9b34fb"

    def test_on_write_posts_subscription_once_then_frames(self, patched_bless):
        sim = FakeSim()
        server = gatt_server.GattServer(sim, name="JJZD:ABC")
        server._on_write(None, bytearray(b"\xA5\x06\x01\x00\x00"))
        assert isinstance(sim.events[0], SubscriptionStarted)
        assert isinstance(sim.events[1], RxFrame)
        server._on_write(None, bytearray(b"\xA5\x06\x02\x00\x00"))
        assert len(sim.events) == 3   # 第二帧不再重复订阅事件

    def test_disconnect_resets_greeting(self, patched_bless):
        sim = FakeSim()
        server = gatt_server.GattServer(sim, name="JJZD:ABC")
        server._on_write(None, bytearray(b"\x00"))
        server.on_disconnected()
        server._on_write(None, bytearray(b"\x00"))
        assert isinstance(sim.events[-2], SubscriptionStarted)


class FakeChar:
    def __init__(self):
        self.value = None


class FullBlessServer:
    """足以跑通 start/stop/notify/poll 的 bless 假实现。"""

    def __init__(self, name, adapter):
        self.name = name
        self.adapter = adapter
        self.services = []
        self.characteristics = {}
        self.updates = []
        self.started = 0
        self.stopped = 0
        self.app = None
        self.peripheral_manager_delegate = None
        self.write_request_func = None
        self._connected = True

    async def add_new_service(self, uuid):
        self.services.append(uuid)

    async def add_new_characteristic(self, service_uuid, char_uuid,
                                     props, value, perms):
        self.characteristics[char_uuid] = FakeChar()

    async def start(self):
        self.started += 1

    async def stop(self):
        self.stopped += 1

    def get_characteristic(self, uuid):
        return self.characteristics[uuid]

    def update_value(self, service_uuid, char_uuid):
        self.updates.append(char_uuid)

    async def is_connected(self):
        return self._connected


class TestGattLifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sim = FakeSim()

    def _server(self, monkeypatch, **kwargs):
        monkeypatch.setattr(gatt_server, "BlessServer", FullBlessServer)
        return gatt_server.GattServer(self.sim, name="JJZD:ABC", **kwargs)

    async def test_start_registers_service_and_characteristics(self):
        monkeypatch = pytest.MonkeyPatch()
        server = self._server(monkeypatch)
        await server.start()
        bless = server.server
        assert bless.services == [server.service_uuid]
        assert set(bless.characteristics) == {server.write_char_uuid,
                                              server.notify_char_uuid}
        assert bless.write_request_func == server._on_write
        assert bless.started == 1
        monkeypatch.undo()

    async def test_start_failure_raises_after_retries(self):
        class FailingServer(FullBlessServer):
            async def start(self):
                raise RuntimeError("boom")

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FailingServer)

            async def no_sleep(_):
                return None

            mp.setattr(gatt_server.asyncio, "sleep", no_sleep)
            server = gatt_server.GattServer(self.sim, name="JJZD:ABC")
            with pytest.raises(RuntimeError):
                await server.start()

    async def test_no_adapter_retries_sixty_times(self):
        class NoAdapterServer(FullBlessServer):
            attempts = 0

            async def start(self):
                NoAdapterServer.attempts += 1
                raise RuntimeError("No adapter found")

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", NoAdapterServer)

            async def no_sleep(_):
                return None

            mp.setattr(gatt_server.asyncio, "sleep", no_sleep)
            server = gatt_server.GattServer(self.sim, name="JJZD:ABC")
            with pytest.raises(RuntimeError):
                await server.start()
        assert NoAdapterServer.attempts == 60

    async def test_stop_delegates(self):
        mp = pytest.MonkeyPatch()
        server = self._server(mp)
        await server.start()
        await server.stop()
        assert server.server.stopped == 1
        mp.undo()

    async def test_notify_updates_characteristic(self):
        mp = pytest.MonkeyPatch()
        server = self._server(mp)
        await server.start()
        await server.notify(b"\xA5\x01")
        char = server.server.get_characteristic(server.notify_char_uuid)
        assert bytes(char.value) == b"\xA5\x01"
        assert server.server.updates == [server.notify_char_uuid]
        mp.undo()


class TestPolling(unittest.IsolatedAsyncioTestCase):
    async def test_poll_darwin_reports_central(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "darwin")
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            server.server.peripheral_manager_delegate = type(
                "Delegate", (), {"_central_subscriptions": {"UUID-1": object()}})()
            assert await server.poll() == (True, "UUID-1")

    async def test_poll_bluez_parses_connected_device(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")

            class FakeProc:
                async def communicate(self):
                    return b"Device AA:BB:CC:DD:EE:FF MyPhone\n", b""

            async def fake_exec(*args, **kwargs):
                return FakeProc()

            mp.setattr(gatt_server.asyncio, "create_subprocess_exec", fake_exec)
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            assert await server.poll() == (True, "MyPhone(AA:BB:CC:DD:EE:FF)")

    async def test_poll_bluez_no_devices(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")

            class FakeProc:
                async def communicate(self):
                    return b"", b""

            async def fake_exec(*args, **kwargs):
                return FakeProc()

            mp.setattr(gatt_server.asyncio, "create_subprocess_exec", fake_exec)
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            assert await server.poll() == (False, None)

    async def test_poll_bluez_failure_keeps_last_known(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")

            async def boom(*args, **kwargs):
                raise OSError("bluetoothctl missing")

            mp.setattr(gatt_server.asyncio, "create_subprocess_exec", boom)
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            server._last_known = (True, "cached")
            assert await server.poll() == (True, "cached")

    async def test_ensure_advertising_reenables(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            calls = []

            class FakeApp:
                async def is_advertising(self, adapter):
                    return False

                async def start_advertising(self, adapter):
                    calls.append(adapter)

            server.server.app = FakeApp()
            server.server.adapter = "hci0"
            await server.ensure_advertising()
            assert calls == ["hci0"]

    async def test_ensure_advertising_skips_when_already_on(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            calls = []

            class FakeApp:
                async def is_advertising(self, adapter):
                    return True

                async def start_advertising(self, adapter):
                    calls.append(adapter)

            server.server.app = FakeApp()
            server.server.adapter = "hci0"
            await server.ensure_advertising()
            assert calls == []

    async def test_ensure_advertising_noop_on_darwin(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "darwin")
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            server.server.app = None
            await server.ensure_advertising()   # 不抛异常即通过


class TestMgmtAdvertisingMode(unittest.IsolatedAsyncioTestCase):
    class FakeApp:
        def __init__(self):
            self.stopped = 0
            self.started = 0

        async def stop_advertising(self, adapter):
            self.stopped += 1

        async def is_advertising(self, adapter):
            return False

        async def start_advertising(self, adapter):
            self.started += 1

    async def test_start_stops_bluez_advertising_then_registers_mgmt(self):
        from toilet_sim import mgmt_adv

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")
            calls = []
            mp.setattr(mgmt_adv, "add_name_advertisement",
                       lambda index, name, force=False: calls.append((index, name, force)))
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC", use_mgmt_adv=True)
            app = self.FakeApp()
            server.server.app = app
            server.server.adapter = "hci0"

            await server.start()

        assert app.stopped == 1
        assert calls == [(0, "JJZD:ABC", True)]

    async def test_ensure_advertising_keeps_mgmt_only(self):
        from toilet_sim import mgmt_adv

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")
            calls = []
            mp.setattr(mgmt_adv, "add_name_advertisement",
                       lambda index, name, force=False: calls.append((index, name, force)))
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC", use_mgmt_adv=True)
            app = self.FakeApp()
            server.server.app = app
            server.server.adapter = "hci0"

            await server.ensure_advertising()

        assert calls == [(0, "JJZD:ABC", False)]
        assert app.started == 0   # 不能重启 BlueZ 广播，否则会覆盖 MGMT 数据


class TestMgmtHooks(unittest.TestCase):
    def test_mgmt_index_from_adapter_hint(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setenv("TOILET_SIM_ADAPTER", "hci3")
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            assert server._mgmt_index() == 3

    def test_mgmt_index_defaults_zero(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setenv("TOILET_SIM_ADAPTER", "usb")
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            assert server._mgmt_index() == 0

    def test_start_name_in_adv_calls_mgmt(self):
        from toilet_sim import mgmt_adv

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")
            calls = []
            mp.setattr(mgmt_adv, "add_name_advertisement",
                       lambda index, name, force=False: calls.append((index, name, force)))
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC")
            server._start_name_in_adv()
            assert calls == [(0, "JJZD:ABC", True)]

    def test_stop_name_in_adv_removes(self):
        from toilet_sim import mgmt_adv

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(gatt_server, "BlessServer", FullBlessServer)
            mp.setattr(gatt_server.sys, "platform", "linux")
            calls = []
            mp.setattr(mgmt_adv, "remove_name_advertisement",
                       lambda index: calls.append(index))
            server = gatt_server.GattServer(FakeSim(), name="JJZD:ABC", use_mgmt_adv=True)
            server._stop_name_in_adv()
            assert calls == [0]
