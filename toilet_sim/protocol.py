"""「净界之巅」精简脱敏 BLE 协议 —— 帧编解码。

帧格式（小端）::

    普通帧:  head cmd sn len(1) data[len] crc16(2)
    心跳帧:  head cmd sn crc16(2)                     # 无数据区，故无长度字节，固定 5 字节
    全量帧:  head cmd sn start(2) count(2) data[count] crc16(2)   # 自带 start/count，故无长度字节

CRC16-MODBUS（poly 0xA001, init 0xFFFF, 输入/输出反射, 无最终异或），低字节在前。

本协议是为教学与联调**合成**的一套协议：地址表、命令字、帧常量均为本项目自定，
与任何真实产品无关。详见 docs/PROTOCOL.md。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

# 帧头（按方向，互为反码）
HOST_HEAD = 0xA5    # 主机（AI 语音设备 / 遥控器）发出
DEVICE_HEAD = 0x5A  # 设备（马桶）发出

# 主机 → 设备
CMD_CONTROL = 0x01
CMD_FULL_STATUS = 0x03
CMD_NET_STATUS = 0x04
CMD_DEVICE_INFO = 0x05
CMD_HEARTBEAT = 0x06

# 设备 → 主机（应答号 = 请求号 | 0x10，低位命令类型、高位应答标志）
CMD_STATUS_REPORT = 0x02
CMD_CONTROL_ACK = 0x11
CMD_STATUS_REPORT_ACK = 0x12
CMD_FULL_STATUS_ACK = 0x13
CMD_NET_STATUS_ACK = 0x14
CMD_DEVICE_INFO_ACK = 0x15
CMD_VERSION_ACK = 0x16

# 协议版本（心跳应答回的三字节）
PROTOCOL_VERSION = (1, 0, 0)


class FrameKind(enum.Enum):
    UNKNOWN = "unknown"
    CONTROL = "control"                # 0x01 控制下发
    STATUS_REPORT = "status_report"    # 0x02 状态上报
    FULL_STATUS = "full_status"        # 0x03 全量（查询/上报，帧头区分方向）
    NET_STATUS = "net_status"          # 0x04 网络状态查询
    DEVICE_INFO_QUERY = "device_info_query"  # 0x05 设备信息查询
    HEARTBEAT = "heartbeat"            # 0x06 心跳 / 版本查询
    CONTROL_ACK = "control_ack"        # 0x11 控制应答（逐点 0/1）
    STATUS_REPORT_ACK = "status_report_ack"  # 0x12
    FULL_STATUS_ACK = "full_status_ack"      # 0x13
    NET_STATUS_ACK = "net_status_ack"        # 0x14
    DEVICE_INFO_ACK = "device_info_ack"      # 0x15
    VERSION_ACK = "version_ack"              # 0x16


_KIND_FOR_CMD = {
    CMD_CONTROL: FrameKind.CONTROL,
    CMD_STATUS_REPORT: FrameKind.STATUS_REPORT,
    CMD_FULL_STATUS: FrameKind.FULL_STATUS,
    CMD_NET_STATUS: FrameKind.NET_STATUS,
    CMD_DEVICE_INFO: FrameKind.DEVICE_INFO_QUERY,
    CMD_HEARTBEAT: FrameKind.HEARTBEAT,
    CMD_CONTROL_ACK: FrameKind.CONTROL_ACK,
    CMD_STATUS_REPORT_ACK: FrameKind.STATUS_REPORT_ACK,
    CMD_FULL_STATUS_ACK: FrameKind.FULL_STATUS_ACK,
    CMD_NET_STATUS_ACK: FrameKind.NET_STATUS_ACK,
    CMD_DEVICE_INFO_ACK: FrameKind.DEVICE_INFO_ACK,
    CMD_VERSION_ACK: FrameKind.VERSION_ACK,
}


@dataclass(frozen=True)
class ParsedFrame:
    kind: FrameKind = FrameKind.UNKNOWN
    cmd: int = 0
    sn: int = 0
    points: list[tuple[int, int]] = field(default_factory=list)
    data: bytes = b""


def crc16_modbus(data: bytes) -> int:
    """CRC-16/MODBUS：标准测试向量 "123456789" → 0x4B37。"""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def _append_crc(frame: bytearray) -> None:
    crc = crc16_modbus(bytes(frame))
    frame.append(crc & 0xFF)  # 低字节在前
    frame.append((crc >> 8) & 0xFF)


def _encode_points(points: list[tuple[int, int]]) -> bytes:
    """控制点编码：每点 3 字节 addrLo addrHi value（16 位地址小端 + 1 字节值）。"""
    data = bytearray()
    for address, value in points:
        data.append(address & 0xFF)
        data.append((address >> 8) & 0xFF)
        data.append(value & 0xFF)
    return bytes(data)


def build_frame(head: int, cmd: int, sn: int, payload: bytes) -> bytes:
    if len(payload) > 0xFF:
        raise ValueError("普通帧 payload 超过 255 字节，请拆分多包发送")
    frame = bytearray([head, cmd, sn & 0xFF, len(payload)])
    frame.extend(payload)
    _append_crc(frame)
    return bytes(frame)


def build_heartbeat(sn: int) -> bytes:
    """心跳 / 版本查询：A5 06 sn crc —— 无数据区故无长度字节，固定 5 字节。

    设备回 0x16 版本应答（兼心跳 ACK）。注意：多带一个 0x00 长度字节的普通帧形式
    不是心跳，设备不会应答。
    """
    frame = bytearray([HOST_HEAD, CMD_HEARTBEAT, sn & 0xFF])
    _append_crc(frame)
    return bytes(frame)


def build_control_frame(sn: int, points: list[tuple[int, int]]) -> bytes:
    """控制下发：A5 01 sn len (addrLo addrHi value)* crc。"""
    return build_frame(HOST_HEAD, CMD_CONTROL, sn, _encode_points(points))


def build_status_report(sn: int, points: list[tuple[int, int]]) -> bytes:
    """状态上报：5A 02 sn len (addrLo addrHi value)* crc。"""
    return build_frame(DEVICE_HEAD, CMD_STATUS_REPORT, sn, _encode_points(points))


def build_control_ack(sn: int, results: list[tuple[int, int]]) -> bytes:
    """控制应答：5A 11 sn len (addrLo addrHi result)* crc，result 0=拒绝 1=接受。"""
    return build_frame(DEVICE_HEAD, CMD_CONTROL_ACK, sn, _encode_points(results))


def build_status_report_ack(sn: int, points: list[tuple[int, int]]) -> bytes:
    """主机确认收到状态上报：A5 12 sn len (addrLo addrHi 0/1)* crc。"""
    return build_frame(HOST_HEAD, CMD_STATUS_REPORT_ACK, sn, _encode_points(points))


def build_full_status(sn: int, start: int, values: list[int]) -> bytes:
    """全量上报：5A 03 sn start(2) count(2) data[count] crc（无长度字节）。

    count 即数据字节数（地址连续、每地址 1 字节值）。
    """
    count = len(values)
    frame = bytearray([
        DEVICE_HEAD,
        CMD_FULL_STATUS,
        sn & 0xFF,
        start & 0xFF,
        (start >> 8) & 0xFF,
        count & 0xFF,
        (count >> 8) & 0xFF,
    ])
    frame.extend(v & 0xFF for v in values)
    _append_crc(frame)
    return bytes(frame)


def build_full_status_ack(sn: int) -> bytes:
    """主机确认收到全量：A5 13 sn 00 crc。"""
    return build_frame(HOST_HEAD, CMD_FULL_STATUS_ACK, sn, b"")


def build_version_ack(sn: int, version: tuple[int, int, int] = PROTOCOL_VERSION) -> bytes:
    """心跳应答：5A 16 sn 03 D1 D2 D3 crc（版本三字节）。"""
    return build_frame(DEVICE_HEAD, CMD_VERSION_ACK, sn,
                       bytes(v & 0xFF for v in version))


def build_net_status_ack(sn: int, results: bytes = bytes([1, 1, 1])) -> bytes:
    """网络状态应答：5A 14 sn 03 r r r crc（各链路处理结果，非请求回显）。"""
    return build_frame(DEVICE_HEAD, CMD_NET_STATUS_ACK, sn, results)


def build_device_info_ack(sn: int, data: bytes) -> bytes:
    """设备信息应答：5A 15 sn len data crc。data 必须是 31 字节。"""
    if len(data) != 0x1F:
        raise ValueError(f"设备信息应答必须 31 字节，实际 {len(data)}")
    return build_frame(DEVICE_HEAD, CMD_DEVICE_INFO_ACK, sn, data)


def validate_frame(frame: bytes) -> bool:
    """长度与 CRC 校验。CRC 始终覆盖整帧（不含 CRC 自身），无例外分支。"""
    if len(frame) < 5:  # 最短合法帧：心跳 5 字节
        return False
    if frame[1] == CMD_HEARTBEAT and len(frame) == 5:
        pass  # 心跳：无数据区、无长度字节
    elif frame[1] == CMD_FULL_STATUS and frame[0] == DEVICE_HEAD:
        # 全量上报布局（设备→主机）：自带 start/count，无长度字节
        if len(frame) < 9:
            return False
        count = frame[5] | (frame[6] << 8)
        if len(frame) != count + 9:
            return False
    else:
        # 普通帧（含主机→设备的 0x03 全量查询：len=0 空数据）
        if len(frame) < 6:
            return False
        length = frame[3]
        if len(frame) != length + 6:
            return False
    expected = crc16_modbus(frame[:-2])
    got = frame[-2] | (frame[-1] << 8)
    return expected == got


def parse_frame(frame: bytes) -> ParsedFrame:
    """解码一帧；CRC/长度/帧头不合法时返回 kind=UNKNOWN。"""
    if not validate_frame(frame) or frame[0] not in (HOST_HEAD, DEVICE_HEAD):
        return ParsedFrame()
    kind = _KIND_FOR_CMD.get(frame[1], FrameKind.UNKNOWN)
    points: list[tuple[int, int]] = []
    data = b""
    if kind in (FrameKind.CONTROL, FrameKind.CONTROL_ACK,
                FrameKind.STATUS_REPORT, FrameKind.STATUS_REPORT_ACK):
        payload = frame[4:-2]
        points = [
            (payload[i] | (payload[i + 1] << 8), payload[i + 2])
            for i in range(0, len(payload) - 2, 3)
        ]
    elif kind is FrameKind.FULL_STATUS and frame[0] == DEVICE_HEAD:
        start = frame[3] | (frame[4] << 8)
        count = frame[5] | (frame[6] << 8)
        body = frame[7:-2]
        points = [(start + i, body[i]) for i in range(min(count, len(body)))]
    else:
        data = frame[4:-2]
    return ParsedFrame(kind=kind, cmd=frame[1], sn=frame[2], points=points, data=data)


def hex_encode(data: bytes) -> str:
    return " ".join(f"{byte:02X}" for byte in data)
