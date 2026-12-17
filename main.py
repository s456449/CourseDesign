#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""智能家居系统主程序入口。

用法：
  python3 main.py --sim          # 本地模拟器 + Web，无需实验箱
  python3 main.py                # 连接本机 127.0.0.1:8899 的 iot 服务
  python3 main.py --sim --sim-port 18899 --port 8080
"""

import argparse
import logging
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config import load_config
from app.core.controller import AppController
from app.core.db import Database
from app.web.server import create_server


def build_parser():
    parser = argparse.ArgumentParser(description="智能家居课程设计主程序")
    parser.add_argument("--sim", action="store_true", help="启动本地 8899 模拟器（无需实验箱）")
    parser.add_argument("--sim-port", type=int, default=8899, help="模拟器端口，默认 8899")
    parser.add_argument("--sim-control", type=int, default=8898,
                        help="模拟器 HTTP 控制口（仅本机），默认 8898；0 表示关闭")
    parser.add_argument("--host", default=None, help="Web 监听地址，默认取 settings.json")
    parser.add_argument("--port", type=int, default=None, help="Web 端口，默认 8080")
    parser.add_argument("--https-port", type=int, default=None,
                        help="HTTPS 端口，默认取 settings.json 的 8443；0 表示关闭")
    parser.add_argument("--ssl-cert", default=None, help="HTTPS 证书路径")
    parser.add_argument("--ssl-key", default=None, help="HTTPS 私钥路径")
    parser.add_argument("--no-https", action="store_true", help="只启动 HTTP")
    parser.add_argument("--db", default=None, help="SQLite 路径，默认 data/smart_home.db")
    parser.add_argument("--verbose", action="store_true", help="打印 HTTP 访问日志")
    return parser


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s")


def start_sampler(controller, db, settings, stop_event):
    interval = float(settings.get("runtime", {}).get("sample_interval_seconds", 2.0))
    stale = float(settings.get("runtime", {}).get("stale_seconds", 30))

    def loop():
        while not stop_event.is_set():
            try:
                now = time.time()
                snap = controller.state.sensor_snapshot(now=now, stale_seconds=stale)
                rows = []
                for role, item in snap.items():
                    if not item.get("stale") and item.get("data"):
                        rows.append((now, role, item["data"]))
                if rows:
                    db.add_samples(rows)
            except Exception:
                logging.exception("采样写入失败")
            stop_event.wait(max(0.5, interval))

    thread = threading.Thread(target=loop, name="sampler")
    thread.daemon = True
    thread.start()
    return thread


def main(argv=None):
    args = build_parser().parse_args(argv)
    setup_logging()
    config = load_config(ROOT)
    settings = config["settings"]
    devices = config["devices"]
    base_dir = config["base_dir"]

    sim = None
    if args.sim:
        from sim.simulator import Simulator
        sim = Simulator(host="127.0.0.1", port=args.sim_port,
                        sample_interval=settings.get("runtime", {}).get(
                            "sample_interval_seconds", 2.0),
                        control_port=args.sim_control or None)
        sim.start()
        settings.setdefault("iot", {})["host"] = "127.0.0.1"
        settings["iot"]["port"] = sim.port
        logging.info("本机模拟器已启动 127.0.0.1:%s", sim.port)
        if sim.control_port:
            logging.info("模拟条件控制口: http://127.0.0.1:%s/state",
                         sim.control_port)

    db_path = args.db or os.path.join(base_dir, "data", "smart_home.db")
    db = Database(db_path,
                  retention_days=settings.get("runtime", {}).get("retention_days", 30),
                  max_samples=settings.get("runtime", {}).get("max_samples", 200000))
    controller = AppController(settings, devices)

    def event_sink(kind, event):
        # 高频遥测/确认帧不入事件表，避免卡 SQLite；重要事件保留
        if kind in ("sensor", "actuator", "ack", "frame"):
            return
        db.add_event(kind, {"id": event["id"], "ts": event["ts"],
                            "data": event["data"]}, ts=event["ts"])

    controller.event_sink = event_sink
    saved = db.get_setting("thresholds")
    if isinstance(saved, dict):
        try:
            controller.apply_thresholds(saved)
            logging.info("已恢复保存的阈值")
        except ValueError as exc:
            logging.warning("保存的阈值无效，已忽略: %s", exc)
    controller.start()

    stop_event = threading.Event()
    sampler = start_sampler(controller, db, controller.settings, stop_event)

    web = controller.settings.get("web", {})
    host = args.host or web.get("host", "0.0.0.0")
    port = args.port if args.port is not None else int(web.get("port", 8080))
    server = create_server(controller, db, host=host, port=port,
                           verbose=args.verbose)
    actual_port = server.server_address[1]
    logging.info("Web 控制台: http://127.0.0.1:%s/ (监听 %s:%s)",
                 actual_port, host, actual_port)
    logging.info("8899 目标: %s:%s；数据库: %s",
                 controller.settings.get("iot", {}).get("host"),
                 controller.settings.get("iot", {}).get("port"), db_path)

    https_server = None
    https_thread = None
    if not args.no_https:
        https_port = (args.https_port if args.https_port is not None
                      else int(web.get("https_port", 0) or 0))
        cert = args.ssl_cert or web.get("ssl_certfile") or ""
        key = args.ssl_key or web.get("ssl_keyfile") or ""
        if cert and not os.path.isabs(cert):
            cert = os.path.join(base_dir, cert)
        if key and not os.path.isabs(key):
            key = os.path.join(base_dir, key)
        if https_port and https_port != port and cert and key \
                and os.path.isfile(cert) and os.path.isfile(key):
            try:
                https_server = create_server(
                    controller, db, host=host, port=https_port,
                    verbose=args.verbose, ssl_certfile=cert, ssl_keyfile=key)
                https_thread = threading.Thread(
                    target=https_server.serve_forever,
                    kwargs={"poll_interval": 0.2}, name="https-server")
                https_thread.daemon = True
                https_thread.start()
                logging.info(
                    "HTTPS 控制台: https://127.0.0.1:%s/ （自签证书，首次需浏览器信任）",
                    https_port)
            except Exception as exc:
                logging.warning("HTTPS 启动失败（继续使用 HTTP）: %s", exc)
                https_server = None
        elif https_port and https_port != port:
            logging.info("未找到 HTTPS 证书/私钥，跳过 HTTPS；浏览器语音不可用，可回退实验箱语音模块")

    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        logging.info("收到 Ctrl+C，正在退出…")
    finally:
        stop_event.set()
        if https_server is not None:
            try:
                https_server.shutdown()
                https_server.server_close()
            except Exception:
                pass
        try:
            server.server_close()
        except Exception:
            pass
        controller.stop()
        db.close()
        if sim is not None:
            sim.stop()
        if sampler is not None:
            sampler.join(1.0)


if __name__ == "__main__":
    main()
