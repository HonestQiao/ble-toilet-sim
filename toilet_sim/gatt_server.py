"""bless BLE 外设壳：广播 + GATT 服务 + 写/notify 特征。

协议契约：
- 扫描命中：广播名 JJZD: 前缀
- 服务 0xF1D0；写特征（Write With Response）收主机帧；notify 特征 + CCCD 上报
- 不协商 MTU，payload ≤ 20B
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import re
import sys
from pathlib import Path

from bless import BlessServer, GATTAttributePermissions, GATTCharacteristicProperties

from .events import RxFrame, SubscriptionStarted
from .mac import adapter_hint, adapter_mac

LOGGER = logging.getLogger(__name__)

DEFAULT_SERVICE_UUID = "0000f1d0-0000-1000-8000-00805f9b34fb"
DEFAULT_NAME_PREFIX = "JJZD:"


def derive_uuid(service_uuid: str, offset: int) -> str:
    """从服务 UUID 派生特征 UUID（16 位别名 +1 / +2）。"""
    prefix, suffix = service_uuid.split("-", 1)
    return f"{int(prefix, 16) + offset:08x}-{suffix}"


def default_advertise_name(prefix: str = DEFAULT_NAME_PREFIX) -> str:
    """广播名 JJZD:<适配器MAC大写无冒号>；取不到 MAC 时回退 JJZD:SIM-01。"""
    mac = adapter_mac()
    if mac:
        return prefix + mac.replace(":", "").upper()
    return prefix + "SIM-01"


class GattServer:
    """把 BLE IO 桥接进 simulator 事件队列；本类是唯一感知 bless 的模块。"""

    def __init__(self, simulator, name: str = "JJZD:SIM-01",
                 service_uuid: str = DEFAULT_SERVICE_UUID,
                 use_mgmt_adv: bool = False) -> None:
        self.sim = simulator
        self.name = name
        self.service_uuid = service_uuid.lower()
        self.write_char_uuid = derive_uuid(self.service_uuid, 1)
        self.notify_char_uuid = derive_uuid(self.service_uuid, 2)
        self.use_mgmt_adv = use_mgmt_adv
        self.server = BlessServer(name=name, adapter=adapter_hint())
        self._greeted = False
        self._last_known: tuple[bool, str | None] = (False, None)

    async def start(self) -> None:
        server = self.server
        await server.add_new_service(self.service_uuid)
        await server.add_new_characteristic(
            self.service_uuid, self.write_char_uuid,
            GATTCharacteristicProperties.write, None,
            GATTAttributePermissions.writeable)
        await server.add_new_characteristic(
            self.service_uuid, self.notify_char_uuid,
            GATTCharacteristicProperties.notify, None,
            GATTAttributePermissions.readable)
        server.write_request_func = self._on_write  # BaseBlessServer 的注册入口

        last_error: Exception | None = None
        started = False
        for attempt in range(1, 61):
            try:
                await server.start()
                started = True
                break
            except Exception as error:
                last_error = error
                no_adapter = "No adapter" in str(error)
                if not no_adapter and attempt >= 5:
                    break
                delay = 5 if no_adapter else 3
                LOGGER.warning("BLE 启动失败（第 %d 次）: %s，%ds 后重试",
                               attempt, error, delay)
                await asyncio.sleep(delay)
        if not started:
            raise last_error if last_error else RuntimeError("BLE 启动失败")
        LOGGER.info("BLE 外设已启动: name=%s service=%s",
                    self.name, self.service_uuid)
        if self.use_mgmt_adv:
            await self._switch_to_mgmt_advertising()

    def _mgmt_index(self) -> int:
        """MGMT 命令用的适配器索引：从适配器 hint 的 hciN 后缀解析。"""
        match = re.search(r"(\d+)$", adapter_hint())
        return int(match.group(1)) if match else 0

    def _start_name_in_adv(self) -> None:
        """Linux 专属：经内核 MGMT 再注册一个「设备名在 ADV 包本体」的广告实例。

        BlueZ/bless 只能把名字放进 scan response，不做 scan req/rsp 握手的
        简易扫描器列不出设备；MGMT 原始 adv data 内嵌名字可进 ADV 包本体。
        失败不致命（bless 广播仍在）。
        """
        if not sys.platform.startswith("linux"):
            return
        from . import mgmt_adv
        try:
            mgmt_adv.add_name_advertisement(self._mgmt_index(), self.name,
                                            force=True)
        except Exception:
            LOGGER.exception("MGMT 名字进广播包注册失败（不影响主广播）")

    async def _switch_to_mgmt_advertising(self) -> None:
        """名字进 ADV 包本体：先停 BlueZ 广播，再注册 MGMT 广播。

        两套广播并存时，BlueZ 已设置的 ADV 数据可能覆盖 MGMT 实例的数据，
        扫不到名字；先停 BlueZ 广播，确保 MGMT 实例的数据生效。
        GATT 服务仍由 bless 注册，停的只是广播。
        """
        app = getattr(self.server, "app", None)
        adapter = getattr(self.server, "adapter", None)
        if app is None or adapter is None:
            LOGGER.warning("bless 内部对象不可用，无法停用 BlueZ 广播")
        else:
            try:
                await app.stop_advertising(adapter)
                LOGGER.info("已停用 BlueZ 广播，改用 MGMT 广播承载设备名")
            except Exception:
                LOGGER.exception("停用 BlueZ 广播失败（MGMT 广播仍会尝试注册）")
        self._start_name_in_adv()

    def _stop_name_in_adv(self) -> None:
        if not self.use_mgmt_adv or not sys.platform.startswith("linux"):
            return
        from . import mgmt_adv
        try:
            mgmt_adv.remove_name_advertisement(self._mgmt_index())
        except Exception:
            LOGGER.debug("MGMT 广告实例注销失败", exc_info=True)

    async def stop(self) -> None:
        self._stop_name_in_adv()
        await self.server.stop()
        LOGGER.info("BLE 外设已停止")

    async def poll(self) -> tuple[bool, str | None]:
        """轮询中心连接状态：connected + 中心标识（尽力而为）。

        Linux：`bluetoothctl devices Connected`（bless 的订阅表在中心掉线时可能残留）。
        macOS：从 CoreBluetooth 订阅表取中心 UUID。
        """
        if sys.platform.startswith("linux"):
            result = await self._poll_bluez()
        else:
            result = await self._poll_darwin()
        self._last_known = result
        return result

    async def ensure_advertising(self) -> None:
        """Linux 专用：BlueZ 在中心连接-断开后可能丢失广告实例，
        检测到后补挂（bless 不会自动恢复）。"""
        if not sys.platform.startswith("linux"):
            return
        if self.use_mgmt_adv:
            # MGMT 模式只维护自己的广播；重启 BlueZ 广播可能覆盖 ADV 数据
            self._ensure_name_in_adv()
            return
        app = getattr(self.server, "app", None)
        adapter = getattr(self.server, "adapter", None)
        if app is None or adapter is None:
            return
        try:
            if not await app.is_advertising(adapter):
                LOGGER.warning("BLE 广播丢失（BlueZ 连接后释放），重新注册")
                await app.start_advertising(adapter)
        except Exception:
            LOGGER.exception("BLE 广播恢复失败")

    def _ensure_name_in_adv(self) -> None:
        """MGMT 实例在 bluetoothd 重启/适配器复位后会丢，周期性幂等补挂。"""
        from . import mgmt_adv
        try:
            mgmt_adv.add_name_advertisement(self._mgmt_index(), self.name)
        except Exception:
            LOGGER.debug("MGMT 名字广播实例补挂失败", exc_info=True)

    async def _poll_darwin(self) -> tuple[bool, str | None]:
        try:
            connected = await self.server.is_connected()
        except Exception:
            connected = False
        central: str | None = None
        delegate = getattr(self.server, "peripheral_manager_delegate", None)
        if delegate is not None:
            subscriptions = getattr(delegate, "_central_subscriptions", None) or {}
            if subscriptions:
                central = next(iter(subscriptions))
        return connected, central

    async def _poll_bluez(self) -> tuple[bool, str | None]:
        try:
            process = await asyncio.create_subprocess_exec(
                "bluetoothctl", "devices", "Connected",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=3.0)
            lines = [line for line in stdout.decode("utf-8", "replace").splitlines() if line.strip()]
            if not lines:
                return False, None
            parts = lines[0].split(None, 2)
            mac = parts[1] if len(parts) > 1 else "?"
            name = parts[2] if len(parts) > 2 else None
            return True, f"{name}({mac})" if name else mac
        except Exception:
            LOGGER.debug("bluetoothctl 连接轮询失败", exc_info=True)
            return self._last_known

    def _on_write(self, characteristic, value) -> None:
        frame = bytes(value)
        LOGGER.debug("RX ← %s", frame.hex(" ").upper())
        if not self._greeted:
            # 主机第一帧到达即视为连接建立（本协议不主动推全量，等主机显式查询）
            self._greeted = True
            self.sim.post(SubscriptionStarted())
        self.sim.post(RxFrame(frame))

    def on_disconnected(self) -> None:
        """bless 未暴露断开回调；保留接口供后续轮询 is_connected 实现重连欢迎。"""
        self._greeted = False

    async def notify(self, frame: bytes) -> None:
        characteristic = self.server.get_characteristic(self.notify_char_uuid)
        characteristic.value = bytearray(frame)
        self.server.update_value(self.service_uuid, self.notify_char_uuid)
