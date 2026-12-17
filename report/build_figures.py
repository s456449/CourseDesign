# -*- coding: utf-8 -*-
"""生成课程设计报告用的框图、流程图与实测曲线（Pillow 绘制，无 matplotlib 依赖）。"""
from __future__ import annotations

import csv
import math
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FIG = ROOT / "figures"
FIG.mkdir(exist_ok=True)
FONT_DIR = Path(r"C:\Windows\Fonts")
FONT_REG = FONT_DIR / "msyh.ttc"
FONT_BOLD = FONT_DIR / "msyhbd.ttc"

INK = "#1F2937"
MUTED = "#4B5563"
LINE = "#6B7280"
BLUE = "#1D4ED8"
BLUE_FILL = "#EAF2FF"
BLUE_LINE = "#93B4E8"
GREEN = "#047857"
GREEN_FILL = "#E9FBF3"
GREEN_LINE = "#86D9B7"
ORANGE = "#B45309"
ORANGE_FILL = "#FFF7E8"
ORANGE_LINE = "#F0C27A"
PURPLE = "#6D28D9"
PURPLE_FILL = "#F1ECFF"
PURPLE_LINE = "#C4B5FD"
GRAY_FILL = "#F8FAFC"
GRAY_LINE = "#CBD5E1"
DARK = "#16324F"
WHITE = "#FFFFFF"

_font_cache = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(str(FONT_BOLD if bold else FONT_REG), size)
    return _font_cache[key]


def text(draw, xy, s, size=26, bold=False, fill=INK, anchor="mm", align="center", spacing=6):
    draw.multiline_text(xy, s, font=font(size, bold), fill=fill, anchor=anchor,
                        align=align, spacing=spacing)


def box(draw, xy, title, sub="", fill=BLUE_FILL, outline=BLUE_LINE, title_color=INK,
        sub_color=INK, title_size=30, sub_size=23, radius=18, width=3, sub_spacing=6):
    x0, y0, x1, y1 = xy
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    n_sub = len(sub.split("\n")) if sub else 0
    title_h = title_size * 1.25
    sub_h = sub_size * 1.42 * n_sub
    total = title_h + ((sub_spacing + sub_h) if sub else 0)
    y = cy - total / 2.0
    text(draw, (cx, y + title_h / 2.0), title, size=title_size, bold=True,
         fill=title_color, anchor="mm")
    if sub:
        text(draw, (cx, y + title_h + sub_spacing + sub_h / 2.0), sub, size=sub_size,
             fill=sub_color, anchor="mm", spacing=sub_spacing)


def diamond(draw, cx, cy, w, h, s, fill=WHITE, outline=PURPLE_LINE, size=25,
            color=INK, width=3):
    pts = [(cx, cy - h / 2.0), (cx + w / 2.0, cy), (cx, cy + h / 2.0), (cx - w / 2.0, cy)]
    draw.polygon(pts, fill=fill)
    draw.line(pts + [pts[0]], fill=outline, width=width, joint="curve")
    text(draw, (cx, cy), s, size=size, fill=color, anchor="mm", spacing=5)


def arrow(draw, points, color=LINE, width=5, both=False, head=18):
    draw.line(points, fill=color, width=width, joint="curve")
    def head_at(p0, p1):
        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        x, y = p1
        left = (x - head * math.cos(ang - 0.45), y - head * math.sin(ang - 0.45))
        right = (x - head * math.cos(ang + 0.45), y - head * math.sin(ang + 0.45))
        draw.polygon([p1, left, right], fill=color)
    head_at(points[-2], points[-1])
    if both:
        head_at(points[1], points[0])


def save(img, name, white=True):
    if white:
        bg = Image.new("RGB", img.size, WHITE)
        img = Image.alpha_composite(bg.convert("RGBA"), img.convert("RGBA")).convert("RGB")
    img.save(FIG / name, dpi=(300, 300))
    print("saved", name, img.size)


# ----------------------------------------------------------------------
# 图 2-1  系统总体架构
# ----------------------------------------------------------------------
def fig2_1():
    W, H = 2200, 1220
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)

    def band(y0, y1, fill, outline, label):
        d.rounded_rectangle((30, y0, W - 30, y1), radius=24, fill=fill, outline=outline, width=3)
        d.rounded_rectangle((48, y0 + 12, 190, y0 + 58), radius=12, fill=WHITE, outline=outline, width=2)
        text(d, (119, y0 + 35), label, size=23, bold=True, fill=INK)

    band(30, 300, "#F4F8FF", "#D7E4F7", "应用层")
    band(345, 685, "#F2FBF7", "#CDE9DD", "网络层")
    band(730, 1185, "#FFFBF2", "#F0DFC4", "感知/执行层")

    # 应用层
    box(d, (190, 95, 650, 245), "PC 浏览器 / 手机", "Web UI（响应式页面）\nHTTP / HTTPS 远程访问",
        fill=BLUE_FILL, outline=BLUE_LINE)
    box(d, (750, 80, 1500, 260), "RK3399 主控（智能家居主程序）",
        "Ubuntu 16.04.7 LTS · Python 3.7.4\nHTTP/HTTPS 服务 · 规则引擎 · SQLite\n语音识别结果映射 · 模拟器",
        fill=BLUE_FILL, outline=BLUE_LINE)
    box(d, (1600, 95, 2110, 245), "箱端 /usr/bin/iot", "TCP 8899 数据服务\n串口 1：115200（模块切换）",
        fill=BLUE_FILL, outline=BLUE_LINE)
    arrow(d, [(650, 170), (750, 170)], both=True, color=LINE)
    text(d, (700, 132), "HTTP/HTTPS", size=20, fill=MUTED)
    text(d, (700, 208), "8080 / 8443", size=20, fill=MUTED)
    arrow(d, [(1500, 170), (1600, 170)], both=True, color=LINE)
    text(d, (1550, 132), "TCP 8899", size=20, fill=MUTED)

    # 网络层：4 协调器
    coords = [
        (263, 623, "ZigBee 协调器", "3 个节点\n温湿度 / 蜂鸣器 / 超声波"),
        (867, 1227, "WiFi 协调器", "2 个节点\n烟雾 / 风扇"),
        (1245, 1605, "BLE 4.0 协调器", "1 个节点\nRGB 氛围灯"),
        (1615, 1975, "LoRa 协调器", "2 个节点\n光照+PIR / 数码管"),
    ]
    bus_y = 322
    d.line([(1855, 260), (1855, bus_y)], fill=LINE, width=5)
    d.line([(443, bus_y), (1795, bus_y)], fill=LINE, width=5)
    for (x0, x1, t, s) in coords:
        cx = (x0 + x1) / 2.0
        d.line([(cx, bus_y), (cx, 370)], fill=LINE, width=5)
        arrow(d, [(cx, 360), (cx, 375)], color=LINE, width=5, head=16)
        box(d, (x0, 375, x1, 500), t, s, fill=GREEN_FILL, outline=GREEN_LINE,
            title_size=28, sub_size=21)

    # 部署/节点
    nodes = [
        (80, "s02Sht30", "温湿度 SHT30\nZigBee · 0x0002"),
        (328, "s12Buzzer", "蜂鸣器执行器\nZigBee · 0x00A1"),
        (576, "s20Ultrasonic", "超声波 SR04\nZigBee · 0x0004"),
        (808, "s10Smog", "烟雾/可燃气体\nWiFi · 0x000A"),
        (1056, "s21Fan", "风扇执行器\nWiFi · 0x00A6"),
        (1296, "s14Dlight", "RGB 调光灯\nBLE · 0x00A5"),
        (1546, "s05Human", "光照 + PIR 人体\nLoRa · 0x0106"),
        (1794, "s13Seg", "两位数码管\nLoRa · 0x00A2"),
    ]
    for x, name, role in nodes:
        box(d, (x, 545, x + 250, 690), name, role, fill=ORANGE_FILL, outline=ORANGE_LINE,
            title_size=25, sub_size=19)
    # 协调器到节点组的指示
    for cx, xs in [((263 + 623) / 2, (80, 328, 576)),
                   ((867 + 1227) / 2, (808, 1056)),
                   ((1245 + 1605) / 2, (1296,)),
                   ((1615 + 1975) / 2, (1546, 1794))]:
        group_cx = sum(xs) / float(len(xs)) + 125
        arrow(d, [(cx, 500), (cx, 522), (group_cx, 522), (group_cx, 545)], color=LINE, width=4, head=14)
    # 扩展与人机
    box(d, (80, 800, 2120, 905), "扩展与人机模块（18 模块中的 6 个）",
        "125K RFID · 13.56M RFID · 900M UHF · 2.4G 阅读器 · 指纹识别 · 语音识别\n"
        "18 个模块全部上电/单模块验证；主程序接入 8 个无线节点 + 语音模块",
        fill=PURPLE_FILL, outline=PURPLE_LINE, title_size=27, sub_size=22)
    box(d, (80, 940, 2120, 1140), "数据流与职责",
        "传感器/执行器 <-> 节点 <-> 协调器 <-> /usr/bin/iot（串口 1） <-> TCP 8899 <-> IotClient/Controller <-> RuleEngine/AppState <-> HTTP/HTTPS <-> Web UI\n"
        "外部硬件：无额外传感器/继电器；PC 与实验箱通过 192.168.137.0/24 热点网络连接；箱体 12V DC 供电",
        fill=GRAY_FILL, outline=GRAY_LINE, title_size=27, sub_size=22)
    save(img, "fig2-1-system-architecture.png")


# ----------------------------------------------------------------------
# 图 3-1  硬件组成
# ----------------------------------------------------------------------
def fig3_1():
    W, H = 2200, 1260
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    # 外框
    d.rounded_rectangle((30, 30, W - 30, H - 30), radius=28, fill="#FFFFFF", outline=DARK, width=4)
    # 虚线效果用细线模拟
    d.rounded_rectangle((42, 42, W - 42, H - 42), radius=24, fill=None, outline="#C9D6E5", width=2)
    d.rounded_rectangle((60, 55, 1020, 104), radius=14, fill=DARK, outline=DARK, width=2)
    text(d, (540, 80), "XC-IOT-VLA 物联网综合教学实验箱（12V DC 供电）", size=27, bold=True, fill=WHITE)

    # 顶部主控
    box(d, (760, 125, 1450, 235), "RK3399 主控 + 10.1 寸触摸屏",
        "Ubuntu 16.04.7 LTS（aarch64）· Python 3.7.4", fill=BLUE_FILL, outline=BLUE_LINE,
        title_size=28, sub_size=22)
    box(d, (760, 250, 1450, 320), "底板资源", "串口 1 / 模块切换 / 12V 配电 / Mini-USB",
        fill=GRAY_FILL, outline=GRAY_LINE, title_size=25, sub_size=20)

    # 左右模块
    box(d, (80, 125, 690, 320), "4 类无线协调器",
        "ZIGB-COO-1-1、WIFI-AP-1-1\nBLE-CEN-1-1、LORA-HOST-1-1\n统一挂接到底板串口/数据服务",
        fill=GREEN_FILL, outline=GREEN_LINE, title_size=26, sub_size=21)
    box(d, (1510, 125, 2120, 320), "扩展与人机模块（6 个）",
        "125K RFID（INTL-LF125）\n13.56M RFID（INTL-HF1356）\n900M UHF（未标模块）、2.4G 阅读器\n指纹（INTL-FING1）、语音（INTL-LD33）",
        fill=PURPLE_FILL, outline=PURPLE_LINE, title_size=26, sub_size=19)
    arrow(d, [(690, 220), (760, 220)], both=True, color=LINE)
    arrow(d, [(1450, 220), (1510, 220)], both=True, color=LINE)

    # 底部网络分栏
    cols = [
        (80, 575, "ZigBee 协调器 + 3 个节点", [
            ("s02Sht30", "温湿度 SHT30", "0x0002 · 整数/百倍"),
            ("s12Buzzer", "蜂鸣器", "0x00A1 · 0x40 开"),
            ("s20Ultrasonic", "超声波 SR04", "0x0004 · raw/256 近似 cm"),
        ], GREEN_FILL, GREEN_LINE),
        (600, 1085, "WiFi 协调器 + 2 个节点", [
            ("s10Smog", "烟雾/可燃气体", "0x000A · 阈值 200"),
            ("s21Fan", "风扇", "0x00A6 · 报警联动"),
        ], BLUE_FILL, BLUE_LINE),
        (1110, 1590, "BLE 4.0 协调器 + 1 个节点", [
            ("s14Dlight", "RGB 调光灯", "0x00A5 · 3B RGB"),
        ], ORANGE_FILL, ORANGE_LINE),
        (1620, 2130, "LoRa 协调器 + 2 个节点", [
            ("s05Human", "光照 + PIR 人体", "0x0106 · 3B"),
            ("s13Seg", "两位数码管", "0x00A2 · 1B BCD"),
        ], PURPLE_FILL, PURPLE_LINE),
    ]
    # 从底板到四列的连接
    d.line([(1105, 320), (1105, 350)], fill=LINE, width=5)
    d.line([(327, 350), (1875, 350)], fill=LINE, width=5)
    for x0, x1, header, items, fill, line in cols:
        cx = (x0 + x1) / 2.0
        d.line([(cx, 350), (cx, 390)], fill=LINE, width=5)
        arrow(d, [(cx, 380), (cx, 395)], color=LINE, width=5, head=15)
        box(d, (x0, 395, x1, 475), header, "", fill=fill, outline=line, title_size=24)
        y = 500
        for name, role, detail in items:
            box(d, (x0 + 15, y, x1 - 15, y + 90), name, role + " ｜ " + detail, fill=WHITE,
                outline=line, title_size=23, sub_size=18)
            y += 105
    # 主程序接入说明
    box(d, (80, 830, 2130, 1010), "主程序接入与外部硬件",
        "主程序接入：4 个无线协调器 + 8 个无线节点 + 语音识别模块；RFID、指纹模块完成上电与单模块验证，作为后续扩展。\n"
        "外部硬件：无外接 CO2/PM2.5 传感器、无外接 RTC、无继电器模块；PC 通过 Wi-Fi 热点访问实验箱，箱体由 12V 直流适配器供电。",
        fill=GRAY_FILL, outline=GRAY_LINE, title_size=26, sub_size=21)
    box(d, (80, 1040, 2130, 1180), "选型结论",
        "协议覆盖：ZigBee 低功耗组网、WiFi 高带宽易接入、BLE 点对点低功耗、LoRa 远距离低速率；\n"
        "传感/执行覆盖：温湿度、光照、人体、烟雾/可燃气体、超声波、RGB、风扇、蜂鸣器、数码管、语音、RFID、指纹。",
        fill=BLUE_FILL, outline=BLUE_LINE, title_size=26, sub_size=21)
    save(img, "fig3-1-hardware-composition.png")


# ----------------------------------------------------------------------
# 图 4-1  软件架构
# ----------------------------------------------------------------------
def fig4_1():
    W, H = 2200, 1240
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)

    def band(y0, y1, fill, outline, label):
        d.rounded_rectangle((30, y0, W - 30, y1), radius=22, fill=fill, outline=outline, width=3)
        d.rounded_rectangle((48, y0 + 12, 176, y0 + 54), radius=11, fill=WHITE, outline=outline, width=2)
        text(d, (112, y0 + 33), label, size=22, bold=True, fill=INK)

    band(30, 270, "#F4F8FF", "#D7E4F7", "展示层")
    band(310, 735, "#F2FBF7", "#CDE9DD", "应用层")
    band(775, 1080, "#FFFBF2", "#F0DFC4", "接入层")
    band(1110, 1205, "#F7F5FF", "#DDD4F5", "测试/仿真")

    # 展示层
    box(d, (190, 75, 850, 225), "Web UI（HTML / CSS / JS）",
        "状态卡片 · 历史曲线 · 事件日志 · 阈值表单\n执行器控制 · 场景 · 报警弹窗 · 语音来源", fill=BLUE_FILL, outline=BLUE_LINE)
    box(d, (900, 75, 1420, 225), "Web Speech API",
        "浏览器麦克风\nChrome/Edge · HTTPS 安全上下文", fill=PURPLE_FILL, outline=PURPLE_LINE)
    box(d, (1470, 75, 2110, 225), "HTTP / HTTPS API",
        "轮询 /api/status 2 s\nPOST /api/actuator、/api/voice/text 等", fill=BLUE_FILL, outline=BLUE_LINE)
    arrow(d, [(850, 150), (900, 150)], both=True, color=LINE)
    arrow(d, [(1420, 150), (1470, 150)], both=True, color=LINE)

    # 应用层
    box(d, (190, 360, 760, 520), "app/web/server.py",
        "ThreadingHTTPServer / HTTPS\n静态文件 · REST 路由 · 鉴权可选",
        fill=GREEN_FILL, outline=GREEN_LINE)
    box(d, (820, 360, 1390, 520), "AppController",
        "帧解析 · 执行器命令 · 语音路由/码表\n场景 · 阈值校验 · 事件记录",
        fill=GREEN_FILL, outline=GREEN_LINE)
    box(d, (1450, 350, 2110, 445), "RuleEngine", "自动照明 · 烟雾报警 · 场景规则",
        fill=GREEN_FILL, outline=GREEN_LINE, title_size=28, sub_size=21)
    box(d, (1450, 465, 2110, 560), "AppState + Database",
        "线程安全状态 · SQLite：samples / events / settings",
        fill=GREEN_FILL, outline=GREEN_LINE, title_size=26, sub_size=20)
    box(d, (190, 575, 760, 690), "config/settings.json · devices.json",
        "阈值/场景/网络/语音/HTTPS 配置", fill=GRAY_FILL, outline=GRAY_LINE, title_size=24, sub_size=20)
    box(d, (820, 575, 1390, 690), "IotClient",
        "8899 TCP 后台线程 · 自动重连 · 默认切模块 1", fill=ORANGE_FILL, outline=ORANGE_LINE, title_size=25, sub_size=20)
    arrow(d, [(760, 440), (820, 440)], both=True, color=LINE)
    arrow(d, [(1390, 440), (1450, 440)], both=True, color=LINE)
    arrow(d, [(1780, 445), (1780, 465)], both=True, color=LINE)
    arrow(d, [(1105, 520), (1105, 575)], both=True, color=LINE)
    arrow(d, [(1390, 632), (1450, 632)], color=LINE)
    text(d, (1420, 605), "事件", size=19, fill=MUTED)
    # 接入层
    box(d, (190, 820, 760, 980), "protocol.py",
        "8899 帧头/长度/类型/序号/校验\n控制帧 · 4C4B 串口切换 · 语音帧", fill=ORANGE_FILL, outline=ORANGE_LINE)
    box(d, (820, 820, 1390, 980), "app/core/iot_client.py",
        "connect → 接收线程 → 帧回调\n断线重连 · 发送控制帧", fill=ORANGE_FILL, outline=ORANGE_LINE)
    box(d, (1450, 820, 2110, 980), "箱端 /usr/bin/iot",
        "TCP 8899（默认）· 串口 1：115200\n4 个协调器 → 8 个无线节点", fill=ORANGE_FILL, outline=ORANGE_LINE)
    d.line([(1790, 225), (1790, 292), (475, 292), (475, 360)], fill=BLUE, width=4)
    arrow(d, [(475, 342), (475, 360)], color=BLUE, width=4, head=15)
    text(d, (1070, 274), "REST API", size=20, fill=BLUE)
    arrow(d, [(1390, 900), (1450, 900)], both=True, color=LINE)
    arrow(d, [(760, 900), (820, 900)], both=True, color=LINE)
    arrow(d, [(1105, 690), (1105, 820)], both=True, color=LINE)

    # 测试/仿真
    box(d, (190, 1125, 2110, 1190), "sim/simulator.py（8899 模拟 + 8898 状态注入） · tests/test_core.py（21 项） · tools/capture_8899.py / send_control.py",
        "", fill=PURPLE_FILL, outline=PURPLE_LINE, title_size=23)
    save(img, "fig4-1-software-architecture.png")


# ----------------------------------------------------------------------
# 通用流程图元素
# ----------------------------------------------------------------------
def start_end(d, cx, y, s, w=280, h=64):
    x0, x1 = cx - w / 2.0, cx + w / 2.0
    d.rounded_rectangle((x0, y, x1, y + h), radius=h / 2.0, fill=DARK, outline=DARK, width=2)
    text(d, (cx, y + h / 2.0), s, size=25, bold=True, fill=WHITE)


def pbox(d, cx, y, s, w=880, h=92, fill=WHITE, outline=PURPLE_LINE, size=24):
    box(d, (cx - w / 2.0, y, cx + w / 2.0, y + h), s, "", fill=fill, outline=outline,
        title_size=size)


def vdown(d, x, y0, y1, label=None, color=LINE, width=4):
    arrow(d, [(x, y0), (x, y1)], color=color, width=width, head=15)
    if label:
        text(d, (x + 20, (y0 + y1) / 2.0), label, size=20, fill=MUTED, anchor="lm")


# ----------------------------------------------------------------------
# 图 4-2  主程序流程
# ----------------------------------------------------------------------
def fig4_2():
    W, H = 1600, 1920
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    cx = 650
    start_end(d, cx, 35, "开始")
    vdown(d, cx, 99, 135)
    pbox(d, cx, 140, "读取 config/settings.json、devices.json\n初始化 SQLite、AppState、RuleEngine", h=95)
    vdown(d, cx, 235, 275)
    pbox(d, cx, 280, "启动 IotClient → 127.0.0.1:8899\n失败自动重试；切换并监测无线模块 1", h=95)
    vdown(d, cx, 375, 415)
    pbox(d, cx, 420, "启动 Web/HTTPS 服务（8080/8443）\n启动规则 tick 线程", h=95)
    vdown(d, cx, 515, 555)
    pbox(d, cx, 560, "阻塞读取 8899 数据帧\n校验和后交给 protocol 解析", h=95, fill=BLUE_FILL, outline=BLUE_LINE)
    vdown(d, cx, 655, 695)
    pbox(d, cx, 700, "解析协议/传感器 ID/值/类型\n更新 AppState 与传感器时间戳", h=95)
    vdown(d, cx, 795, 835)
    pbox(d, cx, 840, "RuleEngine.on_sensor()\n计算自动照明 / 烟雾报警命令", h=95)
    vdown(d, cx, 935, 975)
    diamond(d, cx, 1045, 480, 140, "有待发控制命令？", size=25)
    vdown(d, cx, 1115, 1155, "否")
    pbox(d, cx, 1160, "规则 tick：检查 60 s 无人延时关灯\n记录采样/事件（采样 2 s、阈值可调）", h=95)
    vdown(d, cx, 1255, 1300)
    diamond(d, cx, 1370, 420, 130, "收到停止信号？", size=25)
    vdown(d, cx, 1435, 1480, "是")
    pbox(d, cx, 1485, "关闭 IotClient / HTTP(S) 服务\n落库并退出", h=88)
    start_end(d, cx, 1620, "结束", w=240, h=60)
    vdown(d, cx, 1573, 1620)
    # 否 -> 回读循环
    d.line([(cx, 1435), (cx, 1460), (90, 1460), (90, 607)], fill=LINE, width=4)
    arrow(d, [(90, 607), (210, 607)], color=LINE, width=4, head=15)
    text(d, (120, 1432), "否 → 继续读取下一帧", size=21, fill=MUTED, anchor="lm")
    # 是 -> 发送命令
    arrow(d, [(cx + 240, 1045), (1170, 1045)], color=BLUE, width=4, head=15)
    text(d, (920, 1020), "是", size=22, fill=BLUE)
    box(d, (1170, 980, 1530, 1110), "Controller 翻译控制帧\nIotClient 发送（8899）",
        "", fill=BLUE_FILL, outline=BLUE_LINE, title_size=24)
    d.line([(1350, 1110), (1350, 1207), (1090, 1207)], fill=BLUE, width=4)
    arrow(d, [(1110, 1207), (1090, 1207)], color=BLUE, width=4, head=15)
    # 注释
    box(d, (80, 1710, 1520, 1870), "线程与并发说明",
        "Web/HTTPS 请求线程经 Controller 操作执行器、场景、语音和阈值；IotClient 接收线程只解析入站帧；\n规则 tick 线程定期评估 60 s 无人关灯。共享状态由锁保护，SQLite 保存采样与事件，重启后可恢复设置。",
        fill=GRAY_FILL, outline=GRAY_LINE, title_size=24, sub_size=20)
    save(img, "fig4-2-main-flow.png")


# ----------------------------------------------------------------------
# 图 4-3  自动照明流程
# ----------------------------------------------------------------------
def fig4_3():
    W, H = 1600, 1520
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    cx = 800
    start_end(d, cx, 30, "收到光照/人体数据或 tick", w=520, h=64)
    vdown(d, cx, 94, 130)
    diamond(d, cx, 190, 460, 120, "数据新鲜？", size=25)
    arrow(d, [(cx + 230, 190), (1250, 190)], color=LINE, width=4, head=15)
    text(d, (1010, 168), "否", size=21, fill=MUTED)
    box(d, (1250, 155, 1520, 225), "返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=25)
    vdown(d, cx, 250, 290, "是")
    diamond(d, cx, 350, 500, 120, "自动照明开启？", size=25)
    arrow(d, [(cx + 250, 350), (1250, 350)], color=LINE, width=4, head=15)
    text(d, (1010, 328), "否", size=21, fill=MUTED)
    box(d, (1250, 315, 1520, 385), "返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=25)
    vdown(d, cx, 410, 450, "是")
    diamond(d, cx, 510, 400, 120, "灯已开？", size=25)

    # 左侧：灯未开
    arrow(d, [(cx - 200, 510), (390, 510), (390, 600)], color=GREEN, width=4, head=15)
    text(d, (420, 486), "否（未开）", size=21, fill=GREEN)
    diamond(d, 390, 660, 520, 125, "有人且光照 < 800？", size=24)
    arrow(d, [(390 + 260, 660), (690, 660)], color=GREEN, width=4, head=15)
    text(d, (560, 638), "否", size=21, fill=MUTED)
    box(d, (690, 625, 870, 695), "返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=25)
    vdown(d, 390, 722, 760, "是")
    pbox(d, 390, 765, "开暖白灯 [255,204,128]\nlight_on=true, last_seen=now", w=600, h=100,
         fill=GREEN_FILL, outline=GREEN_LINE, size=23)
    vdown(d, 390, 865, 905)
    box(d, (230, 910, 550, 980), "返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=25)

    # 右侧：灯已开
    arrow(d, [(cx + 200, 510), (1150, 510), (1150, 600)], color=BLUE, width=4, head=15)
    text(d, (1000, 486), "是（已开）", size=21, fill=BLUE)
    diamond(d, 1150, 660, 440, 125, "光照 > 1000？", size=25)
    arrow(d, [(1150 + 220, 660), (1400, 660)], color=BLUE, width=4, head=15)
    text(d, (1290, 638), "是", size=21, fill=BLUE)
    box(d, (1400, 610, 1560, 710), "关灯\nlight_on=false\nlast_seen=null", "", fill=BLUE_FILL, outline=BLUE_LINE, title_size=19)
    vdown(d, 1150, 722, 760, "否")
    diamond(d, 1150, 830, 540, 135, "无人且距 last_seen\n≥ 60 s？", size=23)
    arrow(d, [(1150 + 270, 830), (1430, 830)], color=BLUE, width=4, head=15)
    text(d, (1300, 808), "是", size=21, fill=BLUE)
    box(d, (1430, 745, 1580, 915), "关灯\nlight_on=false\nlast_seen=null", "", fill=BLUE_FILL, outline=BLUE_LINE, title_size=19)
    vdown(d, 1150, 898, 940, "否")
    pbox(d, 1150, 945, "human=1 时更新 last_seen=now\n否则保持旧值", w=520, h=95, fill=BLUE_FILL, outline=BLUE_LINE, size=22)
    vdown(d, 1150, 1040, 1090)
    box(d, (1000, 1090, 1300, 1160), "返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=25)

    # 备注
    box(d, (100, 1235, 1500, 1460), "手动控制与场景语义（AppController / RuleEngine）",
        "手动开灯或选择颜色 → 立即关闭自动照明（auto_lighting=false），之后由用户接管；\n"
        "手动关灯或点击“自动照明/开” → 重新启用自动照明；场景“回家”开启自动照明，“离家/手动”关闭自动照明；\n"
        "开灯阈值 800、关灯阈值 1000、无人延时 60 s 均可在页面阈值区修改；数据超过 30 s 未更新时不参与判断。",
        fill=GRAY_FILL, outline=GRAY_LINE, title_size=25, sub_size=21)
    save(img, "fig4-3-auto-lighting-flow.png")


# ----------------------------------------------------------------------
# 图 4-4  烟雾报警流程
# ----------------------------------------------------------------------
def fig4_4():
    W, H = 1600, 1550
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    cx = 760
    start_end(d, cx, 30, "收到 s10Smog 0x000A 数据", w=520, h=64)
    vdown(d, cx, 94, 130)
    diamond(d, cx, 200, 500, 130, "数据超过 30 s 未更新？", size=24)
    arrow(d, [(cx + 250, 200), (1170, 200)], color=LINE, width=4, head=15)
    text(d, (1010, 178), "是", size=21, fill=MUTED)
    box(d, (1170, 160, 1520, 240), "冻结报警状态\n不判定安全", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=23)
    vdown(d, cx, 265, 305, "否")
    diamond(d, cx, 380, 420, 130, "raw > 200？", size=25)
    arrow(d, [(cx + 210, 380), (1130, 380)], color=ORANGE, width=4, head=15)
    text(d, (1000, 358), "是", size=21, fill=ORANGE)
    box(d, (1130, 335, 1520, 425), "above_count++\nbelow_count = 0", "", fill=ORANGE_FILL, outline=ORANGE_LINE, title_size=22)
    vdown(d, cx, 445, 485, "否")
    diamond(d, cx, 560, 420, 130, "raw < 100？", size=25)
    arrow(d, [(cx + 210, 560), (1130, 560)], color=GREEN, width=4, head=15)
    text(d, (1000, 538), "是", size=21, fill=GREEN)
    box(d, (1130, 515, 1520, 605), "below_count++\nabove_count = 0", "", fill=GREEN_FILL, outline=GREEN_LINE, title_size=22)
    vdown(d, cx, 625, 665, "否")
    pbox(d, cx, 670, "above_count = 0，below_count = 0\n（回差区间 100～200 内不计数）", h=90, size=22)
    # 汇总
    d.line([(cx, 760), (cx, 785), (760, 785)], fill=LINE, width=4)
    d.line([(1325, 425), (1325, 785), (cx, 785)], fill=LINE, width=4)
    d.line([(1325, 605), (1325, 785)], fill=LINE, width=4)
    arrow(d, [(cx, 785), (cx, 815)], color=LINE, width=4, head=15)
    diamond(d, cx, 885, 430, 130, "当前未报警？", size=25)
    arrow(d, [(cx - 215, 885), (360, 885), (360, 990)], color=GREEN, width=4, head=15)
    text(d, (420, 862), "是", size=21, fill=GREEN)
    diamond(d, 360, 1050, 480, 130, "above_count ≥ 3？", size=24)
    vdown(d, 360, 1115, 1150, "是")
    pbox(d, 360, 1155, "置报警 active=true\n蜂鸣器 on；风扇 on（联动）", w=560, h=95, fill=ORANGE_FILL, outline=ORANGE_LINE, size=22)
    arrow(d, [(360 - 240, 1050), (80, 1050), (80, 1240)], color=LINE, width=4, head=15)
    text(d, (130, 1028), "否", size=21, fill=MUTED)
    box(d, (30, 1240, 280, 1310), "保持正常\n返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=21)
    # 已报警
    arrow(d, [(cx + 215, 885), (1180, 885), (1180, 990)], color=BLUE, width=4, head=15)
    text(d, (1010, 862), "否（已报警）", size=21, fill=BLUE)
    diamond(d, 1180, 1050, 480, 130, "below_count ≥ 3？", size=24)
    vdown(d, 1180, 1115, 1150, "是")
    pbox(d, 1180, 1155, "清除报警 active=false\n蜂鸣器 off；风扇 off", w=560, h=95, fill=BLUE_FILL, outline=BLUE_LINE, size=22)
    arrow(d, [(1180 + 240, 1050), (1540, 1050), (1540, 1240)], color=LINE, width=4, head=15)
    text(d, (1410, 1028), "否", size=21, fill=MUTED)
    box(d, (1400, 1240, 1570, 1310), "保持报警\n返回", "", fill=GRAY_FILL, outline=GRAY_LINE, title_size=21)
    box(d, (40, 1345, 1560, 1500), "补充规则（与代码一致）",
        "消音 acknowledge_alarm()：仅关闭蜂鸣器，alarm_active 与风扇保持到条件解除；\n"
        "阈值 200、回差 100、去抖 3 次均可配置；报警期间再次收到超过阈值样本不会重复触发蜂鸣器；\n"
        "数据过期时冻结当前状态，不自动清除报警，也不自动判定安全。",
        fill=GRAY_FILL, outline=GRAY_LINE, title_size=25, sub_size=21)
    save(img, "fig4-4-smoke-alarm-flow.png")


# ----------------------------------------------------------------------
# 图 6-1  烟雾响应曲线
# ----------------------------------------------------------------------
def fig6_1():
    csv_path = ROOT.parent / "docs" / "test_data" / "smoke_alcohol_2026-12-17.csv"
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8-sig")))
    pts = []
    base = datetime.strptime("2026-12-17 14:18:25", "%Y-%m-%d %H:%M:%S")
    for r in rows:
        t = datetime.strptime("2026-12-17 " + r["time_cst"], "%Y-%m-%d %H:%M:%S")
        pts.append(((t - base).total_seconds() / 60.0, int(r["raw_000A"]), r["phase"]))
    W, H = 1840, 1000
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    left, right, top, bottom = 150, 1780, 80, 860
    xmax = 4.5
    ymax = 700
    def X(x): return left + (right - left) * x / xmax
    def Y(y): return bottom - (bottom - top) * y / ymax
    # 区域背景
    d.rectangle((X(0), top, X(0.4), bottom), fill="#F1FBF5")
    d.rectangle((X(0.4), top, X(3.0), bottom), fill="#FFF7E8")
    d.rectangle((X(3.0), top, X(4.4), bottom), fill="#F1F7FF")
    # 网格/刻度
    for yv in range(0, 701, 100):
        d.line([(left, Y(yv)), (right, Y(yv))], fill="#E5E7EB", width=1)
        text(d, (left - 22, Y(yv)), str(yv), size=22, fill=MUTED, anchor="rm")
    for xv in range(0, 5):
        d.line([(X(xv), top), (X(xv), bottom)], fill="#E5E7EB", width=1)
        text(d, (X(xv), bottom + 28), "14:%02d" % (18 + xv), size=22, fill=MUTED, anchor="mm")
    # 阈值线、基线范围
    d.line([(left, Y(200)), (right, Y(200))], fill="#DC2626", width=3)
    # dash effect
    for x in range(left, right, 28):
        d.rectangle((x, Y(200) - 2, min(x + 14, right), Y(200) + 2), fill=WHITE)
    text(d, (right - 10, Y(200) - 24), "报警阈值 200", size=22, fill="#DC2626", anchor="rm")
    text(d, (X(0.2), Y(630)), "基线 4–6", size=22, fill="#047857", anchor="mm")
    # 曲线
    xy = [(X(x), Y(y)) for x, y, _ in pts]
    d.line(xy, fill="#1D4ED8", width=4, joint="curve")
    for (x, y) in xy:
        d.ellipse((x - 1.6, y - 1.6, x + 1.6, y + 1.6), fill="#1D4ED8")
    # 峰值标注
    peak = max(pts, key=lambda p: p[1])
    px, py = X(peak[0]), Y(peak[1])
    d.ellipse((px - 9, py - 9, px + 9, py + 9), outline="#B45309", width=3)
    d.line([(px, py - 12), (px + 50, py - 110), (px + 250, py - 110)], fill="#B45309", width=2)
    box(d, (px + 250, py - 160, px + 520, py - 70), "峰值 621\n14:20:56 / 14:20:59", "", fill="#FFF7E8", outline="#F0C27A", title_size=22)
    # 区域标注
    text(d, (X(0.2), top + 28), "基线", size=24, bold=True, fill="#047857")
    text(d, (X(1.6), top + 28), "酒精湿巾响应", size=24, bold=True, fill="#B45309")
    text(d, (X(3.7), top + 28), "移除后恢复", size=24, bold=True, fill="#1D4ED8")
    # 坐标轴标签
    text(d, ((left + right) / 2, bottom + 68), "时间（2026-12-17，北京时间）", size=24, fill=INK)
    # 转置 y 轴标签
    ylab = Image.new("RGBA", (500, 50), (255, 255, 255, 0))
    yd = ImageDraw.Draw(ylab)
    text(yd, (250, 25), "0x000A 原始 ADC 值（raw）", size=24, fill=INK)
    ylab = ylab.rotate(90, expand=True)
    img.paste(ylab, (25, top + 250), ylab)
    d.rectangle((left, top, right, bottom), outline=INK, width=2)
    img.save(FIG / "fig6-1-smoke-response.png", dpi=(300, 300))
    print("saved", "fig6-1-smoke-response.png", img.size)


if __name__ == "__main__":
    fig2_1()
    fig3_1()
    fig4_1()
    fig4_2()
    fig4_3()
    fig4_4()
    fig6_1()
