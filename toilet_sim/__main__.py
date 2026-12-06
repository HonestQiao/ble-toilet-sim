"""CLI 入口：python3 -m toilet_sim [--name JJZD:XXXX] [--no-ble] [--verbose]"""

from __future__ import annotations

import argparse
import asyncio

from .gatt_server import DEFAULT_NAME_PREFIX, DEFAULT_SERVICE_UUID, default_advertise_name
from .log_conf import setup_logging
from .simulator import Simulator


def main() -> int:
    parser = argparse.ArgumentParser(
        description="「净界之巅」智能马桶 BLE 模拟器（教学用合成协议）")
    parser.add_argument("--name", default=None,
                        help=f"BLE 广播名（默认 {DEFAULT_NAME_PREFIX}<适配器MAC大写无冒号>）")
    parser.add_argument("--service-uuid", default=DEFAULT_SERVICE_UUID,
                        help="GATT 服务 UUID（默认本项目自用别名 0000f1d0-...）")
    parser.add_argument("--adapter", default=None,
                        help="蓝牙适配器 hint（默认 hci0；多适配器机器必须指定）")
    parser.add_argument("--web-port", type=int, default=8080,
                        help="Web 面板端口（0 关闭）")
    parser.add_argument("--web-host", default="0.0.0.0", help="Web 面板绑定地址")
    parser.add_argument("--mgmt-adv", action="store_true",
                        help="额外注册「设备名进 ADV 包本体」广告实例（Linux，需 root/CAP_NET_ADMIN）")
    parser.add_argument("--no-ble", action="store_true", help="不启动 BLE（仅 Web 调试）")
    parser.add_argument("--no-log-file", action="store_true", help="不写 logs/toilet-sim.log")
    parser.add_argument("--verbose", action="store_true", help="DEBUG 日志")
    args = parser.parse_args()

    if args.adapter:
        import os
        os.environ["TOILET_SIM_ADAPTER"] = args.adapter

    setup_logging(verbose=args.verbose, to_file=not args.no_log_file)

    sim = Simulator(advertise_name=args.name or default_advertise_name())
    sim.use_mgmt_adv = args.mgmt_adv

    async def runner() -> None:
        tasks = [asyncio.create_task(sim.run(with_ble=not args.no_ble))]
        if args.web_port:
            from .web import serve
            tasks.append(asyncio.create_task(
                serve(sim, args.web_port, args.web_host, args.service_uuid)))
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
