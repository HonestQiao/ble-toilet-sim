# 净界之巅 · BLE 智能马桶模拟器

![tests](https://github.com/HonestQiao/ble-toilet-sim/actions/workflows/ci.yml/badge.svg)
![MIT](https://img.shields.io/badge/license-MIT-blue.svg)

![圆屏语音设备待机界面](docs/images/ui-idle.png)

> 用一块巴掌大的 Linux 板子模拟智能马桶的 BLE 外设，
> 给语音设备的蓝牙联调提供一个**随叫随到、可以装进口袋**的替身。

朋友要把家里那台**一百来斤**（≈50kg）的智能马桶寄给我调蓝牙协议。
我先看了协议文档，判断与其折腾实物——快递磕碰、接水接电、还占半个客厅——
不如做一个 BLE 外设模拟器：插上电就能连，讲的时候直接带去现场。

演示主线大致是下面这样。**语音识别与意图理解都在设备端完成，不在本项目范围内**；本项目只负责最后那段 BLE 外设与协议联调：

```
🎤 自然语言 → ASR → LLM 解析意图 → 结构化动作(地址+值)     ← 设备端
                                    ↓
             BLE 控制帧 → 智能马桶 → 状态回报 → UI / 语音播报   ← 本项目替掉"马桶"
```

链路里最难搞的一环就是马桶本身（重、不能拆、发货慢），所以把它换成了模拟器。

---

## ⚠️ 两个必须读的声明

1. **「净界之巅」是虚构品牌名。**
   本文与仓库里的品牌、型号、广播名前缀（`JJZD:`）都是化名。
   协议是**为教学与联调精简、脱敏并重新合成**的版本，
   地址编号、命令字、帧常量均为本项目自定，**与任何真实厂商的产品或协议无关**。
   「奶狗洗 / 女神洗」也只是趣味化命名，不代表任何真实功能名。

2. **本项目由作者与 AI 协作完成。**
   协议设计、代码实现、测试、文档与排错过程中均有 AI 参与。
   所有关键结论都在真实设备 / 真实浏览器上验证过，但这不改变"人机协作"这一事实。

---

## 目录

- [5 分钟跑起来](#5-分钟跑起来)
- [它长什么样](#它长什么样)
- [硬件](#硬件)
- [Web 调试面板](#web-调试面板)
- [H5 调试台](#h5-调试台)
- [电脑端验证](#电脑端验证)
- [协议速查](#协议速查)
- [代码结构](#代码结构)
- [踩过的坑](#踩过的坑)
- [二次开发](#二次开发)
- [License](#license)

---

## 5 分钟跑起来

前提：Linux（树莓派 / ED-CLAWBOX / Ubuntu），蓝牙可用。

```bash
sudo apt update && sudo apt install -y python3-venv bluez rfkill
sudo systemctl enable --now bluetooth
bluetoothctl power on

git clone https://github.com/HonestQiao/ble-toilet-sim.git
cd ble-toilet-sim
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt

# 启动（默认广播名 JJZD:<适配器MAC>，Web 面板 :8080）
./.venv/bin/python -m toilet_sim
```

打开 `http://<设备IP>:8080/` 看调试面板，`http://<设备IP>:8080/client` 看 H5 调试台。

只跑 Web、不碰蓝牙（排障用）：

```bash
./.venv/bin/python -m toilet_sim --no-ble
```

> **本项目只提供命令行启动，不做 systemd 服务、不做开机自启。**

---

## 它长什么样

| 待机 | 正在聆听 |
|---|---|
| ![](docs/images/ui-idle.png) | ![](docs/images/ui-listening.png) |

| 设备端识别到一句话（示意） | 执行中 |
|---|---|
| ![](docs/images/ui-recognized.png) | ![](docs/images/ui-washing.png) |

| 互锁拒绝（最能体现模拟器价值） | 体积对比 |
|---|---|
| ![](docs/images/ui-blocked.png) | ![](docs/images/size-compare.png) |

圆屏界面图由 `tools/render_ui.py` 用 Pillow 合成，命令行可复现：

```bash
./.venv/bin/python tools/render_ui.py
```

---

## 硬件

![ED-CLAWBOX 实物](docs/images/clawbox-real.jpg)

本项目主要在 **ED-CLAWBOX**（基于 Raspberry Pi CM5 的迷你主机）上运行：
4×Cortex-A76 2.4GHz + 4GB、板载蓝牙 5.0、100×100×19mm / 247g、
USB-C 5V/12W 供电、双 USB3.0 + USB2.0 + 千兆网口 + 双 HDMI。

选择它的理由很朴素：**能跑 Linux、能当 BLE 外设、还能装进口袋**。
相对一百来斤的马桶，它几乎是零负担。

同样适用于 Raspberry Pi 4 / 5、常见 Ubuntu 机器。部署与排障详见
[docs/HARDWARE.md](docs/HARDWARE.md)。

本项目使用的 ED-CLAWBOX 由上海晶珩（EDATEC）赞助提供。规格与图片来自厂商公开资料。

---

## Web 调试面板

打开 `http://<设备IP>:8080/`：

- 顶栏：广播名 / 服务 UUID / 适配器 / 主机 IP / BLE 连接状态
- 马桶状态示意图 + 上报地址表（12~16）
- 控制按钮：开盖 / 关盖 / 开圈 / 关圈 / 冲水 / 奶狗洗 / 女神洗 / 停洗
- 物理事件注入：入座 / 离座 / 上电 / 断电 / 故障注入
- 实时日志流（每帧十六进制 + 中文语义）
- 右上角「H5 调试台 →」

![Web 调试面板实拍](docs/images/web-panel.png)

---

## H5 调试台

`/client` 是浏览器里的 BLE 调试台，不依赖手机 App：

1. 点「扫描并连接」，选择广播名为 `JJZD:` 的模拟器（Web Bluetooth）
2. 点控制按钮：开盖 / 关盖 / 开圈 / 关圈 / 冲水 / 奶狗洗 / 女神洗 / 停洗
3. 页面上直接显示将要发送的十六进制帧
4. 实时查看 ACK、状态上报和帧日志

> 入座 / 离座 / 上电 / 断电 / 故障这类物理事件，在同一实例的 Web 面板 `/` 里注入。
> 面板与 H5 必须由**同一个实例**提供，否则是两个互不同步的模拟器。

![H5 调试台（PC）](docs/images/h5-desktop.png)

| 手机窄屏视图 |
|---|
| ![](docs/images/h5-mobile.png) |

### 两条访问路径

| 路径 | 证书 | 适用 |
|---|---|---|
| **A. SSH 隧道 + localhost** | **免证书** | PC 演示首选 |
| **B. HTTPS（自签证书）** | 需要 | 局域网手机 / 另一台电脑 |

**路径 A**

```bash
# 在 PC 上
ssh -L 8080:localhost:8080 <用户名>@<设备IP>
# 浏览器打开
http://localhost:8080/client
```

Web Bluetooth 只要求页面是 secure context；`http://localhost` 满足条件，
所以端口转发后**不需要证书，也没有"不安全"警告**。

**路径 B**

```bash
./.venv/bin/python tools/make_cert.py   # 生成 certs/cert.pem + key.pem
./.venv/bin/python -m toilet_sim         # 检测到证书即自动启用 HTTPS
# 浏览器打开 https://<设备IP>:8080/client，信任自签证书
```

`certs/` 与 `*.pem` 已在 `.gitignore`，私钥绝不入库。

### 浏览器支持

| 浏览器 | 支持 |
|---|---|
| Chrome / Edge（Windows / macOS / Linux） | ✅ |
| Safari（macOS / iOS） | ❌ 不支持 Web Bluetooth |
| Firefox 桌面版 | ❌ 不支持（Firefox Android 支持） |

不依赖浏览器的退路：命令行自检脚本 `tools/test_client.py`（见下节）。

---

## 电脑端验证

```bash
pip install bleak

# 完整自检：9 项端到端断言
python tools/test_client.py

# 自动触发入座（需要能访问模拟器的 Web 面板）
python tools/test_client.py --api http://<设备IP>:8080

# 50 行最小示例：扫描 → 连接 → 心跳 → 全量 → 开盖
python examples/host_demo.py
```

`test_client.py` 的验收项：

- 心跳 5 字节 → 版本应答
- 全量查询 → 两帧（11 + 5）
- 开盖 → ACK 1 + `12=1`
- 开圈 → `12=2`
- 关盖（圈开）→ `12=1` 再 `12=0` 两段
- 直写上报类地址 → ACK 0
- 未着座奶狗洗 → ACK 0，但 `4=1` 仍上报，`14` 不变
- 冲水 → ACK 1 + `15=1`
- 着座后奶狗洗 → ACK 1 + `14=1`

---

## 协议速查

完整规范与逐字节帧向量见 **[docs/PROTOCOL.md](docs/PROTOCOL.md)**。

普通帧 `head cmd sn len data crc16(2)`，心跳 5 字节无 `len`，全量帧无 `len`：

```
心跳:      A5 06 sn crc16(2)                         # 5 字节
全量查询:  A5 03 sn 00 crc16(2)
全量上报:  5A 03 sn start(2) count(2) data[count] crc16(2)
控制:      A5 01 sn len (addrLo addrHi value)* crc16(2)
```

- 帧头：主机 `0xA5` / 设备 `0x5A`
- CRC16-MODBUS（poly `0xA001`，init `0xFFFF`，反射，低字节在前）
- 应答号 = 请求号 | `0x10`
- 地址 1~11 可写；12~16 只读，直写返回 ACK 0
- 不协商 MTU，单包 ≤ 20 字节 → 全量 11+5 两帧、上报每帧 ≤ 4 点

---

## 代码结构

```
ble-toilet-sim/
├── toilet_sim/
│   ├── protocol.py       帧编解码 + CRC
│   ├── addresses.py      16 地址表与取值约束
│   ├── behaviors.py      冲水 / 清洗时间线、盖圈组合
│   ├── device.py         不可变快照 + 控制点落库
│   ├── dispatcher.py     事件 → 新快照 + 待发帧
│   ├── simulator.py      单写者 actor（事件队列）
│   ├── gatt_server.py    bless BLE 外设壳
│   ├── mgmt_adv.py       Linux MGMT：名字进 ADV 包本体
│   ├── describe.py       中文语义（日志 / 面板）
│   └── web.py            aiohttp 面板 + H5 后端 + WebSocket
├── web/index.html        调试面板
├── web/client.html       H5 调试台（Web Bluetooth）
├── tools/                自检脚本 / 证书 / 界面图合成
├── examples/host_demo.py 最小主机端
├── tests/                测试，覆盖率 ~93%
└── docs/                 协议、硬件、素材、图片
```

核心运行模型：**BLE / Web / 定时器事件同权进入队列 → 单写者串行处理 →
纯函数 reducer 产出新快照 → 统一发帧**。状态快照不可变，读侧无锁。

![总体架构：模块分层与进程边界](docs/images/architecture.png)

---

## 踩过的坑

1. **bless 必须注册 `write_request_func`**，否则收到写请求直接崩溃。
2. **BlueZ 在中心断开后会静默释放广播实例**，bless 不会自动恢复 →
   模拟器每秒轮询 `bluetoothctl devices Connected`，检测到掉线后补挂广告。
3. **设备名默认在 scan response 里**，只做被动扫描的简易扫描器看不到 →
   Linux 下可选 `--mgmt-adv`：先停 BlueZ 广播，再由 MGMT 实例把名字塞进
   ADV 包本体。主动扫描（macOS / 手机 / Chrome）不需要它。
4. **`btmgmt advertising on` 会留下残留状态**：之后 BlueZ 注册广告时只下发
   参数与数据、**跳过 Enable**，设备静默不广播 →
   `sudo systemctl restart bluetooth` 后重启模拟器即可恢复。
5. **Linux 6.12 删除了 `/sys/class/bluetooth/hciN/address`** →
   MAC 读取改为 sysfs → BlueZ D-Bus → `bluetoothctl show` → `hciconfig` 多级兜底。
6. **多适配器机器上 bless 的 `"hci"` 子串匹配会绑错适配器** →
   必须显式 `--adapter`。
7. **macOS 从 ssh 启动拿不到蓝牙权限**（TCC）→ 必须本地终端启动。
8. **Web Bluetooth 只认 secure context**（`https://` 或 `localhost`）→
   PC 演示用 SSH 隧道，避免证书；手机访问再走自签 HTTPS。
9. **全量帧没有长度字节**，很多解析器习惯性地按 `len` 读，会整体错位 →
   方向 + `start/count` 才是唯一依据。
10. **macOS 的扫描结果里 `device.name` 可能是系统缓存名**，真实广播名在
    `adv.local_name` → 扫描匹配要两者都看，或直接匹配服务 UUID。

---

## 可选：临时常驻

本项目不提供系统服务。如果你只是想让它在演示期间常驻：

```bash
# 方式一：tmux
tmux new -s toilet './.venv/bin/python -m toilet_sim'
# Ctrl-b d 脱离；tmux attach -t toilet 回来

# 方式二：crontab @reboot（简单粗暴）
@reboot cd /home/pi/ble-toilet-sim && ./.venv/bin/python -m toilet_sim >> logs/boot.log 2>&1
```

systemd 片段（自行取舍）：

```ini
[Unit]
Description=BLE toilet simulator (manual)
After=bluetooth.target

[Service]
WorkingDirectory=/home/pi/ble-toilet-sim
ExecStart=/home/pi/ble-toilet-sim/.venv/bin/python -m toilet_sim
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

---

## 二次开发

- 换广播名 / UUID：`--name`、`--service-uuid`
- 换地址表：`toilet_sim/addresses.py`
- 换业务规则：`toilet_sim/behaviors.py`
- 换帧格式：`toilet_sim/protocol.py` + `dispatcher.py` + `web/client.html`
- 跑测试：

```bash
./.venv/bin/pip install -r requirements-dev.txt
./.venv/bin/python -m pytest tests/ --cov=toilet_sim --cov-report=term-missing
```

---

## 素材与许可

- 智能马桶实拍：**CC BY 2.0**，作者 PickComfort（Flickr），经裁剪压缩。
  来源与署名要求见 [docs/ASSETS.md](docs/ASSETS.md)。
- ED-CLAWBOX 实物照：作者本人拍摄；官方产品图与规格页来自厂商公开文档。
- 圆屏界面图与体积对比图：`tools/render_ui.py` 生成，可复现。

代码以 **MIT** 许可发布，见 [LICENSE](LICENSE)。

---

## License

MIT © 2026 HonestQiao
