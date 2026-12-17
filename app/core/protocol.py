# -*- coding: utf-8 -*-
"""8899 协议编解码（纯标准库，兼容 Python 3.7）。

帧格式：AA LEN TYPE SEQ B4..Bn CHECKSUM
- LEN：整帧字节数（含帧头/长度/类型/序号/业务数据/校验）
- CHECKSUM：除校验字节外所有字节累加和低 8 位

现场实测依据（2026-12-17）：
- 无线传感 0x02，采集命令 0x05，控制命令 0x0F；
- 控制帧：AA LEN 02 SEQ 0F PROTO SID_H SID_L IDX VLEN VALUE... SUM；
- 语音帧：AA 07 A0 SEQ B4 B5 SUM；B4=01 打开/关闭（B5=01/00），
  B4=02 应答（B5=01），B4=03 识别结果（B5=结果码）；
- 语音识别结果帧实际是 AA 07 A0 01 03 <code> <sum>（B3=01）。
"""

from typing import List, Optional, Tuple

HEADER = 0xAA
MIN_FRAME_LEN = 7
MAX_FRAME_LEN = 64

FT_SWITCH = 0x01
FT_WIRELESS = 0x02
FT_RFID = 0x03
FT_NBIOT = 0x04
FT_SERIAL_CONFIG = 0x05
FT_VOICE = 0xA0

CMD_SWITCH_MODULE = 0x01
CMD_SWITCH_ACK = 0x02
CMD_ROUTE_INFO = 0x03
CMD_SENSOR_UPLOAD = 0x05
CMD_CONTROL = 0x0F
CMD_CONTROL_ACK = 0x10

PROTO_ZIGBEE = 0x01
PROTO_WIFI = 0x02
PROTO_BLE = 0x03
PROTO_LORA = 0x04

PROTO_NAMES = {
    0x01: "ZigBee",
    0x02: "WiFi",
    0x03: "BLE",
    0x04: "LoRa",
    0x05: "NRF24",
    0x06: "433",
    0x07: "6LoWPAN",
}

VOICE_RESULT_NAMES = {
    0x01: "窗帘开",
    0x02: "窗帘关",
    0x03: "风扇开",
    0x04: "风扇关",
    0x05: "开报警",
    0x06: "关报警",
    0x07: "灯打开",
    0x08: "灯关闭",
    0x09: "红灯亮",
    0x0A: "绿灯亮",
    0x0B: "蓝灯亮",
    0x0C: "黄灯亮",
}


class ProtocolError(ValueError):
    """协议解析错误。"""


def hexstr(data):
    """Python 3.7 兼容的十六进制显示。"""
    return " ".join("%02X" % (b & 0xFF) for b in data)


def checksum(data):
    return sum(bytearray(data)) & 0xFF


class Frame(object):
    """一帧已通过长度与校验检查的 8899 数据。"""

    __slots__ = ("raw", "length", "frame_type", "seq", "payload", "checksum")

    def __init__(self, raw):
        raw = bytes(raw)
        if len(raw) < MIN_FRAME_LEN:
            raise ProtocolError("frame too short")
        if raw[0] != HEADER:
            raise ProtocolError("bad header")
        if raw[1] != len(raw):
            raise ProtocolError("length mismatch")
        if (sum(bytearray(raw[:-1])) & 0xFF) != raw[-1]:
            raise ProtocolError("bad checksum")
        self.raw = raw
        self.length = raw[1]
        self.frame_type = raw[2]
        self.seq = raw[3]
        self.payload = raw[4:-1]
        self.checksum = raw[-1]

    @property
    def command(self):
        return self.payload[0] if self.payload else None

    def is_control_ack(self):
        return self.frame_type == FT_WIRELESS and self.command == CMD_CONTROL_ACK

    def __repr__(self):
        return "Frame(type=0x%02X, seq=0x%02X, payload=%s)" % (
            self.frame_type, self.seq, hexstr(self.payload))


def build_frame(frame_type, seq, payload):
    """按 8899 格式组帧；payload 为 B4 起（不含校验）。"""
    payload = bytes(bytearray(payload))
    length = 5 + len(payload)
    if length > 255:
        raise ProtocolError("payload too long")
    body = bytes(bytearray([HEADER, length, frame_type & 0xFF, seq & 0xFF])) + payload
    return body + bytes(bytearray([checksum(body)]))


def build_switch_frame(module, seq=1):
    """串口切换：AA 07 01 SEQ 01 MODULE SUM。module 1=无线，3=语音。"""
    return build_frame(FT_SWITCH, seq, bytes(bytearray([CMD_SWITCH_MODULE, module & 0xFF])))


def build_control_frame(protocol, sensor_id, index, value, seq=1):
    """控制执行器：AA LEN 02 SEQ 0F PROTO SID_H SID_L IDX VLEN VALUE... SUM。"""
    value = bytes(bytearray(value))
    if len(value) > 32:
        raise ProtocolError("value too long")
    payload = bytes(bytearray([
        CMD_CONTROL,
        protocol & 0xFF,
        (sensor_id >> 8) & 0xFF,
        sensor_id & 0xFF,
        index & 0xFF,
        len(value) & 0xFF,
    ])) + value
    return build_frame(FT_WIRELESS, seq, payload)


def build_voice_frame(seq=0, value=1, command=0x01):
    """语音模块 7 字节命令；打开=AA 07 A0 00 01 01 53，关闭=...00 52。"""
    return build_frame(FT_VOICE, seq, bytes(bytearray([command & 0xFF, value & 0xFF])))


class FrameStream(object):
    """流式拆帧，处理粘包/半包/坏帧重同步。"""

    def __init__(self, max_len=MAX_FRAME_LEN):
        self._buf = bytearray()
        self._max_len = max_len

    def feed(self, data):
        self._buf.extend(bytearray(data))
        frames = []
        while True:
            # 丢弃帧头前的无效字节
            start = self._buf.find(HEADER)
            if start < 0:
                # 保留最后一个字节（可能是半包帧头）
                self._buf = bytearray()
                break
            if start > 0:
                del self._buf[:start]
            if len(self._buf) < 2:
                break
            length = self._buf[1]
            if length < MIN_FRAME_LEN or length > self._max_len:
                del self._buf[0]
                continue
            if len(self._buf) < length:
                break
            raw = bytes(self._buf[:length])
            try:
                frames.append(Frame(raw))
            except ProtocolError:
                del self._buf[0]
                continue
            del self._buf[:length]
        return frames

    def pending(self):
        return bytes(self._buf)


def parse_frame(raw):
    return Frame(raw)


def parse_sensor_frame(frame):
    """解析 0x02/0x05 采集上传帧；非采集帧返回 None。"""
    if isinstance(frame, Frame):
        raw = frame.raw
    else:
        raw = bytes(frame)
    if len(raw) < 12 or raw[2] != FT_WIRELESS or raw[4] != CMD_SENSOR_UPLOAD:
        return None
    return {
        "protocol": raw[5],
        "sensor_id": (raw[6] << 8) | raw[7],
        "index": raw[8],
        "value_type": raw[9],
        "data": raw[10:-1],
        "raw": raw,
    }


def parse_control_frame(frame):
    """解析 0x02/0x0F 控制帧（模拟器/测试用）。"""
    if isinstance(frame, Frame):
        raw = frame.raw
    else:
        raw = bytes(frame)
    if len(raw) < 12 or raw[2] != FT_WIRELESS or raw[4] != CMD_CONTROL:
        return None
    vlen = raw[9]
    data = raw[10:-1]
    if len(data) != vlen:
        return None
    return {
        "protocol": raw[5],
        "sensor_id": (raw[6] << 8) | raw[7],
        "index": raw[8],
        "vlen": vlen,
        "data": data,
        "raw": raw,
    }


def parse_voice_frame(frame):
    """解析语音帧；返回 {'command': B4, 'value': B5, 'kind': ...} 或 None。"""
    if isinstance(frame, Frame):
        raw = frame.raw
    else:
        raw = bytes(frame)
    if len(raw) < 7 or raw[2] != FT_VOICE:
        return None
    b4 = raw[4]
    b5 = raw[5]
    if b4 == 0x01:
        kind = "open_command" if b5 else "close_command"
    elif b4 == 0x02:
        kind = "open_ack" if b5 else "close_ack"
    elif b4 == 0x03:
        kind = "result"
    else:
        kind = "unknown"
    return {"command": b4, "value": b5, "kind": kind, "raw": raw}


def _u16(data, offset=0):
    return (data[offset] << 8) | data[offset + 1]


def _u32(data, offset=0):
    return ((data[offset] << 24) | (data[offset + 1] << 16) |
            (data[offset + 2] << 8) | data[offset + 3])


def decode_sensor(sensor_id, data, value_type=None):
    """按现场实测格式解码传感器数据。

    返回 dict 包含至少 raw_hex；已知 ID 增加 role、数值字段与显示文本。
    不把未标定的 ADC/距离换算声称为精确物理量。
    """
    data = bytes(bytearray(data))
    out = {"sensor_id": sensor_id, "raw_hex": hexstr(data), "data_len": len(data)}
    if value_type is not None:
        out["value_type"] = value_type

    if sensor_id == 0x0106:
        if len(data) < 3:
            out["error"] = "0106 需要 3 字节"
            out["unknown"] = True
            return out
        out["role"] = "light_human"
        out["light_raw"] = _u16(data, 0)
        out["human"] = 1 if data[2] else 0
        out["light"] = out["light_raw"]
        return out

    if sensor_id == 0x0002:
        if len(data) < 4:
            out["error"] = "0002 需要 4 字节"
            out["unknown"] = True
            return out
        t_raw = _u16(data, 0)
        h_raw = _u16(data, 2)
        out["role"] = "temperature_humidity"
        out["temperature_raw"] = t_raw
        out["humidity_raw"] = h_raw
        # 2026-12-17 实测：原始值 1700 在节点屏显示 17°C，按 /100 解析
        out["temperature"] = round(t_raw / 100.0, 2)
        out["humidity"] = round(h_raw / 100.0, 2)
        return out

    if sensor_id == 0x0004:
        if len(data) < 4:
            out["error"] = "0004 需要 4 字节"
            out["unknown"] = True
            return out
        raw = _u32(data, 0)
        out["role"] = "ultrasonic"
        out["distance_raw"] = raw
        # 实测不是 IEEE float；raw/256 与 2~94 的测试距离吻合，但未用标尺标定
        out["distance_cm"] = round(raw / 256.0, 2)
        out["distance_unit"] = "cm(近似,未标定)"
        return out

    if sensor_id == 0x000A:
        if len(data) < 2:
            out["error"] = "000A 需要 2 字节"
            out["unknown"] = True
            return out
        out["role"] = "smoke"
        out["smoke_raw"] = _u16(data, 0)
        out["value"] = out["smoke_raw"]
        out["unit"] = "ADC"
        return out

    if sensor_id in (0x0001,):
        if len(data) >= 2:
            out["role"] = "light"
            out["light_raw"] = _u16(data, 0)
            out["light"] = out["light_raw"]
            return out
        out["error"] = "0001 需要 2 字节"
        out["unknown"] = True
        return out

    if sensor_id == 0x0006:
        out["role"] = "human"
        out["human"] = 1 if data and data[0] else 0
        return out

    if sensor_id == 0x00A1:
        out["role"] = "buzzer"
        out["buzzer_raw"] = data[0] if data else 0
        out["on"] = 1 if out["buzzer_raw"] else 0
        out["confirmed"] = True
        return out

    if sensor_id == 0x00A6:
        out["role"] = "fan"
        out["fan_raw"] = data[0] if data else 0
        out["on"] = 1 if out["fan_raw"] else 0
        return out

    if sensor_id == 0x00A2:
        # 状态帧高字节 00，低字节 BCD；控制帧 VLEN=1 BCD
        val = data[-1] if data else 0
        hi, lo = (val >> 4) & 0x0F, val & 0x0F
        bcd_ok = hi <= 9 and lo <= 9
        out["role"] = "seven_segment"
        out["seg_raw"] = hexstr(data)
        out["seg_value"] = (hi * 10 + lo) if bcd_ok else None
        out["display"] = ("%d%d" % (hi, lo)) if bcd_ok else None
        out["confirmed"] = True
        return out

    if sensor_id == 0xA5A8:
        # RGB 状态：vt=0x31，4B：R G B + 保留
        if len(data) >= 3:
            out["role"] = "rgb_light"
            out["rgb"] = [data[0], data[1], data[2]]
            out["on"] = 1 if (data[0] or data[1] or data[2]) else 0
            out["extra"] = data[3] if len(data) >= 4 else None
            out["confirmed"] = True
            return out
        out["error"] = "A5A8 需要至少 3 字节"
        out["unknown"] = True
        return out

    if sensor_id == 0xA9A6:
        # 12.17 观察到随风扇控制出现 00/40 变化，但语义未确认；只保留原始值
        out["role"] = "unknown_a9a6"
        out["a9a6_raw"] = _u16(data, 0) if len(data) >= 2 else (data[0] if data else 0)
        out["note"] = "未知帧，语义待确认，不参与规则"
        return out

    out["unknown"] = True
    out["raw_u16"] = _u16(data, 0) if len(data) >= 2 else None
    out["raw_u32"] = _u32(data, 0) if len(data) >= 4 else None
    return out


def bcd_encode(value):
    """0..99 -> 1 字节 BCD。"""
    value = int(value)
    if value < 0 or value > 99:
        raise ValueError("BCD value must be 0..99")
    return ((value // 10) << 4) | (value % 10)


def bcd_decode(byte):
    hi, lo = (byte >> 4) & 0x0F, byte & 0x0F
    if hi > 9 or lo > 9:
        return None
    return hi * 10 + lo


def make_sensor_payload(protocol, sensor_id, index, value_type, data):
    """构造 0x02/0x05 采集帧的 B4 起 payload（模拟器/测试用）。"""
    data = bytes(bytearray(data))
    return bytes(bytearray([
        CMD_SENSOR_UPLOAD,
        protocol & 0xFF,
        (sensor_id >> 8) & 0xFF,
        sensor_id & 0xFF,
        index & 0xFF,
        value_type & 0xFF,
    ])) + data


def make_sensor_frame(protocol, sensor_id, index, value_type, data, seq=0):
    return build_frame(FT_WIRELESS, seq, make_sensor_payload(
        protocol, sensor_id, index, value_type, data))
