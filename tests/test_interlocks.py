"""互锁规则表逐条断言（对应 docs/PROTOCOL.md §4 的两张表）。

每条用例都走完整链路：控制帧 → dispatcher → ACK + 上报帧序列。
"""

from __future__ import annotations

import pytest

from toilet_sim import dispatcher, protocol
from toilet_sim.device import ToiletState
from toilet_sim.events import PersonSatDown, RxFrame


def _control(state, points, sn=1):
    handled = dispatcher.handle(state, RxFrame(protocol.build_control_frame(sn, points)))
    ack = protocol.parse_frame(handled.frames[0])
    reports = [protocol.parse_frame(f).points for f in handled.frames
               if protocol.parse_frame(f).kind is protocol.FrameKind.STATUS_REPORT]
    return handled.state, ack.points, reports


def _state_after(*controls):
    state = ToiletState.initial()
    for points in controls:
        state, _, _ = _control(state, points)
    return state


# ── 表 A：盖 / 圈机械互锁 ─────────────────────────────────────
LID_RING_CASES = [
    # (前置操作, 下发点, 期望 ACK 值, 期望上报序列)
    pytest.param([], [(1, 1)], 1, [[(12, 1)]], id="开盖-从全关"),
    pytest.param([[(1, 1)]], [(1, 1)], 1, [], id="开盖-已开盖无变化"),
    pytest.param([[(1, 1)]], [(1, 0)], 1, [[(12, 0)]], id="关盖-圈关"),
    pytest.param([[(2, 1)]], [(1, 0)], 1, [[(12, 1)], [(12, 0)]], id="关盖-圈开分两段"),
    pytest.param([], [(2, 1)], 1, [[(12, 1)], [(12, 2)]], id="开圈-盖关自动开盖分两段"),
    pytest.param([[(1, 1)]], [(2, 1)], 1, [[(12, 2)]], id="开圈-盖已开"),
    pytest.param([[(2, 1)]], [(2, 0)], 1, [[(12, 1)]], id="关圈"),
    pytest.param([], [(2, 0)], 1, [], id="关圈-已关无变化"),
    pytest.param([], [(1, 0)], 1, [], id="关盖-已关无变化"),
]


@pytest.mark.parametrize("preconditions,points,expected_ack,expected_reports", LID_RING_CASES)
def test_lid_ring_interlock(preconditions, points, expected_ack, expected_reports):
    state = _state_after(*preconditions)
    _, ack, reports = _control(state, points)
    assert ack == [(points[0][0], expected_ack)]
    assert reports == expected_reports


# ── 表 B：着座业务互锁 ───────────────────────────────────────
def test_wash_unseated_ack_zero_but_reports_choice():
    state, ack, reports = _control(ToiletState.initial(), [(4, 1)])
    assert ack == [(4, 0)]
    assert reports == [[(4, 1)]]
    assert state.values[14] == 0
    assert "wash" not in state.behaviors


def test_wash_seated_ack_one_and_starts_work():
    state = dispatcher.handle(ToiletState.initial(), PersonSatDown()).state
    state, ack, reports = _control(state, [(4, 2)])
    assert ack == [(4, 1)]
    assert reports == [[(4, 2), (14, 2)]]
    assert "wash" in state.behaviors


def test_stop_clears_mode_and_work():
    state = _state_after([(4, 1)])
    state = dispatcher.handle(state, PersonSatDown()).state
    state, _, _ = _control(state, [(4, 1)])
    _, ack, reports = _control(state, [(4, 0)])
    assert ack == [(4, 1)]
    assert reports == [[(4, 0), (14, 0)]]


@pytest.mark.parametrize("address", [12, 13, 14, 15, 16])
def test_report_only_write_rejected(address):
    state, ack, reports = _control(ToiletState.initial(), [(address, 1)])
    assert ack == [(address, 0)]
    assert reports == []


@pytest.mark.parametrize("address,value", [(5, 0), (5, 6), (6, 4), (11, 9), (16, 6)])
def test_out_of_range_write_rejected(address, value):
    state, ack, reports = _control(ToiletState.initial(), [(address, value)])
    assert ack == [(address, 0)]
    assert reports == []


def test_same_value_ack_but_no_report():
    _, ack, reports = _control(ToiletState.initial(), [(1, 0)])
    assert ack == [(1, 1)]
    assert reports == []


def test_ladder_write_allowed_while_unseated():
    state, ack, reports = _control(ToiletState.initial(), [(5, 4), (11, 5)])
    assert ack == [(5, 1), (11, 1)]
    assert reports == [[(5, 4), (11, 5)]]
    assert state.values[14] == 0   # 只落库，不启动清洗


def test_stop_does_not_touch_lid_or_flush():
    state = _state_after([(1, 1), (3, 1)])
    before = (state.lid_open, state.ring_open, state.values[15])
    state, _, _ = _control(state, [(4, 0)])
    assert (state.lid_open, state.ring_open, state.values[15]) == before
