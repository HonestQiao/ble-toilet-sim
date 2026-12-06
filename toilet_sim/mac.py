"""蓝牙适配器 MAC 读取：多平台、多来源兜底。

Linux 6.12 起 /sys/class/bluetooth/hciN/address 属性消失，且 hciconfig 的
枚举顺序不保证 hci0 在前（USB 蓝牙狗可能先列出）→ 主用 BlueZ D-Bus，
按对象路径排序取第一个匹配的非全零地址，保证结果确定。
"""

from __future__ import annotations

import logging
import os
import platform
import re
import subprocess

LOGGER = logging.getLogger(__name__)

_MAC_PATTERN = r"[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}"


def adapter_hint() -> str:
    """TOILET_SIM_ADAPTER 环境变量；缺省 "hci0"。

    多适配器机器必须显式指定：bless 的 "hci" 子串匹配会随 BlueZ D-Bus
    枚举顺序绑到 USB 蓝牙狗上，导致「狗在播内置适配器的名」。
    """
    return os.environ.get("TOILET_SIM_ADAPTER", "hci0")


def _clean(address: str | None) -> str | None:
    if not address:
        return None
    value = address.strip().lower()
    if not re.fullmatch(_MAC_PATTERN, value) or value == "00:00:00:00:00:00":
        return None
    return value


def _mac_from_sysfs(hint: str, base: str = "/sys/class/bluetooth") -> str | None:
    """Linux：遍历 /sys/class/bluetooth/hciN/address（6.12 起该属性已消失）。"""
    from pathlib import Path

    root = Path(base)
    if not root.is_dir():
        return None
    for dev in sorted(root.iterdir()):
        if hint.lower() not in dev.name.lower():
            continue
        try:
            return _clean((dev / "address").read_text(encoding="ascii"))
        except OSError:
            continue
    return None


def _mac_from_bluez(hint: str) -> str | None:
    """Linux：经 D-Bus 读 org.bluez.Adapter1.Address。

    路径形如 /org/bluez/hci0 —— hint 匹配用路径而非 Name（Name 是广播友好名，
    会被本模拟器改写）。
    """
    try:
        import dbus

        bus = dbus.SystemBus()
        obj = bus.get_object("org.bluez", "/")
        manager = dbus.Interface(obj, "org.freedesktop.DBus.ObjectManager")
        for path, ifaces in sorted(manager.GetManagedObjects().items()):
            adapter = ifaces.get("org.bluez.Adapter1")
            if not adapter or hint.lower() not in path.lower():
                continue
            return _clean(str(adapter.get("Address", "")))
    except Exception:
        return None
    return None


def _mac_from_bluetoothctl(hint: str) -> str | None:
    """Linux：bluetoothctl show（走 D-Bus，免 python-dbus 依赖）。"""
    try:
        out = subprocess.run(
            ["bluetoothctl", "show"], capture_output=True, text=True, errors="replace", timeout=5
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"Controller\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})", out)
    return _clean(match.group(1)) if match else None


def _mac_from_hciconfig(hint: str) -> str | None:
    """Linux 兜底：hciconfig -a 解析 BD Address，按适配器名排序取首个。"""
    try:
        out = subprocess.run(
            ["hciconfig", "-a"], capture_output=True, text=True, errors="replace", timeout=5
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    blocks = [b for b in re.split(r"\n\s*\n", out.strip())
              if b.lower().startswith(hint.lower())]
    blocks.sort(key=lambda b: b.split(":", 1)[0])
    for block in blocks:
        match = re.search(r"BD Address:\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})", block)
        if match:
            return _clean(match.group(1))
    return None


def _mac_from_system_profiler() -> str | None:
    """macOS：system_profiler 读蓝牙控制器地址。"""
    try:
        out = subprocess.run(
            ["system_profiler", "SPBluetoothDataType", "-detailLevel", "mini"],
            capture_output=True, text=True, errors="replace", timeout=15,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"Address:\s+([0-9A-Fa-f-]{17})", out)
    return _clean(match.group(1).replace("-", ":")) if match else None


def _mac_from_ioreg() -> str | None:
    """macOS 兜底：ioreg 的 IOBluetooth 属性里 "BD_ADDR" = <6c96cfda67cc>。"""
    try:
        out = subprocess.run(
            ["ioreg", "-l", "-w0"],
            capture_output=True, text=True, errors="replace", timeout=15,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r'"BD_ADDR"\s*=\s*<([0-9a-fA-F]{12})>', out)
    if not match:
        return None
    raw = match.group(1).upper()
    return _clean(":".join(raw[i:i + 2] for i in range(0, 12, 2)))


def adapter_mac(hint: str | None = None) -> str | None:
    """按平台取蓝牙适配器 MAC（小写冒号格式）；取不到返回 None。"""
    hint = hint if hint is not None else adapter_hint()
    if platform.system() == "Linux":
        return (_mac_from_sysfs(hint)
                or _mac_from_bluez(hint)
                or _mac_from_bluetoothctl(hint)
                or _mac_from_hciconfig(hint))
    if platform.system() == "Darwin":
        return _mac_from_system_profiler() or _mac_from_ioreg()
    return None
