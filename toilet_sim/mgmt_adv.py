"""Linux 内核 MGMT 直控广告：把设备名放进广播包本体（ADV data）。

背景：BlueZ D-Bus API（bless 走的路线）永远把 Complete Local Name 放进
scan response，不做 scan req/rsp 握手的简易扫描器看不到名字。
内核 MGMT Add Advertising 可把名字放进 ADV
包本体。本模块经 HCI control channel 直接下发，与 bless/BlueZ 的广告实例
并存（控制器分时复用空口）。

仅 Linux 可用；macOS CoreBluetooth 无此能力（名字固定走 scan response）。
"""

from __future__ import annotations

import logging
import os
import socket
import struct

LOGGER = logging.getLogger(__name__)

HCI_CHANNEL_CONTROL = 3

# macOS 无 AF_BLUETOOTH（此模块仅 Linux 可用），给常量兜底以便导入与单测
AF_BLUETOOTH = getattr(socket, "AF_BLUETOOTH", 31)
BTPROTO_HCI = getattr(socket, "BTPROTO_HCI", 1)

MGMT_OP_ADD_ADVERTISING = 0x003E
MGMT_OP_REMOVE_ADVERTISING = 0x003F

# 事件码（响应包头部的 opcode 字段是事件码，不是命令码）：
MGMT_EV_COMMAND_COMPLETE = 0x0001
MGMT_EV_COMMAND_STATUS = 0x0002

MGMT_ADV_FLAG_CONNECTABLE = 1 << 0
MGMT_ADV_FLAG_DISCOV = 1 << 1
MGMT_ADV_FLAG_MANAGED_FLAGS = 1 << 3
MGMT_ADV_FLAG_LOCAL_NAME = 1 << 7  # 内核 6.12 拒绝此标志，名字改用原始 adv data 内嵌

MGMT_STATUS_SUCCESS = 0x00

# 内核分配给本模块的实例号（0 = 让内核自动分配，这里固定便于幂等重挂）
INSTANCE = 0x01

# 原始广播数据元素
AD_TYPE_FLAGS = 0x01
AD_TYPE_UUID16_COMPLETE = 0x03
AD_TYPE_NAME_COMPLETE = 0x09
ADV_FLAGS_GENERAL = 0x06  # LE General Discoverable + BR/EDR Not Supported
SERVICE_UUID16 = 0xF1D0   # 本模拟器的 GATT 服务（BLE 基底下等价 128 位 UUID）

_STATUS_TEXT = {
    0x01: "未知命令",
    0x02: "未连接",
    0x03: "失败",
    0x07: "资源不足(实例数满?)",
    0x0C: "不支持",
    0x0D: "参数非法",
    0x0F: "适配器未上电",
    0x12: "被 rfkill 屏蔽",
    0x14: "权限不足（MGMT 需要 root 或 CAP_NET_ADMIN）",
}


class MgmtError(Exception):
    """MGMT 命令返回非 SUCCESS 状态。"""

    def __init__(self, status: int, opcode: int) -> None:
        self.status = status
        self.opcode = opcode
        text = _STATUS_TEXT.get(status, f"状态码 0x{status:02X}")
        super().__init__(f"MGMT op=0x{opcode:04X} 返回 {text}")


def _bind_control_channel(sock: socket.socket, index: int) -> None:
    """绑定 HCI control channel（MGMT 通道 3）。

    CPython 的 AF_BLUETOOTH HCI socket 绑定只支持 channel=RAW（tuple/打包
    传 control channel 均报 wrong format），必须用 libc bind + sockaddr_hci。
    """
    import ctypes

    class SockaddrHci(ctypes.Structure):
        _fields_ = [
            ("hci_family", ctypes.c_ushort),
            ("hci_dev", ctypes.c_ushort),
            ("hci_channel", ctypes.c_ushort),
        ]

    # control channel 必须绑 HCI_DEV_NONE(0xFFFF)，绑具体适配器会 EINVAL；
    # 目标适配器由 MGMT 命令头里的 index 字段指定
    addr = SockaddrHci(AF_BLUETOOTH, 0xFFFF, HCI_CHANNEL_CONTROL)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.bind(sock.fileno(), ctypes.byref(addr), ctypes.sizeof(addr)) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def _request(opcode: int, index: int, payload: bytes, timeout: float = 5.0) -> None:
    """发送一条 MGMT 命令并等待其 Command Complete/Status。

    响应包头部的事件码是 0x0001/0x0002（不是命令码），真正的命令 opcode
    在负载前 2 字节，状态码在负载第 3 字节。
    """
    sock = socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)
    try:
        sock.settimeout(timeout)
        _bind_control_channel(sock, index)
        sock.send(struct.pack("<HHH", opcode, index, len(payload)) + payload)
        while True:
            data = sock.recv(256)
            if len(data) < 9:
                continue
            ev, _idx, _length = struct.unpack_from("<HHH", data, 0)
            if ev not in (MGMT_EV_COMMAND_COMPLETE, MGMT_EV_COMMAND_STATUS):
                continue  # 无关事件（如 Advertising Added 通知）
            cmd, status = struct.unpack_from("<HB", data, 6)
            if cmd != opcode:
                continue  # 其他命令的响应
            if status != MGMT_STATUS_SUCCESS:
                raise MgmtError(status, opcode)
            return
    finally:
        sock.close()


def _build_adv_data(name: str) -> bytes:
    """手工构造 ADV 包本体数据：flags + 16 位服务 UUID + Complete Local Name。

    不依赖内核代管 AD Flags（与 DISCOV 标志冲突会 EINVAL），也不依赖
    LOCAL_NAME 标志（6.12 拒绝）。名字位置完全确定。
    总长 ≤31B：3 + 4 + (2+len(name))，名字最长 22 字符。
    """
    raw = name.encode("utf-8")
    if len(raw) > 22:
        raise ValueError(f"广播名过长（{len(raw)}>22），无法放入 ADV 包本体")
    return (bytes([2, AD_TYPE_FLAGS, ADV_FLAGS_GENERAL,
                   3, AD_TYPE_UUID16_COMPLETE,
                   SERVICE_UUID16 & 0xFF, SERVICE_UUID16 >> 8,
                   len(raw) + 1, AD_TYPE_NAME_COMPLETE]) + raw)


def _pack_add(name: str) -> bytes:
    """Add Advertising 参数（11 字节内核 6.8/6.12 通用布局）：实例1 +
    仅可连接（可发现性由自定义数据里的 AD Flags 表达，避免与内核冲突）+
    duration=0(常驻) timeout=0 + 自定义 ADV 数据（含名字）。"""
    data = _build_adv_data(name)
    flags = MGMT_ADV_FLAG_CONNECTABLE
    return (struct.pack("<BIHHBB", INSTANCE, flags, 0, 0, len(data), 0) + data)


# 上次成功注册时间（ensure 周期补挂的最小间隔）
_last_ok = 0.0
_RETRY_GAP = 30.0  # 重复 add 会重置实例，必须节流


def add_name_advertisement(index: int = 0, name: str = "", force: bool = False) -> None:
    """注册「名字在 ADV 包本体」的广告实例（幂等：30s 内跳过）。

    force=False 供周期性 ensure 调用；force=True 用于启动时立即注册。
    内核同实例重复 add 会成功但重置实例，故必须节流。
    """
    global _last_ok
    import time
    if not force and time.time() - _last_ok < _RETRY_GAP:
        return
    try:
        _request(MGMT_OP_ADD_ADVERTISING, index, _pack_add(name))
    except MgmtError:
        _last_ok = 0.0  # 失败则下次 ensure 重试
        raise
    _last_ok = time.time()
    LOGGER.info("MGMT 广告实例已注册：设备名在 ADV 包本体（%s）", name)


def remove_name_advertisement(index: int = 0) -> None:
    """注销广告实例（实例不存在时静默）。"""
    try:
        _request(MGMT_OP_REMOVE_ADVERTISING, index, struct.pack("<B", INSTANCE))
        LOGGER.info("MGMT 广告实例已注销")
    except MgmtError as error:
        if error.status in (0x03, 0x12):  # 不存在/已移除
            return
        raise


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    action = sys.argv[1] if len(sys.argv) > 1 else "add"
    hci_index = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    adv_name = sys.argv[3] if len(sys.argv) > 3 else "JJZD:MGMT-TEST"
    if action == "add":
        add_name_advertisement(hci_index, adv_name, force=True)
    elif action == "remove":
        remove_name_advertisement(hci_index)
    else:
        raise SystemExit(f"未知动作 {action}（add/remove）")
