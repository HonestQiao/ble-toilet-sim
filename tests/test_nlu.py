"""自然语言意图解析单测：封面 §3.4 句式表，逐条断言。"""

from __future__ import annotations

import pytest

from toilet_sim import nlu, protocol
from toilet_sim.addresses import (FLUSH, LADY_TEMP, LID_TOGGLE, MODE_DOG,
                                   MODE_LADY, RING_TOGGLE, WASH_MODE,
                                   WASH_TEMP)


BASE = {
    WASH_MODE: 0, WASH_TEMP: 3, LADY_TEMP: 3,
    6: 2, 7: 2, 9: 2, 10: 2, 11: 3,
}


class TestParseTable:
    @pytest.mark.parametrize("text,action,target,value,delta", [
        ("我要洗一下", "set", "wash_mode", MODE_DOG, 0),
        ("洗一下", "set", "wash_mode", MODE_DOG, 0),
        ("换成女神洗", "set", "wash_mode", MODE_LADY, 0),
        ("女神洗", "set", "wash_mode", MODE_LADY, 0),
        ("我有点冷，把水温调高一点", "adjust", "temp", 0, 1),
        ("水温调到 5 档", "set", "temp", 5, 0),
        ("水温调到 5 度", "set", "temp", 5, 0),
        ("腿有点酸，喷杆往前挪一下", "adjust", "position", 0, 1),
        ("管位往后退一格", "adjust", "position", 0, -1),
        ("强度调小一点", "adjust", "intensity", 0, -1),
        ("帮我冲一下", "trigger", "flush", 0, 0),
        ("盖子打开", "set", "lid", 1, 0),
        ("把盖子关了", "set", "lid", 0, 0),
        ("座圈打开", "set", "ring", 1, 0),
        ("关圈", "set", "ring", 0, 0),
        ("停一下", "trigger", "stop", 0, 0),
        ("先别洗了", "trigger", "stop", 0, 0),
    ])
    def test_sentence(self, text, action, target, value, delta):
        intent = nlu.parse(text)
        assert intent is not None
        assert (intent.action, intent.target, intent.value, intent.delta) == (
            action, target, value, delta)

    @pytest.mark.parametrize("text", ["", "   ", "今天天气不错", "给我讲个故事"])
    def test_unknown_returns_none(self, text):
        assert nlu.parse(text) is None


class TestResolve:
    def test_relative_adjust_uses_current_value(self):
        intent = nlu.parse("水温调高一点")
        assert nlu.resolve(intent, {**BASE, WASH_TEMP: 3}) == [(WASH_TEMP, 4)]

    def test_relative_adjust_clamps_at_max(self):
        intent = nlu.parse("水温调高一点")
        assert nlu.resolve(intent, {**BASE, WASH_TEMP: 5}) == [(WASH_TEMP, 5)]

    def test_relative_adjust_clamps_at_min(self):
        intent = nlu.parse("强度调小一点")
        assert nlu.resolve(intent, {**BASE, 6: 1}) == [(6, 1)]

    def test_lady_mode_targets_lady_addresses(self):
        intent = nlu.parse("水温调高一点")
        values = {**BASE, WASH_MODE: MODE_LADY, LADY_TEMP: 2}
        assert nlu.resolve(intent, values) == [(LADY_TEMP, 3)]

    def test_absolute_set_is_range_checked(self):
        intent = nlu.parse("水温调到 9 档")
        assert nlu.resolve(intent, BASE) == [(WASH_TEMP, 5)]

    def test_flush_and_stop_points(self):
        assert nlu.resolve(nlu.parse("冲一下"), BASE) == [(FLUSH, 1)]
        assert nlu.resolve(nlu.parse("停一下"), BASE) == [(WASH_MODE, 0)]

    def test_lid_and_ring_points(self):
        assert nlu.resolve(nlu.parse("开盖"), BASE) == [(LID_TOGGLE, 1)]
        assert nlu.resolve(nlu.parse("开圈"), BASE) == [(RING_TOGGLE, 1)]


class TestExplain:
    def test_explain_returns_points_and_frame(self):
        result = nlu.explain("我有点冷，把水温调高一点", BASE)
        assert result["ok"] is True
        assert result["points"] == [[WASH_TEMP, 4]]
        expected = protocol.hex_encode(protocol.build_control_frame(1, [(WASH_TEMP, 4)]))
        assert result["hex"] == expected
        assert result["label"] == "水温 3 → 4 档"

    def test_explain_failure(self):
        result = nlu.explain("今天天气不错", BASE)
        assert result["ok"] is False
        assert "没听懂" in result["reason"]

    def test_describe_resolution_absolute(self):
        intent = nlu.parse("水温调到 5 档")
        points = nlu.resolve(intent, BASE)
        assert nlu.describe_resolution(intent, BASE, points) == "水温 5 档"

    def test_describe_resolution_multi_point_falls_back_to_label(self):
        intent = nlu.parse("冲一下")
        assert nlu.describe_resolution(intent, BASE, [(3, 1), (4, 1)]) == "冲水"


class TestLlmFallback:
    def test_returns_none_without_config(self, monkeypatch):
        for name in ("NLU_BASE_URL", "NLU_API_KEY", "NLU_MODEL"):
            monkeypatch.delenv(name, raising=False)
        assert nlu.parse_with_llm("把水温调高", BASE) is None


class _FakeHttpResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def _llm_env(monkeypatch):
    monkeypatch.setenv("NLU_BASE_URL", "http://llm.local/v1")
    monkeypatch.setenv("NLU_API_KEY", "test-key")
    monkeypatch.setenv("NLU_MODEL", "test-model")


class TestLlmBackend:
    def test_tool_schema_lists_all_control_addresses(self):
        schema = nlu._tool_schema()
        assert len(schema) == 11
        names = {item["function"]["name"] for item in schema}
        assert "set_addr_1" in names and "set_addr_11" in names

    def test_tool_call_is_mapped_to_intent(self, monkeypatch):
        import json

        _llm_env(monkeypatch)
        body = json.dumps({"choices": [{"message": {"tool_calls": [
            {"function": {"name": "set_addr_4", "arguments": "{\"value\": 2}"}}
        ]}}]}).encode()
        monkeypatch.setattr(nlu.urllib.request,
                            "urlopen", lambda request, timeout=20: _FakeHttpResponse(body))
        intent = nlu.parse_with_llm("换成女神洗", BASE)
        assert intent is not None
        assert intent.target == "wash_mode"
        assert intent.value == 2

    def test_no_tool_call_returns_none(self, monkeypatch):
        import json

        _llm_env(monkeypatch)
        body = json.dumps({"choices": [{"message": {"content": "hello"}}]}).encode()
        monkeypatch.setattr(nlu.urllib.request,
                            "urlopen", lambda request, timeout=20: _FakeHttpResponse(body))
        assert nlu.parse_with_llm("随便说说", BASE) is None

    def test_network_error_returns_none(self, monkeypatch):
        _llm_env(monkeypatch)

        def boom(request, timeout=20):
            raise nlu.urllib.error.URLError("down")

        monkeypatch.setattr(nlu.urllib.request, "urlopen", boom)
        assert nlu.parse_with_llm("开盖", BASE) is None

    def test_unknown_tool_name_returns_none(self, monkeypatch):
        import json

        _llm_env(monkeypatch)
        body = json.dumps({"choices": [{"message": {"tool_calls": [
            {"function": {"name": "set_addr_99", "arguments": "{\"value\": 1}"}}
        ]}}]}).encode()
        monkeypatch.setattr(nlu.urllib.request,
                            "urlopen", lambda request, timeout=20: _FakeHttpResponse(body))
        assert nlu.parse_with_llm("开盖", BASE) is None
