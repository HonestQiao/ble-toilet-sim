"""Web 调试面板 + H5 演示端：aiohttp 服务与 WebSocket 广播。

- GET  /              调试面板（web/index.html）
- GET  /client        H5 演示端（web/client.html，Web Bluetooth 直连模拟器）
- GET  /ws            WebSocket：meta / state / log / clear_logs
- POST /api/event     物理事件（入座/离座/上电/断电/故障）
- POST /api/control   直接下发控制点 [[addr, value], ...]
- POST /api/clearlogs 清空日志
- POST /api/nlu       自然语言 → 意图 → 协议帧
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from . import nlu
from .addresses import NAMES
from .events import event_from_button
from .gatt_server import DEFAULT_SERVICE_UUID
from .mac import adapter_hint
from .simulator import Simulator

LOGGER = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
CERT_DIR = Path("certs")

DEVICE_INFO = {
    "model": "JJZD-SIM-0001",
    "brand": "净界之巅",
    "protocol": "净界之巅 精简脱敏协议 v1.0",
}

# 日志转发队列上限：浏览器慢或断开时丢弃最旧的，绝不阻塞事件循环
LOG_QUEUE_MAX = 2000


class _WebLogHandler(logging.Handler):
    """把 logging 记录转发进 WebSocket 日志流（面板「实时日志」数据源）。"""

    def __init__(self, panel: "WebPanel") -> None:
        super().__init__(logging.INFO)
        self.panel = panel

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.panel.enqueue_log(record)
        except Exception:
            self.handleError(record)


def _host_info() -> dict:
    """主机名与首个非回环 IPv4（面板顶栏展示）。"""
    hostname = socket.gethostname()
    address = ""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("192.0.2.1", 1))
        address = probe.getsockname()[0]
        probe.close()
    except OSError:
        pass
    return {"hostname": hostname, "ip": address}


class WebPanel:
    """Web 面板服务：把 simulator 状态与日志实时推给浏览器。"""

    def __init__(self, simulator: Simulator, service_uuid: str = DEFAULT_SERVICE_UUID) -> None:
        self.sim = simulator
        self.service_uuid = service_uuid
        self.clients: set[web.WebSocketResponse] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._log_queue: asyncio.Queue[dict] | None = None
        simulator.add_state_listener(self._on_state)

    # ── 日志桥接 ────────────────────────────────────────────────
    def attach_logging(self) -> None:
        """把根 logger 接入 WebSocket 日志流（INFO 起）。"""
        self._loop = asyncio.get_running_loop()
        self._log_queue = asyncio.Queue(maxsize=LOG_QUEUE_MAX)
        root = logging.getLogger()
        # 同一进程内重复 serve 时，由最新面板接管日志流
        for handler in list(root.handlers):
            if isinstance(handler, _WebLogHandler):
                root.removeHandler(handler)
        root.addHandler(_WebLogHandler(self))
        asyncio.ensure_future(self._drain_logs())

    def enqueue_log(self, record: logging.LogRecord) -> None:
        loop, queue = self._loop, self._log_queue
        if loop is None or queue is None or loop.is_closed():
            return
        payload = {
            "type": "log",
            "time": time.strftime("%H:%M:%S", time.localtime(record.created)),
            "level": record.levelname,
            "message": record.getMessage(),
        }

        def _put() -> None:
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                # 队列满说明浏览器跟不上：丢最旧的一条，保证最新日志能进
                try:
                    queue.get_nowait()
                    queue.put_nowait(payload)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass

        # emit 可能发生在 bless 的后台线程，必须回事件循环
        loop.call_soon_threadsafe(_put)

    async def _drain_logs(self) -> None:
        assert self._log_queue is not None
        while True:
            payload = await self._log_queue.get()
            if self.clients:
                await self._broadcast(payload)

    # ── 推送 ────────────────────────────────────────────────────
    def _state_payload(self) -> dict:
        state = self.sim.state
        return {
            "type": "state",
            "revision": state.revision,
            "powered": state.powered,
            "lid_open": state.lid_open,
            "ring_open": state.ring_open,
            "seated": state.values.get(13, 0) == 1,
            "values": {str(address): value for address, value in sorted(state.values.items())},
        }

    async def _broadcast(self, payload: dict) -> None:
        for client in list(self.clients):
            try:
                await client.send_json(payload)
            except Exception:
                self.clients.discard(client)

    async def _on_state(self, state) -> None:
        await self._broadcast(self._state_payload())

    # ── 路由 ────────────────────────────────────────────────────
    async def _index(self, request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "index.html")

    async def _client(self, request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "client.html")

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        socket_response = web.WebSocketResponse()
        await socket_response.prepare(request)
        self.clients.add(socket_response)
        try:
            await socket_response.send_json({
                "type": "meta",
                "names": {str(address): name for address, name in NAMES.items()},
                "device": {**DEVICE_INFO, "name": self.sim.advertise_name},
                "service": self.service_uuid,
                "adapter": adapter_hint(),
                "host": _host_info(),
            })
            await socket_response.send_json(self._state_payload())
            async for message in socket_response:
                if message.type == WSMsgType.ERROR:
                    break
        finally:
            self.clients.discard(socket_response)
        return socket_response

    async def _clear_logs(self, request: web.Request) -> web.Response:
        await self._broadcast({"type": "clear_logs"})
        return web.json_response({"ok": True})

    async def _trigger(self, request: web.Request) -> web.Response:
        body = await request.json()
        name = body.get("event", "")
        try:
            event = event_from_button(name)
        except ValueError as error:
            return web.json_response({"ok": False, "error": str(error)}, status=400)
        self.sim.post(event)
        return web.json_response({"ok": True})

    async def _control(self, request: web.Request) -> web.Response:
        body = await request.json()
        raw_points = body.get("points", [])
        try:
            points = [(int(address), int(value)) for address, value in raw_points]
        except (TypeError, ValueError) as error:
            return web.json_response({"ok": False, "error": str(error)}, status=400)
        from . import protocol
        from .events import RxFrame
        frame = protocol.build_control_frame(1, points)
        self.sim.post(RxFrame(frame))
        return web.json_response({"ok": True, "hex": protocol.hex_encode(frame)})

    async def _nlu(self, request: web.Request) -> web.Response:
        body = await request.json()
        text = str(body.get("text", ""))
        result = nlu.explain(text, self.sim.state.values)
        if not result.get("ok"):
            llm = nlu.parse_with_llm(text, self.sim.state.values)
            if llm is not None:
                points = nlu.resolve(llm, self.sim.state.values)
                from . import protocol
                frame = protocol.build_control_frame(1, points)
                result = {
                    "ok": True,
                    "intent": {"action": llm.action, "target": llm.target,
                               "value": llm.value, "delta": llm.delta,
                               "label": llm.label, "confidence": llm.confidence},
                    "label": nlu.describe_resolution(llm, self.sim.state.values, points),
                    "points": [[a, v] for a, v in points],
                    "hex": protocol.hex_encode(frame),
                    "reason": "命中规则：LLM 解析",
                }
        return web.json_response(result)


def _build_app(panel: WebPanel) -> web.Application:
    app = web.Application()
    app.router.add_get("/", panel._index)
    app.router.add_get("/client", panel._client)
    app.router.add_get("/ws", panel._websocket)
    app.router.add_post("/api/event", panel._trigger)
    app.router.add_post("/api/control", panel._control)
    app.router.add_post("/api/clearlogs", panel._clear_logs)
    app.router.add_post("/api/nlu", panel._nlu)
    return app


# 运行期保活：AppRunner/TCPSite 一旦失去引用可能被回收，导致监听套接字被关
_RUNNERS: list[tuple[web.AppRunner, web.TCPSite]] = []


async def serve(simulator: Simulator, port: int = 8080, host: str = "0.0.0.0",
                service_uuid: str = DEFAULT_SERVICE_UUID) -> None:
    """启动 Web 服务；certs/ 存在时自动启用 HTTPS（Web Bluetooth 需要安全上下文）。"""
    panel = WebPanel(simulator, service_uuid=service_uuid)
    panel.attach_logging()
    app = _build_app(panel)

    cert = CERT_DIR / "cert.pem"
    key = CERT_DIR / "key.pem"
    scheme = "http"
    ssl_context = None
    if cert.is_file() and key.is_file():
        import ssl
        ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_context.load_cert_chain(cert, key)
        scheme = "https"

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port, ssl_context=ssl_context)
    await site.start()
    _RUNNERS.append((runner, site))

    LOGGER.info("Web 面板已启动: %s://%s:%d/（H5 演示端: %s://%s:%d/client）",
                scheme, host, port, scheme, host, port)
