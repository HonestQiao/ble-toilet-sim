"""命令分发器单测：事件路由、帧序列、应答镜像、断电静默。"""

from __future__ import annotations

from toilet_sim import dispatcher, protocol
from toilet_sim.device import ToiletState
from toilet_sim.events import (FaultInjected, PersonSatDown, PersonStoodUp,
                                PowerChanged, RxFrame, SubscriptionStarted,
                                TimerFired)


def _handle(state, event):
    return dispatcher.handle(state, event)


def _kinds(handled):
    return [protocol.parse_frame(frame).kind for frame in handled.frames]


class TestHeartbeat:
    def test_five_byte_heartbeat_gets_version_ack(self):
        handled = _handle(ToiletState.initial(), RxFrame(protocol.build_heartbeat(5)))
        assert len(handled.frames) == 1
        parsed = protocol.parse_frame(handled.frames[0])
        assert parsed.kind is protocol.FrameKind.VERSION_ACK
        assert parsed.sn == 5
        assert parsed.data == bytes([1, 0, 0])

    def test_heartbeat_with_length_byte_is_not_answered(self):
        # 6 字节普通帧形式不是心跳（协议特例：心跳无 len）
        frame = protocol.build_frame(protocol.HOST_HEAD, protocol.CMD_HEARTBEAT, 1, b"")
        assert _handle(ToiletState.initial(), RxFrame(frame)).frames == ()

    def test_powered_off_is_silent(self):
        off = PowerChanged(on=False)
        state = _handle(ToiletState.initial(), off).state
        handled = _handle(state, RxFrame(protocol.build_heartbeat(1)))
        assert handled.frames == ()


class TestFullStatus:
    def test_query_splits_into_two_frames(self):
        state = ToiletState.initial()
        handled = _handle(state,
                          RxFrame(protocol.build_frame(protocol.HOST_HEAD,
                                                       protocol.CMD_FULL_STATUS, 1, b"")))
        assert len(handled.frames) == 2
        first, second = (protocol.parse_frame(f) for f in handled.frames)
        assert first.kind is protocol.FrameKind.FULL_STATUS
        assert first.points == [(a, state.values[a]) for a in range(1, 12)]
        assert second.points == [(a, state.values[a]) for a in range(12, 17)]
        assert [first.sn, second.sn] == [1, 2]
        assert handled.state.next_sn == 3

    def test_each_frame_fits_single_mtu_payload(self):
        handled = _handle(ToiletState.initial(),
                          RxFrame(protocol.build_frame(protocol.HOST_HEAD,
                                                       protocol.CMD_FULL_STATUS, 1, b"")))
        assert all(len(frame) <= 20 for frame in handled.frames)

    def test_device_head_full_status_is_ignored(self):
        frame = protocol.build_full_status(1, 1, [0] * 4)
        assert _handle(ToiletState.initial(), RxFrame(frame)).frames == ()


class TestControl:
    def test_ack_comes_before_reports(self):
        frame = protocol.build_control_frame(7, [(1, 1)])
        handled = _handle(ToiletState.initial(), RxFrame(frame))
        kinds = _kinds(handled)
        assert kinds[0] is protocol.FrameKind.CONTROL_ACK
        assert protocol.parse_frame(handled.frames[0]).sn == 7
        assert kinds[1] is protocol.FrameKind.STATUS_REPORT
        assert protocol.parse_frame(handled.frames[1]).points == [(12, 1)]

    def test_unseated_wash_reports_value_but_rejects(self):
        frame = protocol.build_control_frame(1, [(4, 1)])
        handled = _handle(ToiletState.initial(), RxFrame(frame))
        ack = protocol.parse_frame(handled.frames[0])
        assert ack.points == [(4, 0)]
        assert protocol.parse_frame(handled.frames[1]).points == [(4, 1)]
        assert handled.state.values[14] == 0
        assert "wash" not in handled.state.behaviors

    def test_report_batching_limits_to_four_points(self):
        frame = protocol.build_control_frame(1, [(5, 4), (6, 3), (7, 1), (8, 5), (9, 1)])
        handled = _handle(ToiletState.initial(), RxFrame(frame))
        reports = [protocol.parse_frame(f) for f in handled.frames
                   if protocol.parse_frame(f).kind is protocol.FrameKind.STATUS_REPORT]
        assert len(reports) == 2
        assert len(reports[0].points) == 4
        assert len(reports[1].points) == 1

    def test_two_stage_lid_report_order(self):
        opened = _handle(ToiletState.initial(),
                         RxFrame(protocol.build_control_frame(1, [(2, 1)]))).state
        handled = _handle(opened, RxFrame(protocol.build_control_frame(2, [(1, 0)])))
        reports = [protocol.parse_frame(f).points for f in handled.frames
                   if protocol.parse_frame(f).kind is protocol.FrameKind.STATUS_REPORT]
        assert reports == [[(12, 1)], [(12, 0)]]


class TestPower:
    def test_power_off_silent_then_on_sends_full(self):
        off = _handle(ToiletState.initial(), PowerChanged(on=False))
        assert off.frames == () and off.state.powered is False
        on = _handle(off.state, PowerChanged(on=True))
        assert on.state.powered is True
        assert all(protocol.parse_frame(f).kind is protocol.FrameKind.FULL_STATUS
                   for f in on.frames)
        assert len(on.frames) == 2

    def test_repeated_power_on_is_noop(self):
        assert _handle(ToiletState.initial(), PowerChanged(on=True)).frames == ()


class TestQueries:
    def test_device_info_ack_is_31_bytes(self):
        handled = _handle(ToiletState.initial(),
                          RxFrame(protocol.build_frame(protocol.HOST_HEAD,
                                                       protocol.CMD_DEVICE_INFO, 3, b"")))
        parsed = protocol.parse_frame(handled.frames[0])
        assert parsed.kind is protocol.FrameKind.DEVICE_INFO_ACK
        assert len(parsed.data) == 31
        assert b"JJZD-SIM-0001" in parsed.data

    def test_net_status_ack(self):
        handled = _handle(ToiletState.initial(),
                          RxFrame(protocol.build_frame(protocol.HOST_HEAD,
                                                       protocol.CMD_NET_STATUS, 4, b"")))
        parsed = protocol.parse_frame(handled.frames[0])
        assert parsed.kind is protocol.FrameKind.NET_STATUS_ACK
        assert parsed.data == bytes([1, 1, 1])

    def test_host_confirmation_frames_are_ignored(self):
        ack = protocol.build_status_report_ack(1, [(12, 1)])
        assert _handle(ToiletState.initial(), RxFrame(ack)).frames == ()
        full_ack = protocol.build_full_status_ack(1)
        assert _handle(ToiletState.initial(), RxFrame(full_ack)).frames == ()


class TestEvents:
    def test_sit_down_reports_seat(self):
        handled = _handle(ToiletState.initial(), PersonSatDown())
        assert protocol.parse_frame(handled.frames[0]).points == [(13, 1)]

    def test_stood_up_reports_seat(self):
        seated = _handle(ToiletState.initial(), PersonSatDown()).state
        handled = _handle(seated, PersonStoodUp())
        assert protocol.parse_frame(handled.frames[0]).points == [(13, 0)]

    def test_subscription_is_ignored(self):
        assert _handle(ToiletState.initial(), SubscriptionStarted()).frames == ()

    def test_fault_cycles_zero_to_five(self):
        state = ToiletState.initial()
        seen = []
        for _ in range(7):
            handled = _handle(state, FaultInjected())
            seen.append(handled.state.values[16])
            state = handled.state
        assert seen == [1, 2, 3, 4, 5, 0, 1]

    def test_unknown_timer_is_noop(self):
        assert _handle(ToiletState.initial(), TimerFired("bogus")).frames == ()

    def test_unknown_event_type_is_noop(self):
        class Weird:
            pass
        assert _handle(ToiletState.initial(), Weird()).frames == ()


class TestFlushTimeline:
    def test_flush_progresses_on_timers(self):
        started = _handle(ToiletState.initial(),
                          RxFrame(protocol.build_control_frame(1, [(3, 1)])))
        assert "flush" in started.state.behaviors

        second = _handle(started.state, TimerFired("flush"))
        assert protocol.parse_frame(second.frames[0]).points == [(15, 2)]
        final = _handle(second.state, TimerFired("flush"))
        assert protocol.parse_frame(final.frames[0]).points == [(15, 0)]
        assert "flush" not in final.state.behaviors


class TestBadFrames:
    def test_bad_crc_ignored(self):
        frame = bytearray(protocol.build_control_frame(1, [(1, 1)]))
        frame[-1] ^= 0xFF
        assert _handle(ToiletState.initial(), RxFrame(bytes(frame))).frames == ()

    def test_garbage_ignored(self):
        assert _handle(ToiletState.initial(), RxFrame(b"\x00\x01\x02")).frames == ()
