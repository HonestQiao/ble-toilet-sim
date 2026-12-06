"""协议地址元数据：「净界之巅」精简协议（16 个地址，1~16 连续）。

控制类（1~11）主机可写；上报类（12~16）只读——主机直写属协议违规，
设备回 ACK 0 拒绝，让违规在联调时立刻暴露。

本表是为教学**合成**的地址表，与任何真实产品的地址编号无关。
"""

from __future__ import annotations

# ── 控制类地址 ────────────────────────────────────────────────
LID_TOGGLE = 1      # 座盖开关
RING_TOGGLE = 2     # 座圈开关
FLUSH = 3           # 冲水
WASH_MODE = 4       # 清洗模式：0 停止 / 1 奶狗洗 / 2 女神洗
WASH_TEMP = 5       # 奶狗洗水温
WASH_INTENSITY = 6  # 奶狗洗强度
WASH_POSITION = 7   # 奶狗洗管位
LADY_TEMP = 8       # 女神洗水温
LADY_INTENSITY = 9  # 女神洗强度
LADY_POSITION = 10  # 女神洗管位
WASH_DURATION = 11  # 清洗时长（两种模式共用）

# ── 上报类地址（只读）──────────────────────────────────────────
LID_RING_STATE = 12  # 盖圈状态：0 全关 / 1 盖开圈关 / 2 全开
SEAT_STATE = 13      # 着座状态：0 离座 / 1 着座
WORK_STATE = 14      # 工作状态：0 空闲 / 1 奶狗洗中 / 2 女神洗中
FLUSH_STATE = 15     # 冲水状态：0 空闲 / 1 冲水中 / 2 蓄水中
FAULT_CODE = 16      # 故障码：0 正常 / 1~5 故障

# 清洗模式枚举
MODE_STOP = 0
MODE_DOG = 1     # 奶狗洗
MODE_LADY = 2    # 女神洗

# 地址 → 默认值
DEFAULTS: dict[int, int] = {
    LID_TOGGLE: 0, RING_TOGGLE: 0, FLUSH: 0, WASH_MODE: MODE_STOP,
    WASH_TEMP: 3, WASH_INTENSITY: 2, WASH_POSITION: 2,
    LADY_TEMP: 3, LADY_INTENSITY: 2, LADY_POSITION: 2,
    WASH_DURATION: 3,
    LID_RING_STATE: 0, SEAT_STATE: 0, WORK_STATE: 0,
    FLUSH_STATE: 0, FAULT_CODE: 0,
}

# 地址 → (min, max)，有档位/枚举约束的地址；未列入者按 0-255 放行
RANGES: dict[int, tuple[int, int]] = {
    LID_TOGGLE: (0, 1), RING_TOGGLE: (0, 1), FLUSH: (0, 1),
    WASH_MODE: (0, 2),
    WASH_TEMP: (1, 5), WASH_INTENSITY: (1, 3), WASH_POSITION: (1, 3),
    LADY_TEMP: (1, 5), LADY_INTENSITY: (1, 3), LADY_POSITION: (1, 3),
    WASH_DURATION: (1, 5),
    LID_RING_STATE: (0, 2), SEAT_STATE: (0, 1), WORK_STATE: (0, 2),
    FLUSH_STATE: (0, 2), FAULT_CODE: (0, 5),
}

# 地址 → 人类可读名称（日志 / 网页展示）
NAMES: dict[int, str] = {
    LID_TOGGLE: "座盖开关", RING_TOGGLE: "座圈开关", FLUSH: "冲水",
    WASH_MODE: "清洗模式",
    WASH_TEMP: "奶狗洗水温", WASH_INTENSITY: "奶狗洗强度", WASH_POSITION: "奶狗洗管位",
    LADY_TEMP: "女神洗水温", LADY_INTENSITY: "女神洗强度", LADY_POSITION: "女神洗管位",
    WASH_DURATION: "清洗时长",
    LID_RING_STATE: "盖圈状态", SEAT_STATE: "着座状态",
    WORK_STATE: "工作状态", FLUSH_STATE: "冲水状态", FAULT_CODE: "故障码",
}

# 地址 → 枚举值文本（取值有语义时才有）
VALUE_TEXTS: dict[int, dict[int, str]] = {
    WASH_MODE: {MODE_STOP: "停止", MODE_DOG: "奶狗洗", MODE_LADY: "女神洗"},
    LID_RING_STATE: {0: "全关", 1: "盖开圈关", 2: "全开"},
    SEAT_STATE: {0: "离座", 1: "着座"},
    WORK_STATE: {0: "空闲", 1: "奶狗洗中", 2: "女神洗中"},
    FLUSH_STATE: {0: "空闲", 1: "冲水中", 2: "蓄水中"},
    FAULT_CODE: {0: "正常", 1: "故障1", 2: "故障2", 3: "故障3", 4: "故障4", 5: "故障5"},
}

# 上报类：主机直写属协议违规 → ACK 0 拒绝
REPORT_ONLY: frozenset[int] = frozenset({
    LID_RING_STATE, SEAT_STATE, WORK_STATE, FLUSH_STATE, FAULT_CODE,
})


def default_state_values() -> dict[int, int]:
    return dict(DEFAULTS)


def is_valid_value(address: int, value: int) -> bool:
    low, high = RANGES.get(address, (0, 255))
    return low <= value <= high


def name_of(address: int) -> str:
    return NAMES.get(address, f"地址{address}")


def value_text(address: int, value: int) -> str:
    """取值的中文语义；无枚举定义时返回空串（调用方回退到数字）。"""
    return VALUE_TEXTS.get(address, {}).get(value, "")
