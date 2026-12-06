"""actor 单测：事件入队、分发、状态订阅、连接轮询。"""

from __future__ import annotations

import asyncio
import unittest

from toilet_sim import protocol, simulator
from toilet_sim.events import PersonSatDown, PersonStoodUp, RxFrame


class FakeGatt:
    def __init__(self):
        self.notified = []
        self.ensure_calls = 0
        self.disconnect_calls = 0
        self.poll_result = (False, None)

    async def notify(self, frame):
        self.notified.append(frame)

    async def poll(self):
        return self.poll_result

    async def ensure_advertising(self):
        self.ensure_calls += 1

    def on_disconnected(self):
        self.disconnect_calls += 1


class TestDescribeEvent(unittest.TestCase):
    def test_known_ble_frame(self):
        event = RxFrame(protocol.build_control_frame(1, [(4, 1)]))
        text = simulator.describe_event(event)
        assert "cmd=0x01" in text and "控制下发" in text

    def test_unknown_ble_frame(self):
        text = simulator.describe_event(RxFrame(b"\x01\x02"))
        assert "未识别" in text

    def test_non_frame_event(self):
        assert simulator.describe_event(PersonSatDown()) == "入座"


class TestSimulatorCore(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sim = simulator.Simulator()

    def test_post_before_loop_enqueues_directly(self):
        self.sim.post(PersonSatDown())
        assert self.sim.queue.qsize() == 1

    async def test_process_control_updates_state_and_notifies(self):
        self.sim.gatt = FakeGatt()
        await self.sim._process(RxFrame(protocol.build_control_frame(1, [(4, 1)])))
        assert self.sim.state.values[4] == 1
        # ACK + 上报各一帧
        assert len(self.sim.gatt.notified) == 2

    async def test_process_reports_state_to_listener(self):
        seen = []

        async def listener(state):
            seen.append(state.revision)

        self.sim.add_state_listener(listener)
        await self.sim._process(PersonSatDown())
        assert seen and seen[-1] == self.sim.state.revision

    async def test_listener_exception_is_isolated(self):
        async def bad_listener(state):
            raise RuntimeError("boom")

        self.sim.add_state_listener(bad_listener)
        await self.sim._process(PersonSatDown())   # 不应抛出
        assert self.sim.state.values[13] == 1

    async def test_post_after_loop_runs_threadsafe(self):
        loop = asyncio.get_running_loop()
        self.sim._loop = loop
        self.sim.post(PersonStoodUp())
        await asyncio.sleep(0)
        assert self.sim.queue.qsize() == 1

    async def test_watch_connection_polls_and_reenables_advertising(self):
        self.sim.gatt = FakeGatt()
        task = asyncio.create_task(self.sim._watch_connection(interval=0.01))
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        assert self.sim.gatt.ensure_calls >= 1
        assert self.sim.connection_info()["connected"] is False

    async def test_watch_connection_detects_connect_and_disconnect(self):
        self.sim.gatt = FakeGatt()
        task = asyncio.create_task(self.sim._watch_connection(interval=0.01))
        await asyncio.sleep(0.02)
        self.sim.gatt.poll_result = (True, "AA:BB:CC:DD:EE:FF")
        await asyncio.sleep(0.03)
        assert self.sim.connection_info()["connected"] is True
        self.sim.gatt.poll_result = (False, None)
        await asyncio.sleep(0.03)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        assert self.sim.gatt.disconnect_calls >= 1

    async def test_run_processes_queue_until_cancelled(self):
        task = asyncio.create_task(self.sim.run(with_ble=False))
        await asyncio.sleep(0)
        self.sim.post(PersonSatDown())
        await asyncio.sleep(0.02)
        assert self.sim.state.values[13] == 1
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
