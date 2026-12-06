"""地址表单测：数量、连续、取值范围、上报类、枚举文本。"""

from __future__ import annotations

from toilet_sim import addresses as A


def test_sixteen_contiguous_addresses():
    assert sorted(A.NAMES) == list(range(1, 17))
    assert sorted(A.DEFAULTS) == list(range(1, 17))
    assert sorted(A.RANGES) == list(range(1, 17))


def test_defaults_within_range():
    for address, value in A.DEFAULTS.items():
        low, high = A.RANGES[address]
        assert low <= value <= high, f"地址 {address} 默认值越界"


def test_report_only_addresses():
    assert A.REPORT_ONLY == frozenset({12, 13, 14, 15, 16})


def test_control_addresses_not_report_only():
    assert all(address not in A.REPORT_ONLY for address in range(1, 12))


def test_is_valid_value_boundaries():
    assert A.is_valid_value(A.WASH_TEMP, 1)
    assert A.is_valid_value(A.WASH_TEMP, 5)
    assert not A.is_valid_value(A.WASH_TEMP, 0)
    assert not A.is_valid_value(A.WASH_TEMP, 6)
    assert A.is_valid_value(A.WASH_MODE, 2)
    assert not A.is_valid_value(A.WASH_MODE, 3)


def test_wash_mode_texts():
    assert A.value_text(A.WASH_MODE, A.MODE_DOG) == "奶狗洗"
    assert A.value_text(A.WASH_MODE, A.MODE_LADY) == "女神洗"
    assert A.value_text(A.WASH_MODE, A.MODE_STOP) == "停止"


def test_lid_ring_state_texts():
    assert A.value_text(A.LID_RING_STATE, 0) == "全关"
    assert A.value_text(A.LID_RING_STATE, 1) == "盖开圈关"
    assert A.value_text(A.LID_RING_STATE, 2) == "全开"


def test_flush_state_texts():
    assert A.value_text(A.FLUSH_STATE, 0) == "空闲"
    assert A.value_text(A.FLUSH_STATE, 1) == "冲水中"
    assert A.value_text(A.FLUSH_STATE, 2) == "蓄水中"


def test_name_lookup_fallback():
    assert A.name_of(A.WASH_TEMP) == "奶狗洗水温"
    assert A.name_of(99) == "地址99"


def test_value_text_without_enum_returns_empty():
    assert A.value_text(A.WASH_TEMP, 3) == ""


def test_default_state_values_is_a_copy():
    first = A.default_state_values()
    first[A.WASH_MODE] = 2
    assert A.default_state_values()[A.WASH_MODE] == 0
