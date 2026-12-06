"""自然语言 → 意图 → 协议控制点。

AI 语音设备不是按固定命令词工作的，用户说的是「我有点冷，把水温调高一点」。
这一层负责把自然语言翻译成协议里的「地址 + 值」，也就是 LLM 在真实设备里
承担的那部分工作。

两种后端：
- **规则解析器**（默认）：关键词 + 正则，零依赖、离线可跑，覆盖常见说法
- **LLM 后端**（可选）：把地址表当 tool schema 交给 OpenAI 兼容接口

解析分两步，因为「调高一点」是**相对调整**：必须先读当前状态才能算出目标值。
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Mapping

from . import protocol
from .addresses import (FLUSH, LADY_INTENSITY, LADY_POSITION, LADY_TEMP,
                         LID_TOGGLE, MODE_DOG, MODE_LADY, RING_TOGGLE,
                         WASH_DURATION, WASH_INTENSITY, WASH_MODE,
                         WASH_POSITION, WASH_TEMP, name_of)

LOGGER = logging.getLogger(__name__)

# 目标 → (奶狗洗地址, 女神洗地址, 最小值, 最大值)
TARGETS: dict[str, tuple[int, int, int, int]] = {
    "temp": (WASH_TEMP, LADY_TEMP, 1, 5),
    "intensity": (WASH_INTENSITY, LADY_INTENSITY, 1, 3),
    "position": (WASH_POSITION, LADY_POSITION, 1, 3),
}

# 目标 → (识别该目标的关键词, 中文标签)
TARGET_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("temp", r"水温|温度|凉|热|冷|暖", "水温"),
    ("intensity", r"强度|力度|轻柔|强力|按摩", "强度"),
    ("position", r"管位|喷杆|位置|往前|往后|前移|后移", "管位"),
)

# 目标 → 通用中文标签（相对调整时的播报用语，不分奶狗洗/女神洗）
TARGET_LABELS: dict[str, str] = {
    target: label for target, _, label in TARGET_PATTERNS
}

_UP_PATTERN = r"调高|调大|加大|升高|高一点|高一些|再高|往前|前移|前面|上移"
_DOWN_PATTERN = r"调低|调小|减小|降低|低一点|低一些|再低|往后|后移|后面|下移"
_ABS_PATTERN = r"(\d+)\s*档|(?:调到|设为|设置为|调整到|变成)\s*(\d+)"


@dataclass(frozen=True)
class Intent:
    """一句自然语言背后的结构化意图。"""

    action: str          # set | adjust | trigger
    target: str          # wash_mode | temp | intensity | position | lid | ring | flush | stop
    value: int = 0       # 绝对目标值（action=set）
    delta: int = 0       # 相对增量（action=adjust）
    label: str = ""      # 人类可读的动作名
    confidence: float = 1.0


def parse(text: str) -> Intent | None:
    """自然语言 → 意图。认不出来返回 None。"""
    t = text.strip()
    if not t:
        return None

    if re.search(r"停|别洗|先别|取消|不要洗", t):
        return Intent("trigger", "stop", label="停止清洗")
    if re.search(r"冲一下|冲水|冲一冲|冲个水|放水|冲一下水", t):
        return Intent("trigger", "flush", label="冲水")
    if re.search(r"女神洗|妇洗|女洗", t):
        return Intent("set", "wash_mode", value=MODE_LADY, label="女神洗")
    if re.search(r"奶狗洗|臀洗|狗洗", t):
        return Intent("set", "wash_mode", value=MODE_DOG, label="奶狗洗")
    if re.search(r"洗(一?下|一?次|一?个)?", t):
        return Intent("set", "wash_mode", value=MODE_DOG, label="奶狗洗")
    if re.search(r"盖", t):
        if re.search(r"开|起", t):
            return Intent("set", "lid", value=1, label="开盖")
        if re.search(r"关|合|落", t):
            return Intent("set", "lid", value=0, label="关盖")
    if re.search(r"圈", t):
        if re.search(r"开|起", t):
            return Intent("set", "ring", value=1, label="开圈")
        if re.search(r"关|合|落", t):
            return Intent("set", "ring", value=0, label="关圈")

    for target, pattern, label in TARGET_PATTERNS:
        if not re.search(pattern, t):
            continue
        absolute = re.search(_ABS_PATTERN, t)
        if absolute:
            value = int(absolute.group(1) or absolute.group(2))
            return Intent("set", target, value=value, label=f"{label} {value} 档")
        if re.search(_UP_PATTERN, t):
            return Intent("adjust", target, delta=1, label=f"{label} +1 档")
        if re.search(_DOWN_PATTERN, t):
            return Intent("adjust", target, delta=-1, label=f"{label} -1 档")
    return None


def resolve(intent: Intent, values: Mapping[int, int]) -> list[tuple[int, int]]:
    """意图 + 当前状态 → 具体控制点 [(地址, 值)]。

    相对调整必须在这里才能算出目标值；水温/强度/管位按当前清洗模式选地址。
    """
    if intent.target == "wash_mode":
        return [(WASH_MODE, intent.value)]
    if intent.target == "lid":
        return [(LID_TOGGLE, intent.value)]
    if intent.target == "ring":
        return [(RING_TOGGLE, intent.value)]
    if intent.target == "flush":
        return [(FLUSH, 1)]
    if intent.target == "stop":
        return [(WASH_MODE, 0)]

    dog_addr, lady_addr, low, high = TARGETS[intent.target]
    mode = values.get(WASH_MODE, 0)
    address = lady_addr if mode == MODE_LADY else dog_addr
    current = values.get(address, low)
    target = intent.value if intent.action == "set" else current + intent.delta
    return [(address, max(low, min(high, target)))]


def describe_resolution(intent: Intent, values: Mapping[int, int],
                        points: list[tuple[int, int]]) -> str:
    """把解析结果说成人话：水温 3 → 4 档。"""
    if len(points) != 1:
        return intent.label or "执行"
    address, target = points[0]
    if intent.action != "adjust":
        return intent.label or f"{name_of(address)}={target}"
    current = values.get(address, 0)
    label = TARGET_LABELS.get(intent.target, name_of(address))
    return f"{label} {current} → {target} 档"


def explain(text: str, values: Mapping[int, int], sn: int = 1) -> dict:
    """给 Web 面板用的完整解析结果（含将要下发的帧）。"""
    intent = parse(text)
    if intent is None:
        return {
            "ok": False,
            "reason": "没听懂。可以试试「洗一下」「水温调到5档」「冲一下」「把水温调高一点」",
        }
    points = resolve(intent, values)
    frame = protocol.build_control_frame(sn, points)
    return {
        "ok": True,
        "intent": {
            "action": intent.action,
            "target": intent.target,
            "value": intent.value,
            "delta": intent.delta,
            "label": intent.label,
            "confidence": intent.confidence,
        },
        "label": describe_resolution(intent, values, points),
        "points": [[address, value] for address, value in points],
        "hex": protocol.hex_encode(frame),
        "reason": f"命中规则：{intent.label}",
    }


# ── 可选的 LLM 后端 ───────────────────────────────────────────
# 把 16 个地址表当 tool schema 喂给模型，让模型直接产出「地址 + 值」。
# 环境变量：NLU_BASE_URL / NLU_API_KEY / NLU_MODEL

def _tool_schema() -> list[dict]:
    schema: list[dict] = []
    for address, name in _ADDRESS_NAMES.items():
        schema.append({
            "type": "function",
            "function": {
                "name": f"set_addr_{address}",
                "description": f"设置「{name}」",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "value": {"type": "integer",
                                  "description": f"{name}的目标值"},
                    },
                    "required": ["value"],
                },
            },
        })
    return schema


_ADDRESS_NAMES: dict[int, str] = {
    LID_TOGGLE: "座盖开关(0关/1开)", RING_TOGGLE: "座圈开关(0关/1开)",
    FLUSH: "冲水(写1触发)", WASH_MODE: "清洗模式(0停止/1奶狗洗/2女神洗)",
    WASH_TEMP: "奶狗洗水温(1-5)", WASH_INTENSITY: "奶狗洗强度(1-3)",
    WASH_POSITION: "奶狗洗管位(1-3)", LADY_TEMP: "女神洗水温(1-5)",
    LADY_INTENSITY: "女神洗强度(1-3)", LADY_POSITION: "女神洗管位(1-3)",
    WASH_DURATION: "清洗时长档位(1-5)",
}


def parse_with_llm(text: str, values: Mapping[int, int],
                   timeout: float = 20.0) -> Intent | None:
    """用 OpenAI 兼容接口解析（可选路径）。未配置或调用失败返回 None。"""
    base_url = os.environ.get("NLU_BASE_URL")
    api_key = os.environ.get("NLU_API_KEY")
    model = os.environ.get("NLU_MODEL")
    if not (base_url and api_key and model):
        return None

    state = " ".join(f"{name_of(a)}={v}" for a, v in sorted(values.items()))
    payload = {
        "model": model,
        "messages": [
            {"role": "system",
             "content": "你是智能马桶的语音指令解析器。根据当前状态与可用动作，"
                        "调用最合适的工具函数。只输出工具调用，不要解释。"},
            {"role": "user", "content": f"当前状态：{state}\n用户说：{text}"},
        ],
        "tools": _tool_schema(),
        "tool_choice": "auto",
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError):
        LOGGER.exception("LLM 解析失败，回退到规则解析器")
        return None

    choices = body.get("choices") or []
    if not choices:
        return None
    calls = choices[0].get("message", {}).get("tool_calls") or []
    if not calls:
        return None
    arguments = json.loads(calls[0].get("function", {}).get("arguments", "{}"))
    value = int(arguments.get("value", 0))
    name = calls[0].get("function", {}).get("name", "")
    address = int(name.rsplit("_", 1)[-1]) if "_" in name else 0
    target = {WASH_TEMP: "temp", LADY_TEMP: "temp",
              WASH_INTENSITY: "intensity", LADY_INTENSITY: "intensity",
              WASH_POSITION: "position", LADY_POSITION: "position",
              WASH_MODE: "wash_mode", LID_TOGGLE: "lid",
              RING_TOGGLE: "ring", FLUSH: "flush"}.get(address, "")
    if not target:
        return None
    return Intent("set", target, value=value, label=f"{name_of(address)}={value}")
