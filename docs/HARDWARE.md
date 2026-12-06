# 硬件与部署

本项目的主要运行环境是 **ED-CLAWBOX**（基于 Raspberry Pi CM5 的迷你主机），
同样适用于 Raspberry Pi 4 / 5 与常见 Ubuntu 机器。

> ED-CLAWBOX 的完整规格见厂商文档：<https://edatec.cn/docs/zh/clawbox/ds/>
> 本文只讲与本项目相关的部分。

---

## 1. 为什么选它

做这个模拟器需要的机器其实只有三个硬条件：

| 需求 | ED-CLAWBOX 的表现 |
|---|---|
| 能跑 Linux + Python 3 | CM5 平台，4×Cortex-A76 2.4GHz + 4GB，跑 BlueZ 与 Python 很轻松 |
| 自带蓝牙，能当 BLE 外设 | 板载蓝牙 5.0，不用再插 USB 蓝牙狗，省一个口也少一个驱动坑 |
| 能带走 | 100×100×19mm、247g，塞进包里就能去现场演示 |

它还有双 USB3.0 + USB2.0 + 千兆网口 + 双 HDMI，USB-C 5V/12W 供电——
接个充电宝就能开演示，不挑插座。预装 JishuShell，按需一键部署本地 AI 服务。

一句话：**"一台能跑 Linux、能发 BLE、还能装进口袋的机器"，它刚好全满足。**

> 本文不暗示任何厂商合作或背书；ED-CLAWBOX 只是作者手头正在用的设备。

---

## 2. 系统依赖

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip bluez rfkill

# 确保蓝牙服务在跑
sudo systemctl enable --now bluetooth
bluetoothctl power on
rfkill unblock bluetooth
```

Python 依赖（建议虚拟环境）：

```bash
cd ble-toilet-sim
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

运行期只依赖 `bless`（BLE 外设）与 `aiohttp`（Web 面板）。
`bleak`、`pytest`、`pillow` 在 `requirements-dev.txt`，只有开发和自检才需要。

---

## 3. 启动

```bash
# 最简：默认广播名 JJZD:<适配器MAC>，Web 面板 0.0.0.0:8080
./.venv/bin/python -m toilet_sim

# 常用：显式指定适配器与端口
./.venv/bin/python -m toilet_sim --adapter hci0 --web-port 8080 --verbose
```

**本项目只提供命令行启动，不做 systemd 服务 / 开机自启。**

如果你确实想让它常驻，README 的「可选：临时常驻」一节给了 `tmux` / `crontab @reboot`
两种轻量做法，并附一段 systemd unit 片段——自行取舍。

---

## 4. 蓝牙适配器

- 默认使用 `hci0`
- 多适配器机器（例如板载蓝牙 + USB 蓝牙狗）**必须显式指定**：
  `--adapter hci1` 或环境变量 `TOILET_SIM_ADAPTER=hci1`
- 原因：bless 在 Linux 上通过 `"hci"` 子串匹配适配器，枚举顺序不保证 `hci0` 在前，
  可能把广播挂到 USB 狗上，表现为"狗在播内置适配器的名字"

查看当前适配器：

```bash
bluetoothctl show
hciconfig -a
```

---

## 5. 设备名进广播包本体（可选）

BlueZ / bless 默认把 `Complete Local Name` 放在 **scan response** 里。
只做广播扫描、不发起 scan request 的简易扫描器会**看不到名字**。

本项目保留了一条 Linux 专属路径：先停用 bless/BlueZ 广播，再经内核 MGMT 接口
注册一个"名字直接内嵌 ADV 包本体"的广告实例，由它单独承载广播
（两套广播并存时，BlueZ 已设置的 ADV 数据可能覆盖 MGMT 实例的数据）。

```bash
# 需要 root 或 CAP_NET_ADMIN
sudo ./.venv/bin/python -m toilet_sim --mgmt-adv

# 或者给解释器加能力（更细粒度）
sudo setcap cap_net_admin+ep ./.venv/bin/python
./.venv/bin/python -m toilet_sim --mgmt-adv
```

⚠️ **大多数场景不需要这个参数**：macOS / 手机 / Chrome 都做主动扫描，名字在
scan response 里也能读到。只有在"只被动扫描、从不发 scan request"的简易扫描器上
才值得开启。开启后如果 MGMT 注册失败，BlueZ 广播已经被停掉，**设备会完全不广播**——
日志会记录原因，去掉 `--mgmt-adv` 即可恢复。ED-CLAWBOX 上实测默认广播即可。
macOS 的 CoreBluetooth 没有这个能力，名字固定走 scan response。

---

## 6. 访问 Web 面板与 H5 调试台

### 6.1 同一局域网

浏览器打开 `http://<设备IP>:8080/`（调试面板）与 `http://<设备IP>:8080/client`（H5）。

> ⚠️ 面板（`/`）与 H5（`/client`）必须由**同一个实例**提供：两者共享同一个模拟器、
> 同一套 BLE 广播和日志，面板点“入座”H5 立刻能收到上报，H5 下发的控制也会出现在面板日志里。
> `--no-ble` 只适合单独调 Web 界面，它运行的是另一个模拟器，**不会与 BLE 实例同步**。

### 6.2 H5 需要 secure context

Web Bluetooth 只允许 `https://` 或 `http://localhost` 的页面调用。两条路：

**路径 A（PC 首选，免证书）**：在 PC 上做 SSH 端口转发

```bash
ssh -L 8080:localhost:8080 <用户名>@<设备IP>
```

然后在 PC 浏览器打开 `http://localhost:8080/client`。origin 是 `localhost`，
属于 secure context，**不需要 HTTPS**。

**路径 B（局域网手机/另一台电脑）**：自签证书

```bash
./.venv/bin/python tools/make_cert.py
# 生成 certs/cert.pem + certs/key.pem（已在 .gitignore）
# 重启模拟器，检测到证书即自动启用 HTTPS
./.venv/bin/python -m toilet_sim --web-port 8080
```

浏览器打开 `https://<设备IP>:8080/client`，首次会报"不安全"，点
「高级 → 继续前往」信任即可。

> 证书私钥 `certs/key.pem` **绝不入库**；换机器请重新生成。

---

## 7. 排障

| 现象 | 排查 |
|---|---|
| `No adapter` 反复重试 | `rfkill list` 看是否被屏蔽；`bluetoothctl power on`；确认适配器名 |
| `Address already in use` | 上一次进程没退干净：`pkill -f toilet_sim` |
| 扫描器看不到设备名 | 先用主动扫描（macOS / 手机 / Chrome 都支持）；仍不行再考虑 `--mgmt-adv`（Linux） |
| 设备完全不广播，但 `btmgmt info` 显示 `advertising` | 曾执行过 `btmgmt advertising on`，留下 MGMT 残留状态，BlueZ 注册广告时会跳过 Enable：`sudo systemctl restart bluetooth` 后重启模拟器 |
| 加了 `--mgmt-adv` 后完全不广播 | BlueZ 广播已停但 MGMT 注册失败；看日志，去掉该参数即恢复默认广播 |
| 手机/PC 连不上 | 距离、2.4G 干扰、适配器被其他进程占用（`bluetoothctl` 交互是否还连着） |
| 中心断开后设备消失 | BlueZ 连接后可能释放广播实例；模拟器已内置轮询补挂，日志会打印"广播丢失，重新注册" |
| `--mgmt-adv` 报权限不足 | 用 `sudo` 或 `setcap cap_net_admin+ep` |
| macOS 上从 ssh 启动拿不到蓝牙 | CoreBluetooth 需要 GUI 会话权限（TCC）；请在本地终端启动 |
| H5 页面提示不是 secure context | 用 `localhost` 转发或启用 HTTPS，见 §6 |
| H5 扫描不到设备 | 确认广播名以 `JJZD:` 开头，或直接用服务 UUID 过滤；macOS 的系统缓存名可能与广播名不同 |

---

## 8. 其他平台

| 平台 | 支持 | 说明 |
|---|---|---|
| ED-CLAWBOX / Raspberry Pi OS | ✅ | 首选 |
| Ubuntu / Debian | ✅ | 同上，需 bluez |
| macOS | ⚠️ | bless 走 CoreBluetooth，可当外设；必须本地终端启动；无 MGMT 广告 |
| Windows / WSL | ❌ | bless 不支持作为 BLE 外设；可用 `python -m toilet_sim --no-ble` 只跑 Web 面板 |
