"""actor：事件队列单写者。BLE/Web/定时器事件同权进入，dispatcher 纯函数产出新快照。

运行模型::

    sim = Simulator()
    await sim.run(with_ble=True)   # 阻塞，直到 Ctrl-C
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

from . import describe, dispatcher, events, protocol
from .device import ToiletState
from .events import Event, RxFrame, TimerFired
from .gatt_server import GattServer

LOGGER = logging.getLogger(__name__)

StateListener = Callable[[ToiletState], Awaitable[None]]


def describe_event(event: Event) -> str:
    """事件的中文描述（日志首行）。"""
    if isinstance(event, RxFrame):
        parsed = protocol.parse_frame(event.frame)
        if parsed.kind is not protocol.FrameKind.UNKNOWN:
            return f"BLE 帧 cmd=0x{parsed.cmd:02X} sn=0x{parsed.sn:02X} {describe.describe_frame(event.frame)}"
        return f"BLE 帧(未识别) {event.frame.hex(' ').upper()}"
    return describe.describe_event_name(event)


class Simulator:
    """马桶模拟器核心：持有当前快照，串行处理事件。"""

    def __init__(self, advertise_name: str = "JJZD:SIM-01",
                 use_mgmt_adv: bool = False) -> None:
        self.state = ToiletState.initial()
        self.queue: asyncio.Queue[Event] = asyncio.Queue()
        self.gatt: GattServer | None = None
        self.advertise_name = advertise_name
        self.use_mgmt_adv = use_mgmt_adv
        self._state_listeners: list[StateListener] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._connection = {"connected": False, "central": None, "since": None}

    def connection_info(self) -> dict:
        """当前 BLE 中心连接状态（Web 面板展示用）。"""
        return dict(self._connection)

    def post(self, event: Event) -> None:
        """事件入口。bless 的 CoreBluetooth/DBus 回调在系统线程触发，
        必须经 call_soon_threadsafe 回到事件循环（直接 put_nowait 会死锁）。"""
        loop = self._loop
        if loop is None:
            self.queue.put_nowait(event)
        else:
            loop.call_soon_threadsafe(self.queue.put_nowait, event)

    def add_state_listener(self, listener: StateListener) -> None:
        self._state_listeners.append(listener)

    async def run(self, with_ble: bool = True) -> None:
        self._loop = asyncio.get_running_loop()
        if with_ble:
            self.gatt = GattServer(self, name=self.advertise_name,
                                   use_mgmt_adv=self.use_mgmt_adv)
            await self.gatt.start()
            asyncio.create_task(self._watch_connection())
        try:
            while True:
                event = await self.queue.get()
                await self._process(event)
        finally:
            if self.gatt is not None:
                await self.gatt.stop()

    async def _watch_connection(self, interval: float = 1.0) -> None:
        """轮询中心连接状态与广播存活（bless 无回调），变化时记日志并推 Web。"""
        assert self.gatt is not None
        while True:
            connected, central = await self.gatt.poll()
            previous = self._connection
            if connected != previous["connected"]:
                self._connection = {
                    "connected": connected,
                    "central": central,
                    "since": time.time() if connected else None,
                }
                LOGGER.info("BLE 中心已连接: %s", central or "未知设备")
                if not connected:
                    LOGGER.info("BLE 中心已断开")
                self.gatt.on_disconnected()
                await self._notify_listeners()
            elif connected and central and central != previous["central"]:
                # 中心标识在连接后可能从 MAC 形式翻转为名称形式，静默更新
                self._connection = {**previous, "central": central}
                await self._notify_listeners()
            # 有中心连接时不要重挂广告：连接期重使能广告曾观测到伴随踢链
            if not connected:
                await self.gatt.ensure_advertising()
            await asyncio.sleep(interval)

    async def _notify_listeners(self) -> None:
        for listener in self._state_listeners:
            try:
                await listener(self.state)
            except Exception:
                LOGGER.exception("状态订阅者回调失败")

    async def _process(self, event: Event) -> None:
        previous_revision = self.state.revision
        LOGGER.info("[rev %d] EVT %s", self.state.revision, describe_event(event))

        handled = dispatcher.handle(self.state, event)
        self.state = handled.state

        for timer in handled.timers:
            assert self._loop is not None
            self._loop.call_later(timer.delay, self.post, TimerFired(timer.behavior))

        if self.state.revision != previous_revision:
            await self._notify_listeners()

        for frame in handled.frames:
            LOGGER.info("[rev %d] TX → %s  (%s)", self.state.revision,
                        protocol.hex_encode(frame), describe.describe_frame(frame))
            if self.gatt is not None:
                await self.gatt.notify(frame)
