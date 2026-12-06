"""设备状态与控制点落库单测（纯函数，不碰 BLE）。"""

from __future__ import annotations

from toilet_sim import device
from toilet_sim.addresses import (FLUSH_STATE, LID_RING_STATE, SEAT_STATE,
                                   WASH_MODE, WORK_STATE, LID_TOGGLE,
                                   RING_TOGGLE, FLUSH)


def _apply(state, points):
    return device.apply_control_points(state, points)


class TestInitialState:
    def test_all_defaults_zero_and_revision_zero(self):
        state = device.ToiletState.initial()
        assert state.revision == 0
        assert state.powered is True
        assert state.lid_open is False and state.ring_open is False
        assert state.values[LID_RING_STATE] == 0
        assert state.values[SEAT_STATE] == 0


class TestAccumulator:
    def test_ladder_points_write_and_report(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(5, 4), (11, 5)])
        assert ack == ((5, 1), (11, 1))
        assert state.values[5] == 4
        assert state.values[11] == 5
        assert dict(effect.report) == {5: 4, 11: 5}

    def test_same_value_is_ack_but_not_reported(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(5, 3)])
        assert ack == ((5, 1),)
        assert effect.report == ()

    def test_out_of_range_rejected(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(5, 9)])
        assert ack == ((5, 0),)
        assert state.values[5] == 3
        assert effect.report == ()

    def test_report_only_address_rejected(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(12, 1)])
        assert ack == ((12, 0),)
        assert state.values[LID_RING_STATE] == 0
        assert effect.report == ()

    def test_power_off_rejects_everything(self):
        base = device.replace(device.ToiletState.initial(), powered=False)
        state, ack, effect = _apply(base, [(1, 1), (4, 1)])
        assert ack == ((1, 0), (4, 0))
        assert state is base
        assert effect.report == ()

    def test_immutable_snapshot(self):
        base = device.ToiletState.initial()
        before = dict(base.values)
        _apply(base, [(5, 5)])
        assert dict(base.values) == before


class TestLidRing:
    def test_open_lid_reports_half_state(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(LID_TOGGLE, 1)])
        assert ack == ((LID_TOGGLE, 1),)
        assert state.lid_open is True and state.ring_open is False
        assert dict(effect.report) == {LID_RING_STATE: 1}
        assert effect.pre_reports == ()

    def test_open_ring_auto_opens_lid_two_stage(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(RING_TOGGLE, 1)])
        assert ack == ((RING_TOGGLE, 1),)
        assert state.lid_open is True and state.ring_open is True
        assert effect.pre_reports == (((LID_RING_STATE, 1),),)
        assert dict(effect.report) == {LID_RING_STATE: 2}

    def test_close_lid_also_closes_ring_two_stage(self):
        opened, _, _ = _apply(device.ToiletState.initial(), [(RING_TOGGLE, 1)])
        state, ack, effect = _apply(opened, [(LID_TOGGLE, 0)])
        assert ack == ((LID_TOGGLE, 1),)
        assert state.lid_open is False and state.ring_open is False
        assert effect.pre_reports == (((LID_RING_STATE, 1),),)
        assert dict(effect.report) == {LID_RING_STATE: 0}

    def test_close_ring_only_reports_half_state(self):
        opened, _, _ = _apply(device.ToiletState.initial(), [(RING_TOGGLE, 1)])
        state, ack, effect = _apply(opened, [(RING_TOGGLE, 0)])
        assert ack == ((RING_TOGGLE, 1),)
        assert state.lid_open is True and state.ring_open is False
        assert dict(effect.report) == {LID_RING_STATE: 1}
        assert effect.pre_reports == ()

    def test_same_lid_value_makes_no_report(self):
        opened, _, _ = _apply(device.ToiletState.initial(), [(LID_TOGGLE, 1)])
        state, ack, effect = _apply(opened, [(LID_TOGGLE, 1)])
        assert ack == ((LID_TOGGLE, 1),)
        assert effect.report == ()


class TestWashInterlock:
    def test_unseated_wash_rejected_but_value_written(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(WASH_MODE, 1)])
        assert ack == ((WASH_MODE, 0),)
        assert state.values[WASH_MODE] == 1     # 用户意图落库
        assert state.values[WORK_STATE] == 0   # 但没开始洗
        assert dict(effect.report) == {WASH_MODE: 1}
        assert effect.timers == ()

    def test_seated_wash_starts(self):
        seated = device.ToiletState.initial()
        seated = device.replace(seated, values={**seated.values, SEAT_STATE: 1})
        state, ack, effect = _apply(seated, [(WASH_MODE, 2)])
        assert ack == ((WASH_MODE, 1),)
        assert state.values[WORK_STATE] == 2
        assert dict(effect.report) == {WASH_MODE: 2, WORK_STATE: 2}
        assert [timer.behavior for timer in effect.timers] == ["wash"]

    def test_stop_mode_clears_and_cancels_timer(self):
        seated = device.replace(device.ToiletState.initial(),
                                values={**device.ToiletState.initial().values,
                                        SEAT_STATE: 1, WASH_MODE: 1, WORK_STATE: 1},
                                behaviors_={"wash": (WASH_MODE, WORK_STATE)})
        state, ack, effect = _apply(seated, [(WASH_MODE, 0)])
        assert ack == ((WASH_MODE, 1),)
        assert state.values[WORK_STATE] == 0
        assert "wash" not in state.behaviors


class TestFlush:
    def test_flush_registers_behavior(self):
        state, ack, effect = _apply(device.ToiletState.initial(), [(FLUSH, 1)])
        assert ack == ((FLUSH, 1),)
        assert state.values[FLUSH_STATE] == 1
        assert "flush" in state.behaviors
        assert effect.timers[0].behavior == "flush"
