"""电脑端 BLE 主机自检脚本（bleak）。

在另一台电脑上扫描广播名为 JJZD:* 的模拟器，逐项验证协议。

用法::

    pip install bleak
    python tools/test_client.py
    python tools/test_client.py --address AA:BB:CC:DD:EE:FF
    python tools/test_client.py --api http://<树莓派IP>:8080   # 自动触发入座

不依赖浏览器的验证路径：Safari / Firefox 用户也能用它自检。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.request
from pathlib import Path

from bleak import BleakClient, BleakScanner

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from toilet_sim import protocol  # noqa: E402

SERVICE_UUID = "0000f1d0-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000f1d1-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000f1d2-0000-1000-8000-00805f9b34fb"
NAME_PREFIX = "JJZD:"

PASS = "PASS"
FAIL = "FAIL"
SKIP = "SKIP"


class Runner:
    """收集通知帧 + 逐项断言 + 汇总结果。"""

    def __init__(self, client: BleakClient) -> None:
        self.client = client
        self.rx: list[bytes] = []
        self.results: list[tuple[str, str, str]] = []
        self.sn = 0

    def on_notify(self, _sender, data: bytearray) -> None:
        self.rx.append(bytes(data))

    def next_sn(self) -> int:
        self.sn = self.sn % 255 + 1
        return self.sn

    def drain(self) -> list[protocol.ParsedFrame]:
        frames = [protocol.parse_frame(frame) for frame in self.rx]
        self.rx.clear()
        return frames

    async def collect(self, delay: float = 0.35) -> list[protocol.ParsedFrame]:
        await asyncio.sleep(delay)
        return self.drain()

    def record(self, name: str, status: str, detail: str = "") -> None:
        self.results.append((name, status, detail))
        print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))

    async def write(self, frame: bytes) -> None:
        await self.client.write_gatt_char(WRITE_UUID, frame, response=True)

    async def control(self, points: list[tuple[int, int]]) -> list[protocol.ParsedFrame]:
        await self.write(protocol.build_control_frame(self.next_sn(), points))
        return await self.collect()

    # ── 单项检查 ────────────────────────────────────────────────
    @staticmethod
    def find(frames, kind):
        return [frame for frame in frames if frame.kind is kind]

    def check_heartbeat(self, frames) -> None:
        versions = self.find(frames, protocol.FrameKind.VERSION_ACK)
        if versions and versions[0].data == bytes(protocol.PROTOCOL_VERSION):
            self.record("心跳 5 字节 → 版本应答", PASS,
                        f"{'.'.join(map(str, versions[0].data))}")
        else:
            self.record("心跳 5 字节 → 版本应答", FAIL, f"收到 {len(frames)} 帧")

    def check_full_status(self, frames) -> None:
        full = self.find(frames, protocol.FrameKind.FULL_STATUS)
        points = [point for frame in full for point in frame.points]
        addrs = [address for address, _ in points]
        if len(full) == 2 and addrs == list(range(1, 17)):
            self.record("全量查询 → 两帧 11+5", PASS,
                        f"sn={[frame.sn for frame in full]}")
        else:
            self.record("全量查询 → 两帧 11+5", FAIL, f"帧数={len(full)}")

    async def check_lid_ring(self) -> None:
        frames = await self.control([(1, 1)])          # 开盖
        acks = self.find(frames, protocol.FrameKind.CONTROL_ACK)
        reports = self.find(frames, protocol.FrameKind.STATUS_REPORT)
        ok = (acks and acks[0].points == [(1, 1)]
              and any((12, 1) in report.points for report in reports))
        self.record("开盖 → ACK 1 + 12=1", PASS if ok else FAIL)

        frames = await self.control([(2, 1)])          # 开圈
        reports = self.find(frames, protocol.FrameKind.STATUS_REPORT)
        ok = any((12, 2) in report.points for report in reports)
        self.record("开圈 → 12=2", PASS if ok else FAIL)

        frames = await self.control([(1, 0)])          # 关盖（圈开）
        reports = [point for report in self.find(frames, protocol.FrameKind.STATUS_REPORT)
                   for point in report.points]
        ok = (12, 1) in reports and (12, 0) in reports
        self.record("关盖（圈开）→ 12=1 再 12=0 两段", PASS if ok else FAIL,
                    str(reports))

    async def check_report_only_rejected(self) -> None:
        frames = await self.control([(12, 1)])
        acks = self.find(frames, protocol.FrameKind.CONTROL_ACK)
        ok = bool(acks) and acks[0].points == [(12, 0)]
        self.record("直写上报类地址 → ACK 0", PASS if ok else FAIL)

    async def check_unseated_wash(self) -> None:
        frames = await self.control([(4, 1)])
        acks = self.find(frames, protocol.FrameKind.CONTROL_ACK)
        reports = [point for report in self.find(frames, protocol.FrameKind.STATUS_REPORT)
                   for point in report.points]
        ok = (bool(acks) and acks[0].points == [(4, 0)]
              and (4, 1) in reports and (14, 1) not in reports)
        self.record("未着座奶狗洗 → ACK 0，4=1 仍上报，14 不变", PASS if ok else FAIL)

    async def check_flush(self) -> None:
        frames = await self.control([(3, 1)])
        acks = self.find(frames, protocol.FrameKind.CONTROL_ACK)
        reports = [point for report in self.find(frames, protocol.FrameKind.STATUS_REPORT)
                   for point in report.points]
        ok = (bool(acks) and acks[0].points == [(3, 1)] and (15, 1) in reports)
        self.record("冲水 → ACK 1 + 15=1", PASS if ok else FAIL)

    async def check_seated_wash(self, api_base: str | None) -> None:
        if not api_base:
            self.record("着座后奶狗洗 → ACK 1", SKIP,
                        "未提供 --api；可在 Web 面板点「入座」后手动观察")
            return
        request = urllib.request.Request(
            f"{api_base.rstrip('/')}/api/event",
            data=json.dumps({"event": "sit_down"}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=5):
                pass
        except OSError as error:
            self.record("着座后奶狗洗 → ACK 1", FAIL, f"触发入座失败：{error}")
            return
        await asyncio.sleep(0.3)
        self.drain()
        frames = await self.control([(4, 1)])
        acks = self.find(frames, protocol.FrameKind.CONTROL_ACK)
        reports = [point for report in self.find(frames, protocol.FrameKind.STATUS_REPORT)
                   for point in report.points]
        ok = (bool(acks) and acks[0].points == [(4, 1)] and (14, 1) in reports)
        self.record("着座后奶狗洗 → ACK 1 + 14=1", PASS if ok else FAIL)

        await self.control([(4, 0)])                    # 收尾：停洗

    def summary(self) -> int:
        failed = [name for name, status, _ in self.results if status == FAIL]
        print("\n===== 汇总 =====")
        print(f"通过 {sum(1 for _, s, _ in self.results if s == PASS)} / "
              f"失败 {len(failed)} / 跳过 "
              f"{sum(1 for _, s, _ in self.results if s == SKIP)}")
        for name in failed:
            print(f"  FAIL: {name}")
        return 1 if failed else 0


async def pick_device(address: str | None, timeout: float):
    if address:
        return address
    print(f"扫描 {NAME_PREFIX}* 设备（{timeout:.0f}s）…")
    found: list[tuple] = []

    def on_detect(device, adv) -> None:
        # macOS 的 device.name 是系统缓存名，真实广播名在 adv.local_name
        name = adv.local_name or device.name or ""
        uuids = {str(uuid).lower() for uuid in (adv.service_uuids or [])}
        if name.startswith(NAME_PREFIX) or SERVICE_UUID in uuids:
            found.append((device, name))

    async with BleakScanner(detection_callback=on_detect):
        await asyncio.sleep(timeout)
    if found:
        device, name = found[0]
        print(f"发现 {name or '(未命名)'} ({device.address})")
        return device
    return None


async def run(address: str | None, timeout: float, api_base: str | None) -> int:
    target = await pick_device(address, timeout)
    if target is None:
        print(f"未发现广播名前缀为 {NAME_PREFIX} 的设备。")
        return 2

    async with BleakClient(target, timeout=20) as client:
        print(f"已连接 {target}")
        runner = Runner(client)
        await client.start_notify(NOTIFY_UUID, runner.on_notify)
        try:
            await runner.write(protocol.build_heartbeat(runner.next_sn()))
            runner.check_heartbeat(await runner.collect())

            await runner.write(protocol.build_frame(
                protocol.HOST_HEAD, protocol.CMD_FULL_STATUS, runner.next_sn(), b""))
            runner.check_full_status(await runner.collect(0.5))

            await runner.check_lid_ring()
            await runner.check_report_only_rejected()
            await runner.check_unseated_wash()
            await runner.check_flush()
            await runner.check_seated_wash(api_base)
        finally:
            await client.stop_notify(NOTIFY_UUID)
    return runner.summary()


def main() -> int:
    parser = argparse.ArgumentParser(description="「净界之巅」模拟器主机端自检")
    parser.add_argument("--address", default=None, help="直接连接该地址，跳过扫描")
    parser.add_argument("--timeout", type=float, default=8.0, help="扫描时长（秒）")
    parser.add_argument("--api", default=None,
                        help="模拟器 Web 地址（如 http://192.168.1.20:8080），用于自动触发入座")
    args = parser.parse_args()
    try:
        return asyncio.run(run(args.address, args.timeout, args.api))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
