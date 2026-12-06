"""为 Web Bluetooth 演示页生成自签证书。

Web Bluetooth 只在 secure context 下可用：https:// 或 http://localhost。

用法：
    python3 tools/make_cert.py
    python3 tools/make_cert.py --force
    python3 tools/make_cert.py --host mydev.local
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Iterable, Sequence

COMMON_NAME = "ble-toilet-sim"
VALID_DAYS = 3650
IPV4_PATTERN = r"\d{1,3}(?:\.\d{1,3}){3}"


def _run(cmd: list[str]) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _extract(text: str, pattern: str) -> list[str]:
    found: list[str] = []
    for match in re.findall(pattern, text):
        try:
            address = str(ipaddress.IPv4Address(match))
        except ValueError:
            continue
        if address not in found:
            found.append(address)
    return found


def _local_ipv4s() -> list[str]:
    system = platform.system()
    if system == "Darwin":
        output = _run(["ifconfig"]) or ""
        return _extract(output, r"\binet\s+(" + IPV4_PATTERN + r")")
    if system == "Linux":
        output = _run(["ip", "-4", "addr", "show"]) or ""
        if not output:
            output = _run(["ifconfig", "-a"]) or ""
        return _extract(output, r"\binet\s+(" + IPV4_PATTERN + r")")
    if system == "Windows":
        output = _run(["ipconfig"]) or ""
        return _extract(output, r"IPv4[^\r\n]*?:\s*(" + IPV4_PATTERN + r")")
    return []


def _hostname_ipv4s() -> list[str]:
    candidates: list[str] = []
    try:
        _, _, extras = socket.gethostbyname_ex(socket.gethostname())
        candidates.extend(extras)
    except OSError:
        pass
    try:
        candidates.append(socket.gethostbyname(socket.gethostname()))
    except OSError:
        pass
    return _extract(" ".join(candidates), IPV4_PATTERN)


def collect_hosts(extra: Iterable[str]) -> list[str]:
    hosts: list[str] = []
    for host in ["localhost", "127.0.0.1", *_local_ipv4s(), *_hostname_ipv4s(), *extra]:
        value = host.strip()
        if value and value not in hosts:
            hosts.append(value)
    return hosts


def build_san(hosts: Iterable[str]) -> list[str]:
    entries: list[str] = []
    for host in hosts:
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            entries.append(f"DNS:{host}")
        else:
            entries.append(f"IP:{host}")
    return entries


def openssl_config(san_value: str) -> str:
    return (
        "[req]\n"
        "distinguished_name = dn\n"
        "x509_extensions = v3_req\n"
        "prompt = no\n"
        "\n"
        "[dn]\n"
        f"CN = {COMMON_NAME}\n"
        "\n"
        "[v3_req]\n"
        "basicConstraints = critical,CA:FALSE\n"
        "keyUsage = critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage = serverAuth\n"
        f"subjectAltName = {san_value}\n"
    )


def default_cert_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "certs"


def _display_path(path: Path) -> Path:
    try:
        return path.relative_to(Path.cwd())
    except ValueError:
        return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成用于 Web Bluetooth 演示页的自签证书")
    parser.add_argument("--out-dir", type=Path, default=None, help="输出目录（默认 <仓库>/certs）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的证书")
    parser.add_argument("--host", action="append", default=[], help="额外加入 SAN 的主机名或 IP（可重复）")
    args = parser.parse_args(argv)

    if shutil.which("openssl") is None:
        print("错误：找不到 openssl 命令，无法签发证书。", file=sys.stderr)
        print("  macOS:        brew install openssl", file=sys.stderr)
        print("  Debian/Ubuntu: sudo apt install openssl", file=sys.stderr)
        return 1

    out_dir = args.out_dir or default_cert_dir()
    cert_path = out_dir / "cert.pem"
    key_path = out_dir / "key.pem"

    if not args.force and (cert_path.exists() or key_path.exists()):
        print(f"证书已存在：{cert_path}")
        print("如需重新签发，请加 --force 覆盖")
        return 0

    san_entries = build_san(collect_hosts(args.host))
    san_value = ",".join(san_entries)

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".cnf", delete=False, encoding="utf-8") as handle:
        handle.write(openssl_config(san_value))
        config_path = handle.name

    cmd = [
        "openssl", "req", "-x509",
        "-newkey", "rsa:2048",
        "-sha256",
        "-days", str(VALID_DAYS),
        "-nodes",
        "-keyout", str(key_path),
        "-out", str(cert_path),
        "-subj", f"/CN={COMMON_NAME}",
        "-config", config_path,
        "-extensions", "v3_req",
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(exc.stderr or "")
        print("openssl 签发失败，详见上方 stderr 输出", file=sys.stderr)
        return 1
    finally:
        try:
            os.unlink(config_path)
        except OSError:
            pass

    os.chmod(key_path, 0o600)

    cert_display = _display_path(cert_path)
    key_display = _display_path(key_path)

    print(f"证书：{cert_path}")
    print(f"私钥：{key_path}")
    print(f"CN：{COMMON_NAME}    有效期：{VALID_DAYS} 天")
    print("SAN：")
    for entry in san_entries:
        print(f"  - {entry}")

    detail = _run(["openssl", "x509", "-in", str(cert_path), "-noout", "-subject", "-enddate"])
    if detail:
        for line in detail.strip().splitlines():
            print(line.strip())

    print("下一步：")
    print(f"  1. python3 -m http.server --tls-cert {cert_display} --tls-key {key_display} 8000")
    print("     （Python 3.12 及更早请把 --tls-cert/--tls-key 换成 --cert/--key）")
    print("  2. 浏览器打开 https://localhost:8000")
    print("  3. 首次访问会提示「不安全」→ 点「高级」→「继续前往」")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
