#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
8899 语音识别模块测试工具（现场调试用，仅标准库，兼容 Python 3.7）

协议依据：《Android 实验指导书 V1.2》17.4 语音识别模块（PDF P323-P329）
- 先向 iot 数据服务发送裸 Socket 包 4C 4B 01 04：串口 1、波特率 115200
- 再发送串口切换帧 AA 07 01 01 01 03 B7：切换到模块 3（本实验箱语音）
  说明：指导书 17.4 写的是 switchModule(2)，但指导书 16.2 的模块表与
  12.17 实测均表明模块 2 是指纹；本箱语音实际接在模块 3，故默认 --module 3。
- 打开语音：AA 07 A0 00 01 01 53；关闭：AA 07 A0 00 01 00 52
- 打开成功应答：AA 07 A0 00 02 01 54
- 识别结果帧：本箱实测为 AA 07 A0 01 03 <结果码> <校验>
  （指导书示例写 B3=00；实测 B3=01，解析按 B4=03/B5=结果码 即可兼容）
  01 窗帘开 / 02 窗帘关 / 03 风扇开 / 04 风扇关 / 05 开报警 / 06 关报警
  07 灯打开 / 08 灯关闭 / 09 红灯亮 / 0A 绿灯亮 / 0B 蓝灯亮 / 0C 黄灯亮

用法（在 PC 上运行，默认实验箱 192.168.137.29）：
  python3 voice_test.py --host 192.168.137.29 --module 3 --seconds 30
测试流程：打开语音 -> 监听/打印识别结果 -> 关闭语音 -> 切回无线模块 1。
注意：语音期间无线数据会中断，结束后自动恢复；只发送语音开关命令，不控制其他执行器。
"""

import argparse
import socket
import sys
import time

RAW_SWITCH_SERIAL = bytes([0x4C, 0x4B, 0x01, 0x04])  # 串口 1, 115200
SWITCH_WIRELESS = bytes([0xAA, 0x07, 0x01, 0x01, 0x01, 0x01, 0xB5])

VOICE_FRAME_OPEN = bytes([0xAA, 0x07, 0xA0, 0x00, 0x01, 0x01])
VOICE_FRAME_CLOSE = bytes([0xAA, 0x07, 0xA0, 0x00, 0x01, 0x00])


def add_checksum(body):
    return body + bytes([sum(body) & 0xFF])


def switch_frame(module):
    return add_checksum(bytes([0xAA, 0x07, 0x01, 0x01, 0x01, module & 0xFF]))


VOICE_OPEN = add_checksum(VOICE_FRAME_OPEN)
VOICE_CLOSE = add_checksum(VOICE_FRAME_CLOSE)

VOICE_RESULTS = {
    0x01: "窗帘开", 0x02: "窗帘关", 0x03: "风扇开", 0x04: "风扇关",
    0x05: "开报警", 0x06: "关报警", 0x07: "灯打开", 0x08: "灯关闭",
    0x09: "红灯亮", 0x0A: "绿灯亮", 0x0B: "蓝灯亮", 0x0C: "黄灯亮",
}


def hx(b):
    return " ".join("%02X" % x for x in b)


def read_frames(sock, wait_seconds):
    """读取并解析 AA 帧；返回本次收到的帧列表。"""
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
            ts = time.strftime("%H:%M:%S")
            if f[2] == 0xA0 and len(f) >= 7:
                if f[4] == 0x02:
                    if f[5] == 0x01:
                        print("%s  [语音] 打开成功应答 %s" % (ts, hx(f)), flush=True)
                    else:
                        print("%s  [语音] 关闭/其他应答 %s" % (ts, hx(f)), flush=True)
                elif f[4] == 0x03:
                    code = f[5]
                    print("%s  [语音] 识别结果 0x%02X %s  %s" % (
                        ts, code, VOICE_RESULTS.get(code, "未知"), hx(f)), flush=True)
                else:
                    print("%s  [语音] %s" % (ts, hx(f)), flush=True)
            else:
                print("%s  RX %s" % (ts, hx(f)), flush=True)
    return frames


def raw_listen(sock, wait_seconds):
    """原始字节监听：不要求数据必须是 AA 帧，便于发现非标准结果。"""
    print("--- RAW 监听（直接打印所有串口字节）---", flush=True)
    deadline = time.time() + wait_seconds
    sock.settimeout(0.5)
    while time.time() < deadline:
        try:
            d = sock.recv(4096)
        except socket.timeout:
            continue
        if not d:
            break
        ts = time.strftime("%H:%M:%S")
        asc = "".join(chr(c) if 32 <= c < 127 else "." for c in d)
        print("%s RAW %s | %s" % (ts, hx(d), asc), flush=True)


def main():
    ap = argparse.ArgumentParser(description="8899 语音识别模块测试工具")
    ap.add_argument("--host", default="192.168.137.29", help="实验箱地址")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--seconds", type=float, default=30.0, help="打开后监听秒数（默认 30）")
    ap.add_argument("--lead", type=float, default=2.0, help="打开后到开始计时的等待秒数（默认 2）")
    ap.add_argument("--module", type=int, default=3, help="语音模块的串口切换号（默认 3；不要用指导书的 2）")
    ap.add_argument("--raw", action="store_true", help="监听阶段直接打印原始字节（不解析帧）")
    ap.add_argument("--no-close", action="store_true", help="结束后不关闭语音、不切回无线（仅调试）")
    args = ap.parse_args()

    s = socket.create_connection((args.host, args.port), timeout=5)
    s.settimeout(0.5)
    opened = False
    try:
        # 1) 串口参数：串口 1, 115200（裸 Socket 包，不是 AA 帧）
        s.sendall(RAW_SWITCH_SERIAL)
        print("TX raw switchSerial %s" % hx(RAW_SWITCH_SERIAL), flush=True)
        time.sleep(0.8)
        read_frames(s, 0.3)

        # 2) 切换到语音模块（本箱实测为模块 3；模块 2 是指纹）
        sw = switch_frame(args.module)
        s.sendall(sw)
        print("TX switchModule(%d) %s" % (args.module, hx(sw)), flush=True)
        time.sleep(0.5)
        read_frames(s, 0.3)

        # 3) 打开语音
        s.sendall(VOICE_OPEN)
        opened = True
        print("TX voice open %s" % hx(VOICE_OPEN), flush=True)
        time.sleep(args.lead)
        if args.raw:
            raw_listen(s, args.seconds)
        else:
            read_frames(s, args.seconds)

        # 4) 关闭语音并切回无线模块
        if not args.no_close:
            s.sendall(VOICE_CLOSE)
            print("TX voice close %s" % hx(VOICE_CLOSE), flush=True)
            time.sleep(0.8)
            read_frames(s, 0.8)
            s.sendall(SWITCH_WIRELESS)
            print("TX switchModule(1) %s" % hx(SWITCH_WIRELESS), flush=True)
            time.sleep(0.5)
            print("已切回无线模块；监听 2 秒确认数据恢复：", flush=True)
            read_frames(s, 2.0)
    finally:
        if opened and not args.no_close:
            try:
                s.sendall(VOICE_CLOSE)
                time.sleep(0.3)
                s.sendall(SWITCH_WIRELESS)
            except Exception:
                pass
        s.close()


if __name__ == "__main__":
    main()
