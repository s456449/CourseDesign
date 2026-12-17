#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
8899 控制帧测试工具（现场调试用，仅标准库，兼容 Python 3.7）

用法示例：
    # 在实验箱上测试 BLE RGB 灯：红 -> 绿 -> 蓝 -> 灭（各保持 2 秒）
    python3 send_control.py --proto 3 --sid A5 --index 1 --values FF0000 00FF00 0000FF 000000 --wait 2
    # 在 PC 上测试
    python3 send_control.py --host 192.168.137.29 --proto 3 --sid A5 --index 1 --values FF0000

说明：
- 帧格式按指导书 16.2“控制执行器”：
  AA LEN 02 SEQ 0F PROTO SID_H SID_L IDX VLEN VALUE... CHECKSUM
- 只用于调试；执行器动作请以现场物理现象为准，不要盲目发送高危险负载控制。
- 默认先发送“串口切换->无线模块”帧（AA 07 01 01 01 01 B5），再发控制帧。
"""

import argparse
import socket
import time


SWITCH_FRAME = bytes([0xAA, 0x07, 0x01, 0x01, 0x01, 0x01, 0xB5])


def hx(b):
    return " ".join("%02X" % x for x in b)


def build_control(proto, sid, index, seq, value):
    body = bytes([
        0xAA,
        11 + len(value),   # LEN = 11 + VLEN
        0x02,              # 无线传感
        seq & 0xFF,        # 帧序号
        0x0F,              # 控制执行器
        proto & 0xFF,
        (sid >> 8) & 0xFF,
        sid & 0xFF,
        index & 0xFF,
        len(value) & 0xFF,
    ]) + bytes(value)
    return body + bytes([sum(body) & 0xFF])


def read_frames(sock, wait_seconds):
    """读取若干帧并打印原始 hex；返回本窗口内收到的帧列表。"""
    frames = []
    buf = b""
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            d = sock.recv(4096)
        except socket.timeout:
            continue
        if not d:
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
            frames.append(f)
            note = ""
            if len(f) >= 6 and f[2] == 0x02 and f[4] == 0x10:
                note = "  <- 控制应答(0x10)"
            print("%s  RX %s%s" % (time.strftime("%H:%M:%S"), hx(f), note), flush=True)
    return frames


def main():
    ap = argparse.ArgumentParser(description="8899 控制帧测试工具")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--proto", type=lambda s: int(s, 16), default=0x03,
                    help="无线协议类型，十六进制：01 ZigBee 02 WiFi 03 BLE 04 LoRa（默认 03）")
    ap.add_argument("--sid", type=lambda s: int(s, 16), required=True,
                    help="执行器 ID，十六进制，如 A5=调光灯、A6=风扇、A1=蜂鸣器、A2=数码管")
    ap.add_argument("--index", type=int, default=1, help="索引，默认 1")
    ap.add_argument("--values", nargs="+", required=True,
                    help="一个或多个十六进制数据值，如 FF0000；每个值发一帧，间隔 --wait 秒")
    ap.add_argument("--wait", type=float, default=2.0, help="每个值发送后等待/读取秒数（默认 2）")
    ap.add_argument("--no-switch", action="store_true", help="不发送串口切换帧")
    ap.add_argument("--seq", type=lambda s: int(s, 16), default=0x01, help="起始帧序号，十六进制（默认 01）")
    args = ap.parse_args()

    s = socket.create_connection((args.host, args.port), timeout=5)
    s.settimeout(0.5)
    try:
        if not args.no_switch:
            s.sendall(SWITCH_FRAME)
            print("TX switch %s" % hx(SWITCH_FRAME), flush=True)
            time.sleep(0.3)
            # 清空切换后可能立即到来的数据，不影响后续
            read_frames(s, 0.3)
        seq = args.seq
        for val_hex in args.values:
            h = val_hex.replace(" ", "").replace(":", "")
            if len(h) % 2:
                h = "0" + h
            value = bytes.fromhex(h)
            frame = build_control(args.proto, args.sid, args.index, seq, value)
            s.sendall(frame)
            print("TX control seq=%02X value=%s : %s" % (seq, h.upper(), hx(frame)), flush=True)
            read_frames(s, args.wait)
            seq = (seq + 1) & 0xFF
    finally:
        try:
            s.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
