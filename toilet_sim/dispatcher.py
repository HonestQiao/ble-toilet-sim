"""命令分发器：Event → (新快照, 待 notify 帧序列, 定时器注册)。

纯逻辑核心，不依赖 bless/aiohttp；帧拼装全部走 protocol.py 的构造函数。
sn 约定：应答帧镜像请求 sn（不消耗自增序列）；主动帧用 state.next_sn。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from . import behaviors, protocol
from .addresses import FAULT_CODE
from .device import Timer, ToiletState, apply_control_points, replace
from .events import (Event, FaultInjected, PersonSatDown, PersonStoodUp,
                     PowerChanged, RxFrame, SubscriptionStarted, TimerFired)

LOGGER = logging.getLogger(__name__)

# 设备信息：版本/电压/功率(2B LE)/防护/频率/防水 + 型号与序列号(23B) = 31 字节
DEVICE_INFO = (bytes([0x01, 220, 0xE8, 0x03, 0x00, 50, 0x04, 0x00])
               + b"JJZD-SIM-0001".ljust(23, b"\x00"))

# 0x02 状态上报帧：6 + 3N ≤ 20 → 每帧最多 4 个点
MAX_POINTS_PER_REPORT = 4
# 0x03 全量帧：9 + N ≤ 20（不协商 MTU，默认 ATT MTU 23 / payload 20）→ 每帧最多 11 个连续值
MAX_VALUES_PER_FULL = 11

FLUSH_BEHAVIORS = ("flush",)


@dataclass(frozen=True)
class Handled:
    state: ToiletState
    frames: tuple[bytes, ...] = ()
    timers: tuple[Timer, ...] = ()


def _next_sn(sn: int) -> int:
    return sn + 1 if sn < 0xFF else 1


def _report_frames(sn: int, points: tuple[tuple[int, int], ...]) -> list[bytes]:
    """0x02 上报分帧（≤4 点/帧，sn 连续且 255 回绕）。"""
    frames: list[bytes] = []
    for i in range(0, len(points), MAX_POINTS_PER_REPORT):
        frames.append(protocol.build_status_report(sn, points[i:i + MAX_POINTS_PER_REPORT]))
        sn = _next_sn(sn)
    return frames


def full_status_frames(state: ToiletState) -> list[bytes]:
    """0x03 全量帧序列：按连续地址段切分，每帧 ≤11 个值（≤20B），sn 连续递增。

    地址空间连续且很小（16 个），正常切成一到两帧。
    """
    addrs = sorted(state.values)
    frames: list[bytes] = []
    sn = state.next_sn
    i = 0
    while i < len(addrs):
        run = [addrs[i]]
        j = i + 1
        while j < len(addrs) and addrs[j] == run[-1] + 1 and len(run) < MAX_VALUES_PER_FULL:
            run.append(addrs[j])
            j += 1
        frames.append(protocol.build_full_status(sn, run[0], [state.values[a] for a in run]))
        sn = _next_sn(sn)
        i = j
    return frames


def _handle_report(state: ToiletState, values: dict[int, int],
                   changes: dict[int, int],
                   behaviors_map: dict[str, tuple[int, ...]],
                   timers: tuple[tuple[str, float], ...]) -> Handled:
    """状态变化 → 新快照 + 0x02 上报帧 + 定时器。changes 为空则无帧无变更。"""
    if not changes:
        return Handled(state)
    frames = _report_frames(state.next_sn, tuple(changes.items()))
    new_state = replace(state, values=values, behaviors_=behaviors_map,
                        sn_step=len(frames))
    return Handled(new_state, tuple(frames),
                   tuple(Timer(n, d) for n, d in timers))


def handle(state: ToiletState, event: Event) -> Handled:
    """事件路由（simulator 每收一个事件调一次）。"""
    if isinstance(event, RxFrame):
        return _handle_frame(state, event.frame)
    if isinstance(event, TimerFired):
        return _handle_timer(state, event.behavior)
    if isinstance(event, SubscriptionStarted):
        # 本协议不主动推全量：主机显式查询（0x03）才回，避免"连上就炸一堆帧"
        return Handled(state)
    if isinstance(event, PowerChanged):
        return _handle_power(state, event.on)
    if isinstance(event, PersonSatDown):
        values = dict(state.values)
        result = behaviors.on_sat_down(values, dict(state.behaviors))
        return _handle_report(state, values, result.changes,
                              result.behaviors, result.timers)
    if isinstance(event, PersonStoodUp):
        values = dict(state.values)
        result = behaviors.on_stood_up(values, dict(state.behaviors))
        return _handle_report(state, values, result.changes,
                              result.behaviors, result.timers)
    if isinstance(event, FaultInjected):
        # 故障码 0→1→2→3→4→5→0 循环
        current = state.values.get(FAULT_CODE, 0)
        nxt = (current + 1) % 6
        values = dict(state.values)
        values[FAULT_CODE] = nxt
        return _handle_report(state, values, {FAULT_CODE: nxt}, dict(state.behaviors), ())
    return Handled(state)


def _handle_frame(state: ToiletState, frame: bytes) -> Handled:
    parsed = protocol.parse_frame(frame)
    if parsed.kind is protocol.FrameKind.UNKNOWN:
        return Handled(state)
    if parsed.kind is protocol.FrameKind.CONTROL:
        return _handle_control(state, parsed)
    if parsed.kind is protocol.FrameKind.HEARTBEAT:
        if not state.powered:
            return Handled(state)  # 断电静默，主机超时自会重连
        # 5 字节心跳 → 回 0x16 版本应答（兼心跳 ACK）。
        # 多带一个长度字节的普通帧形式不是心跳，设备不回应。
        if len(frame) == 5:
            return Handled(state, (protocol.build_version_ack(parsed.sn),))
        return Handled(state)
    if parsed.kind is protocol.FrameKind.FULL_STATUS:
        # 帧头区分方向：主机发来 = 请求全量；设备侧帧误入写特征 = 方向错误
        if frame[0] != protocol.HOST_HEAD:
            LOGGER.warning("方向错误：写特征收到设备侧帧 cmd=0x%02X", parsed.cmd)
            return Handled(state)
        frames = full_status_frames(state)
        return Handled(replace(state, sn_step=len(frames)), tuple(frames))
    if parsed.kind is protocol.FrameKind.NET_STATUS:
        # 各链路处理结果（非请求回显）
        ack = protocol.build_net_status_ack(parsed.sn)
        return Handled(state, (ack,))
    if parsed.kind is protocol.FrameKind.DEVICE_INFO_QUERY:
        return Handled(state, (protocol.build_device_info_ack(parsed.sn, DEVICE_INFO),))
    # 0x12/0x13（主机确认我们的上报）及其它：无需应答
    return Handled(state)


def _handle_control(state: ToiletState, parsed: protocol.ParsedFrame) -> Handled:
    new_state, results, effect = apply_control_points(state, parsed.points)
    frames: list[bytes] = [protocol.build_control_ack(parsed.sn, list(results))]
    # 盖/圈动作有行程，分两段上报（12=1 → 2 / 12=1 → 0），pre_reports 先行
    stages = [*effect.pre_reports]
    if effect.report:
        stages.append(effect.report)
    report_frames: list[bytes] = []
    sn = new_state.next_sn
    for stage in stages:
        if not stage:
            continue
        stage_frames = _report_frames(sn, stage)
        report_frames.extend(stage_frames)
        for _ in stage_frames:
            sn = _next_sn(sn)
    if report_frames:
        frames.extend(report_frames)
        new_state = replace(new_state, sn_step=len(report_frames))
    return Handled(new_state, tuple(frames), effect.timers)


def _send_full_state(state: ToiletState) -> Handled:
    if not state.powered:
        return Handled(state)
    frames = full_status_frames(state)
    return Handled(replace(state, sn_step=len(frames)), tuple(frames))


def _handle_power(state: ToiletState, on: bool) -> Handled:
    if on == state.powered:
        return Handled(state)
    if not on:
        new_state = replace(state, powered=False, behaviors_={})
        return Handled(replace(new_state, sn_step=0), ())
    new_state = replace(state, powered=True)
    return _send_full_state(new_state)


def _handle_timer(state: ToiletState, name: str) -> Handled:
    values = dict(state.values)
    behaviors_map = dict(state.behaviors)
    if name in FLUSH_BEHAVIORS:
        result = behaviors.tick_flush(name, values, behaviors_map)
    elif name == "wash":
        result = behaviors.tick_timed_stop(name, values, behaviors_map)
    else:
        return Handled(state)
    return _handle_report(state, values, result.changes,
                          result.behaviors, result.timers)
