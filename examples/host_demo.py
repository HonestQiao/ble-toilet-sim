"""最小主机端示例：扫描 → 连接 → 心跳 → 查全量 → 开盖。

    pip install bleak
    python examples/host_demo.py
"""

import asyncio
import sys
from pathlib import Path

from bleak import BleakClient, BleakScanner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from toilet_sim import protocol  # noqa: E402

WRITE_UUID = "0000f1d1-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000f1d2-0000-1000-8000-00805f9b34fb"


def on_notify(_sender, data):
    parsed = protocol.parse_frame(bytes(data))
    print("←", protocol.hex_encode(bytes(data)), parsed.points)


async def main() -> int:
    device = await BleakScanner.find_device_by_filter(
        lambda dev, _adv: (dev.name or "").startswith("JJZD:"), timeout=10)
    if device is None:
        print("未找到 JJZD:* 设备，先启动模拟器：python -m toilet_sim")
        return 1

    async with BleakClient(device) as client:
        print("已连接", device.name)
        await client.start_notify(NOTIFY_UUID, on_notify)

        await client.write_gatt_char(
            WRITE_UUID, protocol.build_heartbeat(1), response=True)
        await asyncio.sleep(0.3)

        query = protocol.build_frame(
            protocol.HOST_HEAD, protocol.CMD_FULL_STATUS, 2, b"")
        await client.write_gatt_char(WRITE_UUID, query, response=True)
        await asyncio.sleep(0.5)

        await client.write_gatt_char(
            WRITE_UUID, protocol.build_control_frame(3, [(1, 1)]), response=True)
        await asyncio.sleep(0.5)

        await client.stop_notify(NOTIFY_UUID)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
