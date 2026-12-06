# 参与贡献

感谢你愿意改进这个项目。请先读下面几条，能让协作顺畅很多。

## 开发环境

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements-dev.txt
./.venv/bin/python -m pytest tests/ --cov=toilet_sim --cov-report=term-missing
```

要求：测试全绿，覆盖率不低于 80%（CI 会检查）。

## 代码约定

- 状态快照不可变：不要原地改 `ToiletState.values`，用 `device.replace()`。
- 业务逻辑必须是纯函数：`behaviors.py`、`device.py`、`dispatcher.py` 不碰 IO。
- 协议改动四处同步：`protocol.py`、`dispatcher.py`、`web/client.html`（JS 独立实现）、
  `docs/PROTOCOL.md` 与帧向量。
- 新增/修改互锁规则时，必须同步更新 `tests/test_interlocks.py` 的规则表。

## 提交信息

```
<type>: <简短描述>

可选的正文，说明为什么改。
```

`type` 取 `feat / fix / refactor / docs / test / chore / ci`。

## 不要提交

- `certs/`、`*.pem`（私钥）
- `logs/`
- `.venv/`
- 任何真实设备 MAC、主机名、内网地址截图
- 任何真实厂商名称、型号、协议常量

## 协议兼容性

本项目的协议是**教学用合成协议**，不与任何真实产品兼容。
请不要提交"对接某真实品牌"的代码或文档；如需接入自有设备，
请 fork 后修改 `--service-uuid` 与 `addresses.py`。
