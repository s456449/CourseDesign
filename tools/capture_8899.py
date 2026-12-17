#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
8899 实时抓帧器（现场调试用，仅标准库，兼容 Python 3.7）

用途：连接实验箱数据服务，发送“串口切换->无线模块”帧，持续打印收到的数据帧。
默认连接本机 127.0.0.1:8899（在实验箱上运行）；也可在 PC 上指定 --host。

用法：
    python3 capture_8899.py
    python3 capture_8899.py --host 192.168.137.29
    python3 capture_8899.py --seconds 30
按 Ctrl+C 退出。

说明：
- 只发送串口切换帧，不发送任何执行器控制命令。
- 帧格式按《Android实验指导书V1.2》16.2 节：AA LEN TYPE SEQ ... CHECKSUM。
- 未知传感器 ID/值类型按原始字节打印，不强行解码。
- 0x0106（LoRa s05Human）：2026-12-17 现场实测确认
  b0-1 = 光照原始值（大端，遮挡约 380、环境约 1600、手电筒约 3800），
  b2 = 人体/PIR 状态（0/1）。
- 0x0002/0x0004（ZigBee）2026-12-17 实测：手册标度与实际固件不一致。
  0002 的原始值更像 ×100（1700→17.00℃、4000→40.00%RH）；
  0004 数据不是 IEEE float，而是 4 字节整数（raw/256 得到 2~94，疑似 cm，待标尺标定）。
  本工具同时打印原始值，换算仅作现场参考。
"""

import argparse
import socket
import sys
import time

SWITCH_FRAME = bytes([0xAA, 0x07, 0x01, 0x01, 0x01, 0x01, 0xB5])

SENSOR_NAMES = {
    0x0001: "光照",
    0x0002: "温湿度",
    0x0003: "雨雪",
    0x0004: "超声波",
    0x0005: "震动",
    0x0006: "人体感应",
    0x0007: "红外对射",
    0x0008: "声音",
    0x0009: "磁感应",
    0x000A: "可燃气体",
    0x000E: "火焰检测",
    0x0010: "大气压力",
    0x00A1: "蜂鸣器",
    0x00A2: "数码管",
    0x00A3: "继电器",
    0x00A4: "震动马达",
    0x00A5: "调光灯",
    0x00A6: "风扇",
    0x00A7: "电机",
    0xA5A8: "BLE RGB 灯状态",
}

PROTO_NAMES = {0x01: "ZigBee", 0x02: "WiFi", 0x03: "BLE", 0x04: "LoRa",
               0x05: "NRF24", 0x06: "433", 0x07: "6LoWPAN"}


def hx(b):
    """Python 3.7 兼容的十六进制串（bytes.hex(sep) 是 3.8+）。"""
    return " ".join("%02X" % x for x in b)


def decode_hint(sid, data):
    """仅对已知格式给出可读提示；未知格式返回空串。"""
    try:
        if sid == 0x0001 and len(data) >= 2:
            return "light=%d" % int.from_bytes(data[:2], "big")
        if sid == 0x0002 and len(data) >= 4:
            t = int.from_bytes(data[0:2], "big")
            h = int.from_bytes(data[2:4], "big")
            return "T_raw=%d H_raw=%d (T/100=%.2fC H/100=%.2f%%)" % (t, h, t / 100.0, h / 100.0)
        if sid == 0x0004 and len(data) >= 4:
            raw = int.from_bytes(data[:4], "big")
            return "raw=0x%08X (%d); /256=%.2f (疑似cm,待标定)" % (raw, raw, raw / 256.0)
        if sid in (0x0003, 0x0005, 0x0006, 0x0007, 0x0008, 0x0009, 0x000E) and data:
            return "%s=%d" % (SENSOR_NAMES.get(sid, "bool"), data[0])
        if sid in (0x000A, 0x000B, 0x000F) and len(data) >= 2:
            return "raw=%d" % int.from_bytes(data[:2], "big")
        if sid == 0x00A2 and data:
            # 12.17 实测：节点状态为 2B（如 00 02 / 00 34），低字节为两位 BCD；
            # 控制帧 VLEN=1，值 0x12 显示 "12"、0x34 显示 "34"。
            if len(data) >= 2:
                v = data[-1]
                hi, lo = (v >> 4) & 0x0F, v & 0x0F
                if hi <= 9 and lo <= 9:
                    return "seg_raw=%s -> display '%d%d' (BCD)" % (hx(data), hi, lo)
                return "seg_raw=%s (not BCD)" % hx(data)
            return "seg=0x%02X" % data[0]
        if sid == 0x00A1 and data:
            return "buzzer=%d" % data[0]
        if sid == 0x00A6 and data:
            return "fan=%d" % data[0]
        if sid == 0xA9A6 and len(data) >= 2:
            return "unknown_A9A6=%d" % int.from_bytes(data[:2], "big")
        if sid == 0x0106:
            if len(data) >= 3:
                return "light_raw=%d human=%d" % (
                    int.from_bytes(data[0:2], "big"), data[2])
            return "len=%d" % len(data)
        if sid == 0xA5A8 and len(data) >= 3:
            return "rgb=(%d,%d,%d) extra=%d" % (
                data[0], data[1], data[2], data[3] if len(data) >= 4 else -1)
    except Exception:
        pass
    return ""


def handle_frame(f, state):
    """打印一帧；state 用于累计计数。"""
    state["frames"] += 1
    stamp = time.strftime("%H:%M:%S")
    if len(f) >= 10 and f[2] == 0x02 and f[4] == 0x05:
        proto, sid, idx, vt = f[5], (f[6] << 8) | f[7], f[8], f[9]
        data = f[10:-1]
        name = SENSOR_NAMES.get(sid, "未知")
        hint = decode_hint(sid, data)
        print("%s  [%s] sid=0x%04X(%s) idx=%d vt=0x%02X data=%s  %s" % (
            stamp, PROTO_NAMES.get(proto, "proto%02X" % proto),
            sid, name, idx, vt, hx(data), hint), flush=True)
    elif len(f) >= 6 and f[2] == 0x02 and f[4] == 0x03:
        print("%s  [路由信息] %s" % (stamp, hx(f)), flush=True)
    else:
        print("%s  [其他帧] %s" % (stamp, hx(f)), flush=True)


def run(host, port, seconds):
    deadline = time.time() + seconds if seconds and seconds > 0 else None
    while True:
        if deadline and time.time() >= deadline:
            return
        try:
            s = socket.create_connection((host, port), timeout=5)
            s.settimeout(0.5)
            s.sendall(SWITCH_FRAME)
            print("已连接 %s:%d，发送串口切换帧 %s；按 Ctrl+C 退出" % (
                host, port, hx(SWITCH_FRAME)), flush=True)
        except Exception as e:
            print("连接失败：%s（2 秒后重试）" % e, flush=True)
            time.sleep(2)
            continue
        state = {"frames": 0}
        buf = b""
        try:
            while True:
                if deadline and time.time() >= deadline:
                    return
                try:
                    d = s.recv(4096)
                except socket.timeout:
                    continue
                if not d:
                    print("连接断开，准备重连…", flush=True)
                    break
                buf += d
                while len(buf) >= 2:
                    if buf[0] != 0xAA:
                        buf = buf[1:]
                        continue
                    ln = buf[1]
                    if ln < 7 or ln > 40:
                        buf = buf[1:]
                        continue
                    if len(buf) < ln:
                        break
                    f = buf[:ln]
                    if (sum(f[:-1]) & 0xFF) != f[-1]:
                        buf = buf[1:]
                        continue
                    buf = buf[ln:]
                    handle_frame(f, state)
        finally:
            try:
                s.close()
            except Exception:
                pass
        if deadline and time.time() >= deadline:
            return
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description="8899 实时抓帧器（调试用）")
    ap.add_argument("--host", default="127.0.0.1", help="实验箱 IP（默认本机 127.0.0.1）")
    ap.add_argument("--port", type=int, default=8899, help="数据服务端口（默认 8899）")
    ap.add_argument("--seconds", type=int, default=0, help="运行秒数，0 表示一直运行")
    args = ap.parse_args()
    try:
        run(args.host, args.port, args.seconds)
    except KeyboardInterrupt:
        print("\n已退出。", flush=True)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
