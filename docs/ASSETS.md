# 图片素材清单与来源

本仓库内所有图片的来源、许可与署名要求。文章、README 与社交平台转发时必须遵守下表的署名要求。

---

## 一、仓库内图片

| 文件 | 内容 | 来源 | 许可 / 署名要求 |
|---|---|---|---|
| `clawbox-real.jpg` | ED-CLAWBOX 实拍（玫瑰金外壳、WiFi 天线、USB-C 供电） | **项目作者本人实拍**，由作者提供 | 自有素材，无需署名 |
| `clawbox-official.jpg` | ED-CLAWBOX 官方产品图 | EDATEC 官方站点：<https://edatec.cn/docs/assets/cm5media-BbTjYsOb.png> | 版权归 EDATEC 所有，仅作产品介绍引用 |
| `clawbox-spec.png` | ED-CLAWBOX 官方规格说明页 | EDATEC 官方文档：<https://edatec.cn/docs/zh/clawbox/ds/> | 同上 |
| `smart-toilet-real.jpg` | 智能马桶整机实拍（一体式，真实卫浴场景） | Flickr / PickComfort：<https://www.flickr.com/photos/161816492@N07/33490188928> | **CC BY 2.0** — 见下方署名要求 |
| `ui-*.png` | 圆屏语音设备界面 ×5 | 本项目用 Pillow 合成，`tools/render_ui.py` 可复现 | 本项目自有，MIT |
| `size-compare.png` | 智能马桶 vs ED-CLAWBOX 体积/重量对比 | 本项目用 Pillow 合成 | 本项目自有，MIT |
| `web-panel.png` | Web 调试面板实拍（Chrome，显示局域网私有地址） | 本项目运行截图 | 本项目自有，MIT |
| `h5-desktop.png` | H5 调试台 PC 视图（已连接：控制按钮、状态镜像、帧日志） | 本项目运行截图 | 本项目自有，MIT |
| `h5-mobile.png` | H5 调试台手机窄屏视图（已连接） | 本项目运行截图（Chrome 窄视口） | 本项目自有，MIT |
| `architecture.png` | 总体架构图（按模块分层：接入层 / 事件层 / 决策层 / 状态层 / 行为层 / 协议与描述） | Graphviz，源码 `tools/diagrams/architecture.dot` | 本项目自有，MIT |
| `flow.png` | 控制下发顺序与冲水时间线 | Graphviz，源码 `tools/diagrams/flow.dot` | 本项目自有，MIT |

---

## 二、署名要求（CC BY 2.0 强制）

`smart-toilet-real.jpg` 依据 **CC BY 2.0** 使用，引用时必须同时满足：

1. 注明作者：**PickComfort**
2. 注明许可：**CC BY 2.0**
3. 给出原始链接：<https://www.flickr.com/photos/161816492@N07/33490188928>
4. 注明已做修改（本项目做过裁剪与压缩）

**统一图注文案**（文章 / README / 社交平台均用这一句）：

> 图：智能马桶实拍 by [PickComfort](https://www.flickr.com/photos/161816492@N07/33490188928)（[CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)），经裁剪压缩

---

## 三、合成图说明（无需署名）

`tools/render_ui.py` 产出的圆屏界面是**虚构界面**，不代表任何真实产品：

- 品牌为化名「**净界之巅**」
- 文案为设备端的示意句（如"我有点冷，把水温调高一点"），不代表模拟器具备语音或语义解析能力。
- **不使用任何真机 UI 截图**，避免泄露他人界面设计
- 画面尺寸 466×466，与常见圆屏设备一致

`size-compare.png` 为示意图，用来说明"实物马桶 vs 巴掌大开发板"的量级差异，数字取自产品规格与常见智能马桶整机重量区间。

---

## 四、外部链接（仅引用，不下载进仓库）

| 用途 | 链接 |
|---|---|
| ED-CLAWBOX 规格页（正文引用参数） | <https://edatec.cn/docs/zh/clawbox/ds/#规格参数> |
| ED-CLAWBOX 产品介绍 | <https://edatec.cn/docs/zh/clawbox/> |

---

## 五、新增素材的规矩

往仓库加任何图片前，先在本文件登记：**内容 / 来源 / 许可 / 署名要求**。来源不明的图片一律不入库。
