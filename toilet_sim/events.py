"""actor 事件全集。所有状态变更的唯一入口，三类事件源（BLE/Web/定时器）同权。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Union


@dataclass(frozen=True)
class RxFrame:
    """BLE 写特征收到一帧原始字节（dispatcher 负责解析/校验）。"""

    frame: bytes


@dataclass(frozen=True)
class TimerFired:
    """行为定时器到点。behavior 已不在 state.behaviors 中则为迟到空转，忽略。"""

    behavior: str


@dataclass(frozen=True)
class PersonSatDown:
    """入座。"""


@dataclass(frozen=True)
class PersonStoodUp:
    """离座。"""


@dataclass(frozen=True)
class PowerChanged:
    """断电/上电（模拟马桶重新上电，上电后重发全量）。"""

    on: bool


@dataclass(frozen=True)
class SubscriptionStarted:
    """主机订阅了 notify（CCCD 写入）。本协议不主动推全量，等主机显式查询。"""


@dataclass(frozen=True)
class FaultInjected:
    """故障注入（Web）：故障码按 0→1→2→3→4→5→0 循环。"""


Event = Union[
    RxFrame,
    TimerFired,
    PersonSatDown,
    PersonStoodUp,
    PowerChanged,
    SubscriptionStarted,
    FaultInjected,
]

# Web 面板按钮 → 事件工厂
PHYSICAL_EVENT_TYPES: dict[str, Callable[[], Event]] = {
    "sit_down": PersonSatDown,
    "stand_up": PersonStoodUp,
    "power_on": lambda: PowerChanged(on=True),
    "power_off": lambda: PowerChanged(on=False),
    "fault": FaultInjected,
}


def event_from_button(button: str) -> Event:
    factory = PHYSICAL_EVENT_TYPES.get(button)
    if factory is None:
        raise ValueError(f"未知物理事件按钮: {button}")
    return factory()
