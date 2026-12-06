"""中文语义描述单测。"""

from __future__ import annotations

from toilet_sim import describe, protocol
from toilet_sim.events import (FaultInjected, PersonSatDown, PersonStoodUp,
                                PowerChanged, SubscriptionStarted, TimerFired)


class TestDescribePoints:
    def test_enum_and_numeric(self):
        text = describe.describe_points([(4, 1), (12, 2), (5, 4)])
        assert "清洗模式=奶狗洗(4=1)" in text
        assert "盖圈状态=全开(12=2)" in text
        assert "奶狗洗水温=4(5=4)" in text

    def test_empty(self):
        assert describe.describe_points([]) == "(无)"


class TestDescribeFrame:
    def test_control(self):
        frame = protocol.build_control_frame(1, [(4, 1)])
        assert describe.describe_frame(frame).startswith("控制下发:")

    def test_control_ack(self):
        frame = protocol.build_control_ack(1, [(4, 0)])
        assert describe.describe_frame(frame).startswith("控制应答:")

    def test_status_report(self):
        frame = protocol.build_status_report(1, [(12, 1)])
        assert describe.describe_frame(frame) == "状态上报: 盖圈状态=盖开圈关(12=1)"

    def test_full_status(self):
        frame = protocol.build_full_status(1, 1, [0, 0])
        assert describe.describe_frame(frame).startswith("全量上报:")

    def test_heartbeat_and_version(self):
        assert describe.describe_frame(protocol.build_heartbeat(1)) == "心跳/版本查询"
        assert describe.describe_frame(protocol.build_version_ack(1)) == "版本应答: 1.0.0"

    def test_queries_and_acks(self):
        net = protocol.build_frame(protocol.HOST_HEAD, protocol.CMD_NET_STATUS, 1, b"")
        assert describe.describe_frame(net) == "网络状态查询"
        net_ack = protocol.build_net_status_ack(1)
        assert describe.describe_frame(net_ack).startswith("网络状态应答:")
        info = protocol.build_frame(protocol.HOST_HEAD, protocol.CMD_DEVICE_INFO, 1, b"")
        assert describe.describe_frame(info) == "设备信息查询"
        info_ack = protocol.build_device_info_ack(
            1, bytes([0] * 8) + b"JJZD-SIM-0001".ljust(23, b"\x00"))
        assert describe.describe_frame(info_ack) == "设备信息应答: JJZD-SIM-0001"
        assert describe.describe_frame(protocol.build_full_status_ack(1)) == "全量确认"

    def test_unknown(self):
        frame = bytearray(protocol.build_status_report(1, [(12, 1)]))
        frame[-1] ^= 0xFF
        assert describe.describe_frame(bytes(frame)).startswith("未识别帧")


class TestDescribeEventName:
    def test_all_events(self):
        assert describe.describe_event_name(PersonSatDown()) == "入座"
        assert describe.describe_event_name(PersonStoodUp()) == "离座"
        assert describe.describe_event_name(PowerChanged(on=True)) == "上电"
        assert describe.describe_event_name(PowerChanged(on=False)) == "断电"
        assert describe.describe_event_name(FaultInjected()) == "故障注入"
        assert describe.describe_event_name(SubscriptionStarted()) == "主机已订阅通知"
        assert describe.describe_event_name(TimerFired("flush")) == "定时器到点: flush"
