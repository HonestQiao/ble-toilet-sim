"""MGMT 广告数据构造与节流单测（不发真实 HCI 命令）。"""

from __future__ import annotations

import struct

import pytest

from toilet_sim import mgmt_adv as M


@pytest.fixture(autouse=True)
def reset_state():
    M._last_ok = 0.0
    yield
    M._last_ok = 0.0


class TestAdvData:
    def test_layout_flags_uuid_name(self):
        data = M._build_adv_data("JJZD:X")
        assert data[0:3] == bytes([2, M.AD_TYPE_FLAGS, M.ADV_FLAGS_GENERAL])
        assert data[3:7] == bytes([3, M.AD_TYPE_UUID16_COMPLETE, 0xD0, 0xF1])
        assert data[7] == 1 + len("JJZD:X")
        assert data[8] == M.AD_TYPE_NAME_COMPLETE
        assert data[9:] == b"JJZD:X"

    def test_name_fits_in_adv_packet(self):
        assert len(M._build_adv_data("A" * 22)) <= 31

    def test_name_too_long_rejected(self):
        with pytest.raises(ValueError):
            M._build_adv_data("A" * 23)


class TestPackAdd:
    def test_header_layout(self):
        packed = M._pack_add("JJZD:X")
        instance, flags, duration, timeout, data_len, reserved = struct.unpack("<BIHHBB", packed[:11])
        assert instance == M.INSTANCE
        assert flags == M.MGMT_ADV_FLAG_CONNECTABLE
        assert duration == 0 and timeout == 0 and reserved == 0
        assert data_len == len(packed) - 11
        assert packed[11:] == M._build_adv_data("JJZD:X")


class TestMgmtError:
    def test_permission_message(self):
        error = M.MgmtError(0x14, M.MGMT_OP_ADD_ADVERTISING)
        assert "权限不足" in str(error)
        assert error.status == 0x14

    def test_unknown_status_falls_back(self):
        assert "状态码 0x99" in str(M.MgmtError(0x99, 1))


class TestThrottle:
    def test_force_adds_then_non_force_skips(self, monkeypatch):
        calls = []
        monkeypatch.setattr(M, "_request", lambda *args, **kwargs: calls.append(args))
        M.add_name_advertisement(0, "JJZD:X", force=True)
        M.add_name_advertisement(0, "JJZD:X")
        assert len(calls) == 1

    def test_failure_resets_throttle(self, monkeypatch):
        def boom(*args, **kwargs):
            raise M.MgmtError(0x0F, M.MGMT_OP_ADD_ADVERTISING)
        monkeypatch.setattr(M, "_request", boom)
        with pytest.raises(M.MgmtError):
            M.add_name_advertisement(0, "JJZD:X", force=True)
        assert M._last_ok == 0.0


class TestRemove:
    def test_missing_instance_is_silent(self, monkeypatch):
        def missing(*args, **kwargs):
            raise M.MgmtError(0x03, M.MGMT_OP_REMOVE_ADVERTISING)
        monkeypatch.setattr(M, "_request", missing)
        M.remove_name_advertisement(0)   # 不抛异常即通过

    def test_other_errors_propagate(self, monkeypatch):
        def failing(*args, **kwargs):
            raise M.MgmtError(0x0F, M.MGMT_OP_REMOVE_ADVERTISING)
        monkeypatch.setattr(M, "_request", failing)
        with pytest.raises(M.MgmtError):
            M.remove_name_advertisement(0)
