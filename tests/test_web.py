"""Web 面板与 H5 后端单测：路由、API、WebSocket 推送。"""

from __future__ import annotations

import asyncio
import pathlib
import unittest

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from toilet_sim import nlu, web
from toilet_sim.simulator import Simulator


class WebTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sim = Simulator()
        self.panel = web.WebPanel(self.sim)
        self.app = web._build_app(self.panel)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()


class TestPages(WebTestCase):
    async def test_index_served(self):
        response = await self.client.get("/")
        assert response.status == 200
        text = await response.text()
        assert "净界之巅" in text and "H5" in text

    async def test_client_served(self):
        response = await self.client.get("/client")
        assert response.status == 200
        text = await response.text()
        assert "Web Bluetooth" in text


class TestStatePayload(WebTestCase):
    def test_payload_shape(self):
        payload = self.panel._state_payload()
        assert payload["type"] == "state"
        assert set(payload["values"]) == {str(a) for a in range(1, 17)}
        assert payload["seated"] is False
        assert payload["lid_open"] is False


class TestNluApi(WebTestCase):
    async def test_known_sentence(self):
        response = await self.client.post("/api/nlu", json={"text": "水温调到 5 档"})
        assert response.status == 200
        body = await response.json()
        assert body["ok"] is True
        assert body["points"] == [[5, 5]]
        assert body["hex"].startswith("A5 01")

    async def test_relative_sentence(self):
        response = await self.client.post("/api/nlu", json={"text": "把水温调高一点"})
        body = await response.json()
        assert body["points"] == [[5, 4]]

    async def test_unknown_sentence(self):
        response = await self.client.post("/api/nlu", json={"text": "今天天气不错"})
        body = await response.json()
        assert body["ok"] is False


class TestControlApi(WebTestCase):
    async def test_control_returns_frame(self):
        response = await self.client.post("/api/control", json={"points": [[1, 1]]})
        assert response.status == 200
        body = await response.json()
        assert body["ok"] is True
        assert body["hex"] == "A5 01 01 03 01 00 01 42 5F"

    async def test_control_enqueues_frame(self):
        await self.client.post("/api/control", json={"points": [[4, 1]]})
        event = self.sim.queue.get_nowait()
        assert event.frame[:4] == bytes([0xA5, 0x01, 0x01, 3])

    async def test_control_rejects_bad_points(self):
        response = await self.client.post("/api/control", json={"points": "oops"})
        assert response.status == 400

    async def test_control_rejects_non_numeric(self):
        response = await self.client.post("/api/control", json={"points": [["a", "b"]]})
        assert response.status == 400


class TestEventApi(WebTestCase):
    async def test_known_event_enqueued(self):
        response = await self.client.post("/api/event", json={"event": "sit_down"})
        assert response.status == 200
        assert (await response.json())["ok"] is True
        assert self.sim.queue.qsize() == 1

    async def test_unknown_event_rejected(self):
        response = await self.client.post("/api/event", json={"event": "explode"})
        assert response.status == 400
        assert self.sim.queue.empty()


class TestClearLogs(WebTestCase):
    async def test_clear_logs_broadcast(self):
        response = await self.client.post("/api/clearlogs", json={})
        assert response.status == 200
        assert (await response.json())["ok"] is True


class TestWebSocket(WebTestCase):
    async def test_meta_then_state(self):
        async with self.client.ws_connect("/ws") as ws:
            meta = await ws.receive_json()
            state = await ws.receive_json()
        assert meta["type"] == "meta"
        assert set(meta["names"]) == {str(a) for a in range(1, 17)}
        assert meta["device"]["model"] == "JJZD-SIM-0001"
        assert meta["device"]["name"] == "JJZD:SIM-01"
        assert state["type"] == "state"

    async def test_state_listener_broadcasts(self):
        async with self.client.ws_connect("/ws") as ws:
            await ws.receive_json()   # meta
            await ws.receive_json()   # 初始 state
            await self.panel._on_state(self.sim.state)
            pushed = await ws.receive_json()
        assert pushed["type"] == "state"
        assert pushed["revision"] == self.sim.state.revision


class TestHostInfo(unittest.TestCase):
    def test_host_info_has_keys(self):
        info = web._host_info()
        assert "hostname" in info and "ip" in info


class TestNluLlmFallback(WebTestCase):
    async def test_llm_result_is_returned_when_rules_miss(self):
        intent = nlu.Intent("set", "wash_mode", value=1, label="奶狗洗")
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(web.nlu, "parse_with_llm", lambda text, values: intent)
            response = await self.client.post("/api/nlu", json={"text": "来个那个"})
            body = await response.json()
        assert body["ok"] is True
        assert body["points"] == [[4, 1]]
        assert "LLM" in body["reason"]


class TestServe(unittest.IsolatedAsyncioTestCase):
    async def test_serve_http_branch_and_cleanup(self):
        original_cert_dir = web.CERT_DIR
        web.CERT_DIR = pathlib.Path("/definitely-not-a-real-cert-dir")
        try:
            await web.serve(Simulator(), port=0, host="127.0.0.1")
            runner, site = web._RUNNERS[-1]
            port = site._server.sockets[0].getsockname()[1]
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{port}/client") as response:
                    assert response.status == 200
                    assert "Web Bluetooth" in await response.text()
        finally:
            web.CERT_DIR = original_cert_dir
            while web._RUNNERS:
                runner, _ = web._RUNNERS.pop()
                await runner.cleanup()
            for task in asyncio.all_tasks():
                if task is not asyncio.current_task():
                    task.cancel()

    async def test_enqueue_log_builds_payload(self):
        import logging

        panel = web.WebPanel(Simulator())
        panel._loop = asyncio.get_running_loop()
        panel._log_queue = asyncio.Queue()
        record = logging.LogRecord("web-test", logging.INFO, __file__, 1,
                                   "hello %s", ("world",), None)
        panel.enqueue_log(record)
        await asyncio.sleep(0)   # 让 call_soon_threadsafe 的回调执行
        payload = panel._log_queue.get_nowait()
        assert payload["message"] == "hello world"
        assert payload["level"] == "INFO"
        assert payload["type"] == "log"

    async def test_attach_logging_replaces_previous_handler(self):
        import logging

        first = web.WebPanel(Simulator())
        first.attach_logging()
        second = web.WebPanel(Simulator())
        second.attach_logging()
        handlers = [h for h in logging.getLogger().handlers
                    if isinstance(h, web._WebLogHandler)]
        assert len(handlers) == 1
        assert handlers[0].panel is second
        await asyncio.sleep(0)
