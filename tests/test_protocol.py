"""协议编解码单测：帧结构、CRC、三类布局、负例。"""

from __future__ import annotations

import pytest

from toilet_sim import protocol


class TestCrc:
    def test_standard_vector(self):
        assert protocol.crc16_modbus(b"123456789") == 0x4B37

    def test_empty_input_is_init_value(self):
        assert protocol.crc16_modbus(b"") == 0xFFFF


class TestFrameBuild:
    def test_build_frame_layout(self):
        frame = protocol.build_frame(protocol.HOST_HEAD, 0x01, 0x07, b"\x04\x00\x01")
        assert frame[0] == 0xA5
        assert frame[1] == 0x01
        assert frame[2] == 0x07
        assert frame[3] == 3
        assert frame[4:7] == b"\x04\x00\x01"
        assert len(frame) == 9
        assert frame[-2] | (frame[-1] << 8) == protocol.crc16_modbus(frame[:-2])

    def test_build_frame_rejects_oversized_payload(self):
        with pytest.raises(ValueError):
            protocol.build_frame(protocol.HOST_HEAD, 0x01, 1, b"\x00" * 256)

    def test_heartbeat_is_five_bytes_without_length(self):
        frame = protocol.build_heartbeat(2)
        assert len(frame) == 5
        assert frame[:3] == bytes([0xA5, 0x06, 0x02])
        assert protocol.crc16_modbus(frame[:3]) == frame[3] | (frame[4] << 8)

    def test_control_frame_encodes_points(self):
        frame = protocol.build_control_frame(1, [(4, 1), (12, 2)])
        assert frame[:4] == bytes([0xA5, 0x01, 0x01, 6])
        assert frame[4:10] == bytes([4, 0, 1, 12, 0, 2])

    def test_full_status_has_no_length_byte(self):
        frame = protocol.build_full_status(3, 12, [1, 0, 1, 0, 0])
        assert frame[:3] == bytes([0x5A, 0x03, 0x03])
        assert frame[3] | (frame[4] << 8) == 12   # start
        assert frame[5] | (frame[6] << 8) == 5    # count == 数据字节数
        assert len(frame) == 7 + 5 + 2

    def test_device_info_requires_31_bytes(self):
        with pytest.raises(ValueError):
            protocol.build_device_info_ack(1, b"\x00" * 30)


class TestValidate:
    def test_valid_normal_frame(self):
        assert protocol.validate_frame(protocol.build_status_report(4, [(12, 2)]))

    def test_valid_heartbeat(self):
        assert protocol.validate_frame(protocol.build_heartbeat(1))

    def test_valid_full_status(self):
        assert protocol.validate_frame(protocol.build_full_status(1, 1, list(range(11))))

    def test_bad_crc_rejected(self):
        frame = bytearray(protocol.build_status_report(1, [(12, 1)]))
        frame[-1] ^= 0xFF
        assert not protocol.validate_frame(bytes(frame))

    def test_wrong_length_rejected(self):
        frame = bytearray(protocol.build_status_report(1, [(12, 1)]))
        frame[3] += 1
        assert not protocol.validate_frame(bytes(frame))

    def test_too_short_rejected(self):
        assert not protocol.validate_frame(b"\xA5\x06\x01")
        assert not protocol.validate_frame(b"")

    def test_full_status_count_mismatch_rejected(self):
        frame = bytearray(protocol.build_full_status(1, 1, [0, 0]))
        frame[5] = 5  # count 改大但数据没跟上
        assert not protocol.validate_frame(bytes(frame))


class TestParse:
    def test_parse_control_points(self):
        frame = protocol.build_control_frame(9, [(5, 4), (13, 1)])
        parsed = protocol.parse_frame(frame)
        assert parsed.kind is protocol.FrameKind.CONTROL
        assert parsed.sn == 9
        assert parsed.points == [(5, 4), (13, 1)]

    def test_parse_heartbeat(self):
        parsed = protocol.parse_frame(protocol.build_heartbeat(7))
        assert parsed.kind is protocol.FrameKind.HEARTBEAT
        assert parsed.sn == 7
        assert parsed.points == []

    def test_parse_full_status_points(self):
        parsed = protocol.parse_frame(protocol.build_full_status(2, 12, [1, 0, 1, 0, 0]))
        assert parsed.kind is protocol.FrameKind.FULL_STATUS
        assert parsed.points == [(12, 1), (13, 0), (14, 1), (15, 0), (16, 0)]

    def test_parse_host_full_status_query_has_no_points(self):
        frame = protocol.build_frame(protocol.HOST_HEAD, protocol.CMD_FULL_STATUS, 1, b"")
        parsed = protocol.parse_frame(frame)
        assert parsed.kind is protocol.FrameKind.FULL_STATUS
        assert parsed.points == []

    def test_parse_version_ack(self):
        parsed = protocol.parse_frame(protocol.build_version_ack(3))
        assert parsed.kind is protocol.FrameKind.VERSION_ACK
        assert parsed.data == bytes([1, 0, 0])

    def test_parse_unknown_on_bad_crc(self):
        frame = bytearray(protocol.build_status_report(1, [(12, 1)]))
        frame[-1] ^= 0xFF
        assert protocol.parse_frame(bytes(frame)).kind is protocol.FrameKind.UNKNOWN

    def test_parse_unknown_cmd(self):
        frame = protocol.build_frame(protocol.HOST_HEAD, 0x7F, 1, b"")
        assert protocol.parse_frame(frame).kind is protocol.FrameKind.UNKNOWN

    def test_parse_rejects_bad_head(self):
        frame = bytearray(protocol.build_status_report(1, [(12, 1)]))
        frame[0] = 0x00
        assert protocol.parse_frame(bytes(frame)).kind is protocol.FrameKind.UNKNOWN


class TestReplyNumbering:
    @pytest.mark.parametrize("request_cmd,reply_cmd", [
        (protocol.CMD_CONTROL, protocol.CMD_CONTROL_ACK),
        (protocol.CMD_FULL_STATUS, protocol.CMD_FULL_STATUS_ACK),
        (protocol.CMD_NET_STATUS, protocol.CMD_NET_STATUS_ACK),
        (protocol.CMD_DEVICE_INFO, protocol.CMD_DEVICE_INFO_ACK),
        (protocol.CMD_HEARTBEAT, protocol.CMD_VERSION_ACK),
    ])
    def test_reply_is_request_or_0x10(self, request_cmd, reply_cmd):
        assert request_cmd | 0x10 == reply_cmd


def test_hex_encode():
    assert protocol.hex_encode(bytes([0xA5, 0x01, 0x00])) == "A5 01 00"
