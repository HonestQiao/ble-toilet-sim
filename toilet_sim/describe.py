"""帧与事件的中文语义描述（日志输出用）。"""

from __future__ import annotations

from . import protocol
from .addresses import name_of, value_text
from .events import (Event, FaultInjected, PersonSatDown, PersonStoodUp,
                     PowerChanged, RxFrame, SubscriptionStarted, TimerFired)


def describe_points(points: list[tuple[int, int]]) -> str:
    """控制点列表的中文描述：座盖开关=开(1=1) / 盖圈状态=全开(12=2)。"""
    parts: list[str] = []
    for address, value in points:
        text = value_text(address, value)
        label = f"{name_of(address)}={text}" if text else f"{name_of(address)}={value}"
        parts.append(f"{label}({address}={value})")
    return " ".join(parts) if parts else "(无)"


def describe_frame(frame: bytes) -> str:
    """一帧的中文语义。"""
    parsed = protocol.parse_frame(frame)
    if parsed.kind is protocol.FrameKind.UNKNOWN:
        return f"未识别帧 {frame.hex(' ').upper()}"
    kind = parsed.kind
    if kind is protocol.FrameKind.CONTROL:
        return f"控制下发: {describe_points(parsed.points)}"
    if kind is protocol.FrameKind.CONTROL_ACK:
        return f"控制应答: {describe_points(parsed.points)}"
    if kind is protocol.FrameKind.STATUS_REPORT:
        return f"状态上报: {describe_points(parsed.points)}"
    if kind is protocol.FrameKind.STATUS_REPORT_ACK:
        return f"上报确认: {describe_points(parsed.points)}"
    if kind is protocol.FrameKind.FULL_STATUS:
        return f"全量上报: {describe_points(parsed.points)}"
    if kind is protocol.FrameKind.FULL_STATUS_ACK:
        return "全量确认"
    if kind is protocol.FrameKind.NET_STATUS:
        return "网络状态查询"
    if kind is protocol.FrameKind.NET_STATUS_ACK:
        return f"网络状态应答: {list(parsed.data)}"
    if kind is protocol.FrameKind.DEVICE_INFO_QUERY:
        return "设备信息查询"
    if kind is protocol.FrameKind.DEVICE_INFO_ACK:
        model = parsed.data[8:].split(b"\x00")[0].decode("ascii", "replace")
        return f"设备信息应答: {model}"
    if kind is protocol.FrameKind.HEARTBEAT:
        return "心跳/版本查询"
    if kind is protocol.FrameKind.VERSION_ACK:
        return f"版本应答: {'.'.join(str(b) for b in parsed.data)}"
    return f"cmd=0x{parsed.cmd:02X}"


def describe_event_name(event: Event) -> str:
    """事件的中文名称。"""
    if isinstance(event, PersonSatDown):
        return "入座"
    if isinstance(event, PersonStoodUp):
        return "离座"
    if isinstance(event, PowerChanged):
        return "上电" if event.on else "断电"
    if isinstance(event, FaultInjected):
        return "故障注入"
    if isinstance(event, SubscriptionStarted):
        return "主机已订阅通知"
    if isinstance(event, TimerFired):
        return f"定时器到点: {event.behavior}"
    if isinstance(event, RxFrame):
        return "BLE 帧"
    return event.__class__.__name__
