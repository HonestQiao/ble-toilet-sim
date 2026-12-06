"""行为时间线单测：冲水/清洗/盖圈组合/物理事件。"""

from __future__ import annotations

from toilet_sim import behaviors as B
from toilet_sim.addresses import (FLUSH_STATE, MODE_DOG, MODE_LADY,
                                   WASH_DURATION, WASH_MODE, WORK_STATE)


def _values(mode=0, work=0, flush=0, duration=3):
    return {
        WASH_MODE: mode,
        WORK_STATE: work,
        FLUSH_STATE: flush,
        WASH_DURATION: duration,
    }


class TestComposeLidRing:
    def test_all_closed(self):
        assert B.compose_lid_ring_state(False, False) == 0

    def test_lid_only(self):
        assert B.compose_lid_ring_state(True, False) == 1

    def test_both_open(self):
        assert B.compose_lid_ring_state(True, True) == 2

    def test_ring_without_lid_is_unreachable_but_maps_to_one(self):
        # 机械互锁下不可达；函数仍给出确定值，避免出现第三种状态
        assert B.compose_lid_ring_state(False, True) == 1


class TestFlush:
    def test_start_writes_flushing_and_registers_timer(self):
        values = _values()
        result = B.start_flush("flush", values, {})
        assert result.changes == {FLUSH_STATE: 1}
        assert result.behaviors == {"flush": (1,)}
        assert len(result.timers) == 1
        assert result.timers[0][0] == "flush"
        assert result.timers[0][1] == 8.0 * B.TIMESCALE

    def test_tick_advances_then_clears(self):
        values = _values()
        state = B.start_flush("flush", values, {})
        second = B.tick_flush("flush", values, state.behaviors)
        assert second.changes == {FLUSH_STATE: 2}
        assert second.behaviors == {"flush": (2,)}
        assert second.timers[0][1] == 15.0 * B.TIMESCALE

        final = B.tick_flush("flush", values, second.behaviors)
        assert final.changes == {FLUSH_STATE: 0}
        assert final.behaviors == {}
        assert final.timers == ()

    def test_late_timer_is_noop(self):
        values = _values(flush=0)
        result = B.tick_flush("flush", values, {})
        assert result.changes == {}
        assert result.behaviors == {}


class TestWash:
    def test_start_wash_sets_work_state_and_duration_timer(self):
        values = _values(duration=4)
        result = B.start_wash(MODE_DOG, values, {})
        assert result.changes == {WORK_STATE: 1}
        assert result.behaviors == {"wash": (WASH_MODE, WORK_STATE)}
        assert result.timers[0][0] == "wash"
        assert result.timers[0][1] == 4 * 60.0 * B.TIMESCALE

    def test_lady_mode_maps_to_two(self):
        result = B.start_wash(MODE_LADY, _values(), {})
        assert result.changes == {WORK_STATE: 2}

    def test_tick_timed_stop_clears_mode_and_work(self):
        values = _values(mode=MODE_DOG, work=1)
        result = B.tick_timed_stop("wash", values, {"wash": (WASH_MODE, WORK_STATE)})
        assert result.changes == {WASH_MODE: 0, WORK_STATE: 0}
        assert result.behaviors == {}

    def test_stop_wash_clears_without_timer(self):
        values = _values(mode=MODE_LADY, work=2)
        result = B.stop_wash(values, {"wash": (WASH_MODE, WORK_STATE)})
        assert result.changes == {WASH_MODE: 0, WORK_STATE: 0}
        assert result.behaviors == {}
        assert result.timers == ()

    def test_stop_all_clears_everything(self):
        values = _values(mode=MODE_LADY, work=2)
        result = B.stop_all(values, {"wash": (WASH_MODE, WORK_STATE), "flush": (1,)})
        assert result.changes == {WASH_MODE: 0, WORK_STATE: 0}
        assert result.behaviors == {}


class TestPhysicalEvents:
    def test_sit_down_sets_seat(self):
        values = _values()
        result = B.on_sat_down(values, {})
        assert result.changes == {13: 1}

    def test_stood_up_clears_seat(self):
        values = _values()
        values[13] = 1
        result = B.on_stood_up(values, {})
        assert result.changes == {13: 0}

    def test_sit_down_does_not_touch_running_wash(self):
        values = _values(mode=MODE_DOG, work=1)
        result = B.on_sat_down(values, {"wash": (WASH_MODE, WORK_STATE)})
        assert result.changes == {13: 1}
        assert result.behaviors == {"wash": (WASH_MODE, WORK_STATE)}
