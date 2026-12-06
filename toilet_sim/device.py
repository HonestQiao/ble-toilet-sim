"""马桶全局状态：不可变快照 ToiletState + 控制点落库（纯函数，可脱离 BLE 单测）。

状态流转唯一路径：dispatcher/simulator 持有快照 → 本模块产出新快照整体替换。
读者（心跳全量拼装/Web 广播）直接读快照引用，无锁。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace as dc_replace
from typing import Mapping

from . import behaviors
from .addresses import (FLUSH, FLUSH_STATE, LID_RING_STATE, LID_TOGGLE,
                         REPORT_ONLY, RING_TOGGLE, SEAT_STATE, WASH_MODE,
                         default_state_values, is_valid_value, name_of)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Timer:
    behavior: str
    delay: float


@dataclass(frozen=True)
class Effect:
    """一次状态变更的副作用（纯数据；帧拼装由 dispatcher 负责）。"""

    report: tuple[tuple[int, int], ...] = ()  # 需 0x02 上报的点（含派生联动）
    # 先于 report 发出的分段上报：盖/圈有行程，动作分两段（12=1 → 2 / 12=1 → 0）
    pre_reports: tuple[tuple[tuple[int, int], ...], ...] = ()
    timers: tuple[Timer, ...] = ()


@dataclass(frozen=True)
class ToiletState:
    values: Mapping[int, int]
    revision: int = 0
    next_sn: int = 1
    behaviors: Mapping[str, tuple[int, ...]] = field(default_factory=dict)
    powered: bool = True
    lid_open: bool = False   # 座盖独立位；盖圈状态(12) 由盖/圈组合得出
    ring_open: bool = False  # 座圈独立位

    @staticmethod
    def initial() -> ToiletState:
        return ToiletState(values=default_state_values())


def replace(state: ToiletState, *, values: dict[int, int] | None = None,
            behaviors_: dict[str, tuple[int, ...]] | None = None,
            powered: bool | None = None, sn_step: int = 0,
            lid_open: bool | None = None, ring_open: bool | None = None) -> ToiletState:
    """整体替换快照；内容有变化时 revision+1；sn_step 为本次已发送帧数。"""
    new_values = state.values if values is None else values
    new_behaviors = state.behaviors if behaviors_ is None else behaviors_
    new_powered = state.powered if powered is None else powered
    new_lid = state.lid_open if lid_open is None else lid_open
    new_ring = state.ring_open if ring_open is None else ring_open
    changed = (new_values != state.values or new_behaviors != state.behaviors
               or new_powered != state.powered
               or new_lid != state.lid_open or new_ring != state.ring_open)
    return dc_replace(
        state,
        values=new_values,
        behaviors=new_behaviors,
        powered=new_powered,
        lid_open=new_lid,
        ring_open=new_ring,
        revision=state.revision + (1 if changed else 0),
        next_sn=state.next_sn + sn_step,
    )


def is_seated(values: dict[int, int]) -> bool:
    """着座状态(13)：1=着座，0=离座（缺省按离座处理）。"""
    return values.get(SEAT_STATE, 0) == 1


def apply_control_points(
    state: ToiletState, points: list[tuple[int, int]]
) -> tuple[ToiletState, tuple[tuple[int, int], ...], Effect]:
    """控制帧落库：校验 → 触发类走 behaviors 联动 → 档位类直写。

    返回 (新快照, ACK 结果集[(addr, 0/1)]（与请求同序), Effect)。
    断电状态下全部应答 0、不改状态。
    """
    if not state.powered:
        return state, tuple((addr, 0) for addr, _ in points), Effect()

    values = dict(state.values)
    behaviors_map = dict(state.behaviors)
    report: dict[int, int] = {}
    pre_stages: list[tuple[tuple[int, int], ...]] = []
    timers: list[Timer] = []
    results: list[tuple[int, int]] = []
    lid_open, ring_open = state.lid_open, state.ring_open

    def merge(result: behaviors.BehaviorResult) -> None:
        nonlocal behaviors_map
        report.update(result.changes)
        timers.extend(Timer(name, delay) for name, delay in result.timers)
        behaviors_map = result.behaviors

    for address, value in points:
        if address in REPORT_ONLY:
            # 上报类地址：主机直写属协议违规 → ACK 0 暴露，不改状态不上报
            LOGGER.warning("协议违规: 主机下发「上报-only」地址 %s(%d)=%d，已拒绝",
                           name_of(address), address, value)
            results.append((address, 0))
            continue
        if not is_valid_value(address, value):
            results.append((address, 0))
            continue
        if address == LID_TOGGLE:
            lid_open = value == 1
            if not lid_open:
                # 机械互锁：关盖时圈跟着关。机构有行程，分两段上报
                # 12=1（盖已关、圈在收）→ 12=0（全关）
                if ring_open and values.get(LID_RING_STATE) == 2:
                    pre_stages.append(((LID_RING_STATE, 1),))
                ring_open = False
            target = behaviors.compose_lid_ring_state(lid_open, ring_open)
            if values.get(LID_RING_STATE) != target:
                values[LID_RING_STATE] = target
                report[LID_RING_STATE] = target
            results.append((address, 1))
        elif address == RING_TOGGLE:
            ring_open = value == 1
            if ring_open and not lid_open:
                # 机械互锁：盖关着开圈会自动先开盖，分两段 12=1 → 12=2
                lid_open = True
                pre_stages.append(((LID_RING_STATE, 1),))
            target = behaviors.compose_lid_ring_state(lid_open, ring_open)
            if values.get(LID_RING_STATE) != target:
                values[LID_RING_STATE] = target
                report[LID_RING_STATE] = target
            results.append((address, 1))
        elif address == FLUSH:
            merge(behaviors.start_flush("flush", values, behaviors_map))
            results.append((address, 1))
        elif address == WASH_MODE:
            previous = values.get(address, 0)
            values[address] = value
            if previous != value:
                report[address] = value
            if value == 0:
                merge(behaviors.stop_wash(values, behaviors_map))
                results.append((address, 1))
            elif is_seated(values):
                merge(behaviors.start_wash(value, values, behaviors_map))
                results.append((address, 1))
            else:
                # 离座时拒绝执行（ACK 0，主机据此播「请先坐下」），
                # 但选择值仍写入并上报——用户的意图不该丢
                results.append((address, 0))
        else:
            # 档位类（5~11）：离座也能设，只落库 + 上报，无副作用
            if values.get(address) != value:
                values[address] = value
                report[address] = value
            results.append((address, 1))

    effect = Effect(report=tuple(report.items()),
                    pre_reports=tuple(pre_stages), timers=tuple(timers))
    return (replace(state, values=values, behaviors_=behaviors_map,
                    lid_open=lid_open, ring_open=ring_open),
            tuple(results), effect)
