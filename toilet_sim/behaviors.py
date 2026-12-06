"""行为时间线与物理事件联动（纯函数，不依赖 device/dispatcher，可独立单测）。

行为注册表（state.behaviors 的 payload 按行为名解释）：
- "flush"：payload=(下一步序号,)，时间线见 FLUSH_STEPS
- "wash"：payload=停止时要清零的地址元组
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from .addresses import (FLUSH_STATE, LID_RING_STATE, MODE_DOG, MODE_LADY,
                         WASH_DURATION, WASH_MODE, WORK_STATE)

# 时间缩放：TOILET_SIM_TIME_SCALE=0.1 时 1 分钟行为 6 秒完成，方便演示/联调
TIMESCALE = float(os.environ.get("TOILET_SIM_TIME_SCALE", "1"))

# 冲水时间线：(相对上一步的延时秒, 该步写入值)
FLUSH_STEPS: dict[str, list[tuple[float, dict[int, int]]]] = {
    "flush": [(8.0, {FLUSH_STATE: 2}), (15.0, {FLUSH_STATE: 0})],
}
FLUSH_START_VALUES: dict[str, dict[int, int]] = {
    "flush": {FLUSH_STATE: 1},
}

# 到时清零：行为名 → 停止时清零的地址
TIMED_STOP_CLEAR: dict[str, tuple[int, ...]] = {
    "wash": (WASH_MODE, WORK_STATE),
}

# 清洗模式 → (工作状态值, 时长地址)
WASH_MODE_MAP: dict[int, tuple[int, int]] = {
    MODE_DOG: (1, WASH_DURATION),
    MODE_LADY: (2, WASH_DURATION),
}


@dataclass(frozen=True)
class BehaviorResult:
    changes: dict[int, int]  # 地址 → 新值（已过滤未变化项）
    timers: tuple[tuple[str, float], ...] = ()  # (行为名, 延时秒)
    behaviors: dict[str, tuple[int, ...]] = field(default_factory=dict)


def _merge(behaviors: dict[str, tuple[int, ...]], name: str,
           payload: tuple[int, ...]) -> dict[str, tuple[int, ...]]:
    updated = dict(behaviors)
    updated[name] = payload
    return updated


def _drop(behaviors: dict[str, tuple[int, ...]], *names: str) -> dict[str, tuple[int, ...]]:
    updated = dict(behaviors)
    for name in names:
        updated.pop(name, None)
    return updated


def _apply_changes(values: dict[int, int], changes: dict[int, int]) -> dict[int, int]:
    """只写入确实有变化的键，返回变化子集（调用方用于上报）。"""
    actual = {addr: v for addr, v in changes.items() if values.get(addr) != v}
    values.update(actual)
    return actual


def compose_lid_ring_state(lid_open: bool, ring_open: bool) -> int:
    """盖圈状态组合上报：全关 0 / 全开 2 / 其余一律 1（盖开圈关）。

    "盖关圈开"不可达——机械互锁保证圈开必先开盖。
    """
    if lid_open and ring_open:
        return 2
    if not lid_open and not ring_open:
        return 0
    return 1


def start_flush(name: str, values: dict[int, int],
                behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """启动冲水时间线：立即写起点值，注册第一步定时器。重复启动则从头来。"""
    steps = FLUSH_STEPS[name]
    changes = _apply_changes(values, dict(FLUSH_START_VALUES[name]))
    first_delay, _ = steps[0]
    return BehaviorResult(
        changes=changes,
        timers=((name, first_delay * TIMESCALE),),
        behaviors=_merge(behaviors, name, (1,)),
    )


def tick_flush(name: str, values: dict[int, int],
               behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """时间线推进。行为已被停止/断电摘除时 → 空变化（迟到定时器安全空转）。"""
    if name not in behaviors:
        return BehaviorResult(changes={})
    steps = FLUSH_STEPS[name]
    index = behaviors[name][0]
    if index < 1 or index > len(steps):
        return BehaviorResult(changes={}, behaviors=_drop(behaviors, name))
    _, step_values = steps[index - 1]
    changes = _apply_changes(values, dict(step_values))
    if index >= len(steps):
        return BehaviorResult(changes=changes, behaviors=_drop(behaviors, name))
    next_delay = steps[index][0]
    return BehaviorResult(
        changes=changes,
        timers=((name, next_delay * TIMESCALE),),
        behaviors=_merge(behaviors, name, (index + 1,)),
    )


def start_timed_stop(name: str, clear_addrs: tuple[int, ...], duration_minutes: float,
                     behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """清洗：注册到时清零定时器。"""
    return BehaviorResult(
        changes={},
        timers=((name, duration_minutes * 60.0 * TIMESCALE),),
        behaviors=_merge(behaviors, name, clear_addrs),
    )


def tick_timed_stop(name: str, values: dict[int, int],
                    behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """到时清零。停止/断电后行为已摘除 → 空转。"""
    if name not in behaviors:
        return BehaviorResult(changes={})
    changes = _apply_changes(values, {addr: 0 for addr in behaviors[name]})
    return BehaviorResult(changes=changes, behaviors=_drop(behaviors, name))


def start_wash(mode: int, values: dict[int, int],
               behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """启动清洗：写工作状态 + 按清洗时长档注册到时清零定时器。"""
    work, duration_addr = WASH_MODE_MAP[mode]
    result = start_timed_stop("wash", TIMED_STOP_CLEAR["wash"],
                              values.get(duration_addr, 3), behaviors)
    changes = _apply_changes(values, {WORK_STATE: work})
    return BehaviorResult(changes=changes, timers=result.timers,
                          behaviors=result.behaviors)


def stop_wash(values: dict[int, int],
              behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """停止清洗：清洗模式与工作状态归零，撤定时器。"""
    changes = _apply_changes(values, {WASH_MODE: 0, WORK_STATE: 0})
    return BehaviorResult(changes=changes, behaviors=_drop(behaviors, "wash"))


def stop_all(values: dict[int, int],
             behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """一键停止：清工作状态与行为注册表（盖/圈/冲水状态不受影响）。"""
    changes = _apply_changes(values, {WASH_MODE: 0, WORK_STATE: 0})
    return BehaviorResult(changes=changes, behaviors={})


def on_sat_down(values: dict[int, int],
                behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """入座：着座状态置 1。正在进行的清洗不中断。"""
    from .addresses import SEAT_STATE
    changes = _apply_changes(values, {SEAT_STATE: 1})
    return BehaviorResult(changes=changes, behaviors=behaviors)


def on_stood_up(values: dict[int, int],
                behaviors: dict[str, tuple[int, ...]]) -> BehaviorResult:
    """离座：着座状态置 0。正在进行的清洗不中断。"""
    from .addresses import SEAT_STATE
    changes = _apply_changes(values, {SEAT_STATE: 0})
    return BehaviorResult(changes=changes, behaviors=behaviors)
