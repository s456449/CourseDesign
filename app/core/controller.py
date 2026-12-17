# -*- coding: utf-8 -*-
"""应用控制器：收发帧、状态、规则引擎、语音与事件流的协调层。"""

import collections
import copy
import re
import threading
import time

from app.core import protocol
from app.core.iot_client import IotClient, NotConnected
from app.core.rule_engine import RuleEngine
from app.core.state import StateStore


class AppController(object):
    def __init__(self, settings, devices, client=None, clock=None,
                 auto_start_client=True):
        self.settings = copy.deepcopy(settings)
        self.devices = copy.deepcopy(devices)
        self.clock = clock or time.time
        self._lock = threading.RLock()
        self.state = StateStore()
        self.engine = RuleEngine(self.settings, now=self.clock())
        self._client = client
        self._owns_client = client is None
        self._running = False
        self._tick_thread = None
        self._last_conn = None

        self._events = collections.deque(maxlen=400)
        self._event_id = 0
        self._event_cond = threading.Condition()
        self.event_sink = None
        self._unknown_events = collections.deque(maxlen=50)

        self._alert_seq = 0
        self._dismissed_alert_seq = 0
        self._last_alarm_active = bool(self.engine.alarm_active)

        voice = self.settings.get("voice", {})
        self._voice_timeout = float(voice.get("timeout_seconds", 15))
        self._voice_stop_on_result = bool(voice.get("stop_on_result", True))
        self._voice_module = int(voice.get("module", 3))
        self._switch_wait = float(
            self.settings.get("iot", {}).get("switch_wait_seconds", 0.3))
        self._route = 1
        self._voice_active = False
        self._voice_started_ts = None
        self._voice_stop_sent = False
        self._voice_codes = collections.deque(maxlen=20)

        # 蜂鸣器 0.5s 响 / 0.5s 停循环：逻辑状态由 _buzzer_desired 表示，
        # 物理引脚由后台线程按 _buzzer_half_period 翻转。
        self._buzzer_desired = False
        self._buzzer_phase_on = False
        self._buzzer_stop = None
        self._buzzer_thread = None
        self._buzzer_half_period = 0.5

        if client is None:
            iot = self.settings.get("iot", {})
            self._client = IotClient(
                host=iot.get("host", "127.0.0.1"),
                port=iot.get("port", 8899),
                on_packet=self.handle_packet,
                reconnect_interval=iot.get("reconnect_seconds", 2.0))
        else:
            self._client.on_packet = self.handle_packet
        self._client_auto_start = auto_start_client

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            if self._client_auto_start:
                self._client.start()
            self._tick_thread = threading.Thread(
                target=self._tick_loop, name="controller-tick")
            self._tick_thread.daemon = True
            self._tick_thread.start()
            self._emit("connection", {"connected": False, "message": "正在连接 8899"})

    def stop(self, timeout=2.0):
        self._running = False
        with self._lock:
            self._buzzer_desired = False
            if self._buzzer_stop is not None:
                self._buzzer_stop.set()
            try:
                self._send_buzzer_level(False)
            except Exception:
                pass
        if self._tick_thread is not None and self._tick_thread is not threading.current_thread():
            self._tick_thread.join(timeout)
        self._tick_thread = None
        if self._client_auto_start:
            self._client.stop(timeout)

    def _tick_loop(self):
        tick_seconds = float(self.settings.get("runtime", {}).get("tick_seconds", 1.0))
        while self._running:
            try:
                self.tick()
            except Exception as exc:
                self._emit("error", {"message": "tick: %s" % exc})
            time.sleep(max(0.1, tick_seconds))

    # ------------------------------------------------------------------
    # 内部：连接 / 事件
    # ------------------------------------------------------------------
    def _emit(self, kind, data):
        with self._event_cond:
            self._event_id += 1
            event = {"id": self._event_id, "ts": self.clock(), "type": kind,
                     "data": copy.deepcopy(data)}
            self._events.append(event)
            self._event_cond.notify_all()
        sink = self.event_sink
        if sink is not None:
            try:
                sink(kind, event)
            except Exception:
                pass
        return event

    def events_since(self, since_id, timeout=20.0):
        since_id = int(since_id)
        deadline = time.time() + max(0.0, timeout)
        with self._event_cond:
            while True:
                events = [e for e in self._events if e["id"] > since_id]
                if events:
                    return events, self._event_id
                remaining = deadline - time.time()
                if remaining <= 0:
                    return [], self._event_id
                self._event_cond.wait(min(remaining, 1.0))

    def _refresh_connection(self):
        status = self._client.status()
        conn = {
            "connected": bool(status.get("connected")),
            "last_error": status.get("last_error") or "",
        }
        if conn != self._last_conn:
            previous = self._last_conn
            self._last_conn = conn
            self.state.set_connection(
                connected=conn["connected"],
                error=conn["last_error"],
                reconnecting=bool(conn["connected"] and previous and not previous["connected"]))
            if previous is not None or conn["connected"]:
                self._emit("connection", {
                    "connected": conn["connected"],
                    "message": "8899 已连接" if conn["connected"]
                    else ("8899 未连接: %s" % conn["last_error"] if conn["last_error"] else "8899 未连接"),
                })
        return status

    def _connection_snapshot(self):
        status = self._refresh_connection()
        snap = self.state.connection_snapshot()
        snap["tx_frames"] = status.get("tx_frames", 0)
        snap["rx_bytes"] = status.get("rx_bytes", 0)
        snap["packets_total"] = status.get("packets_total", 0)
        snap["last_rx_ts"] = status.get("last_rx_ts")
        snap["host"] = status.get("host")
        snap["port"] = status.get("port")
        return snap

    # ------------------------------------------------------------------
    # 收帧
    # ------------------------------------------------------------------
    def handle_packet(self, frame):
        with self._lock:
            now = self.clock()
            try:
                self.state.set_connection(connected=True, frame=True, now=now)
                if frame.frame_type == protocol.FT_VOICE:
                    self._handle_voice_frame(frame, now)
                    return
                if frame.frame_type == protocol.FT_WIRELESS:
                    if frame.command == protocol.CMD_CONTROL_ACK:
                        self._emit("ack", {"raw": protocol.hexstr(frame.raw)})
                        return
                    parsed = protocol.parse_sensor_frame(frame)
                    if parsed is None:
                        self._emit("frame", {"raw": protocol.hexstr(frame.raw)})
                        return
                    self._handle_sensor(parsed, now)
                    return
                if frame.frame_type == protocol.FT_SWITCH and frame.command == protocol.CMD_SWITCH_ACK:
                    self._emit("switch", {"raw": protocol.hexstr(frame.raw)})
                    return
                self._emit("frame", {"raw": protocol.hexstr(frame.raw)})
            except Exception as exc:
                self._emit("error", {"message": "handle_packet: %s" % exc})
                return

    def _handle_sensor(self, parsed, now):
        decoded = protocol.decode_sensor(
            parsed["sensor_id"], parsed["data"], parsed["value_type"])
        role = decoded.get("role")
        if role == "unknown_a9a6" or decoded.get("unknown"):
            self._unknown_events.append({
                "ts": now,
                "raw": protocol.hexstr(parsed["raw"]),
                "decoded": decoded,
            })
            if role:
                self.state.update_sensor(role, decoded, now=now)
            self._emit("sensor", {"role": role or "unknown", "decoded": decoded,
                                  "raw": protocol.hexstr(parsed["raw"])})
            return
        if role in ("buzzer", "fan", "seven_segment", "rgb_light"):
            self._handle_actuator_state(role, decoded, now)
            return
        if role:
            self.state.update_sensor(role, decoded, now=now)
            self._emit("sensor", {"role": role, "decoded": decoded})
            before = self.engine.alarm_active
            commands = self.engine.on_sensor(role, decoded, now=now)
            self._dispatch(commands, now, source="auto")
            self._after_engine(now, before)
        else:
            self._emit("sensor", {"role": "unknown", "decoded": decoded,
                                  "raw": protocol.hexstr(parsed["raw"])})

    def _handle_actuator_state(self, role, decoded, now):
        if role == "rgb_light":
            self.state.update_actuator_state(
                role, on=decoded.get("on"), rgb=decoded.get("rgb"),
                value=decoded.get("extra"), confirmed=True, now=now)
            self.engine.sync_actuator(role, rgb=decoded.get("rgb"), now=now)
        elif role == "seven_segment":
            self.state.update_actuator_state(
                role, display=decoded.get("display"),
                value=decoded.get("seg_value"), confirmed=True, now=now)
        elif role == "fan":
            self.state.update_actuator_state(
                role, on=bool(decoded.get("on")), value=decoded.get("buzzer_raw",
                                                                    decoded.get("fan_raw")),
                confirmed=True, now=now)
            self.engine.sync_actuator(role, on=bool(decoded.get("on")), now=now)
        elif role == "buzzer":
            physical_on = bool(decoded.get("on"))
            # 循环鸣响时，模块每 0.5s 上报的 on/off 是物理相位，不能覆盖
            # 用户看到的“响铃模式”逻辑状态；只有非循环时以反馈为准。
            logical_on = True if self._buzzer_desired else physical_on
            self.state.update_actuator_state(
                role, on=logical_on, value=decoded.get("buzzer_raw"),
                confirmed=True, now=now)
            if not self._buzzer_desired:
                self.engine.sync_actuator(role, on=physical_on, now=now)
        self._emit("actuator", {"role": role, "state": {
            "on": decoded.get("on"),
            "rgb": decoded.get("rgb"),
            "display": decoded.get("display"),
            "value": decoded.get("value"),
        }})

    # ------------------------------------------------------------------
    # 语音
    # ------------------------------------------------------------------
    def _voice_state(self, **kwargs):
        self.state.set_voice(now=kwargs.pop("now", None), **kwargs)

    def start_voice(self, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            if not self._client.connected:
                raise NotConnected("8899 未连接，无法启动语音")
            if self._voice_active and self._voice_started_ts and \
                    (now - self._voice_started_ts) < self._voice_timeout:
                return {"already_active": True, "started_at": self._voice_started_ts,
                        "timeout": self._voice_timeout}
            self._switch_route(self._voice_module)
            self._client.send_voice(1)
            self._voice_active = True
            self._voice_started_ts = now
            self._voice_stop_sent = False
            self._voice_codes.clear()
            self.state.set_voice(active=True, message="正在聆听，请说出指令…",
                                 started=True, now=now)
            self._emit("voice", {"state": "listening", "message": "正在聆听"})
            return {"already_active": False, "started_at": now,
                    "timeout": self._voice_timeout}

    def stop_voice(self, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            if not self._client.connected:
                raise NotConnected("8899 未连接")
            self._send_voice_close()
            self._voice_active = False
            self.state.set_voice(active=False, message="已关闭语音识别",
                                 finished=True, now=now)
            self._emit("voice", {"state": "idle", "message": "已关闭语音识别"})
            return self.state.voice_snapshot()

    def _send_voice_close(self):
        if self._voice_stop_sent:
            return
        try:
            self._client.send_voice(0)
            self._voice_stop_sent = True
        except NotConnected:
            pass
        # 语音结束后把串口路由切回无线汇聚网关，恢复传感数据
        try:
            self._switch_route(1)
        except NotConnected:
            pass

    def _switch_route(self, module):
        """切换底板串口模块并等待；保持当前路由状态。"""
        module = int(module)
        if module == self._route:
            return
        self._client.send_switch(module)
        if self._switch_wait > 0:
            time.sleep(self._switch_wait)
        self._route = module

    def _handle_voice_frame(self, frame, now):
        parsed = protocol.parse_voice_frame(frame)
        if parsed is None:
            return
        kind = parsed["kind"]
        if kind == "open_ack":
            if self._voice_active:
                self.state.set_voice(active=True, message="语音模块已打开，请说出指令…",
                                     now=now)
                self._emit("voice", {"state": "listening", "message": "语音模块已打开"})
            else:
                self._emit("voice", {"state": "idle", "message": "收到语音模块打开应答"})
        elif kind == "close_ack":
            self._emit("voice", {"state": "idle", "message": "收到语音模块关闭应答"})
        elif kind == "result":
            code = parsed["value"]
            name = protocol.VOICE_RESULT_NAMES.get(code, "未知指令(0x%02X)" % code)
            self._voice_codes.append({"code": code, "name": name, "ts": now})
            self.state.set_voice(active=False, message="识别结果：%s" % name,
                                 code=code, name=name, finished=True, now=now)
            self._emit("voice", {"state": "result", "code": code, "name": name,
                                 "message": "识别结果：%s" % name})
            self._voice_active = False
            if self._voice_stop_on_result:
                self._send_voice_close()
            commands = self._voice_actions(code, now)
            if commands:
                self._dispatch(commands, now, source="voice")

    def _voice_actions(self, code, now=None):
        """把语音结果码映射为执行器命令；结果码见 Android 指导书 17.4。"""
        if code == 0x03:
            return [{"target": "fan", "action": "on", "value": None,
                     "source": "voice", "reason": "语音：风扇开"}]
        if code == 0x04:
            return [{"target": "fan", "action": "off", "value": None,
                     "source": "voice", "reason": "语音：风扇关"}]
        if code in (0x05, 0x06):
            return [{"target": "buzzer", "action": "on" if code == 0x05 else "off",
                     "value": None, "source": "voice",
                     "reason": "语音：%s" % protocol.VOICE_RESULT_NAMES.get(code, "")}]
        colors = {
            0x09: [255, 0, 0],
            0x0A: [0, 255, 0],
            0x0B: [0, 0, 255],
            0x0C: [255, 255, 0],
        }
        if code == 0x07:
            self.engine.set_auto_lighting(False, now=now)
            return [{"target": "rgb_light", "action": "on",
                     "value": list(self.engine.home_color), "source": "voice",
                     "reason": "语音：灯打开"}]
        if code == 0x08:
            self.engine.set_auto_lighting(True, now=now)
            return [{"target": "rgb_light", "action": "off", "value": None,
                     "source": "voice", "reason": "语音：灯关闭"}]
        if code in colors:
            self.engine.set_auto_lighting(False, now=now)
            return [{"target": "rgb_light", "action": "set",
                     "value": colors[code], "source": "voice",
                     "reason": "语音：%s" % protocol.VOICE_RESULT_NAMES.get(code, "")}]
        return []

    @staticmethod
    def _voice_code_from_text(text):
        """把浏览器识别出的中文短句映射为实验箱语音模块的结果码。"""
        clean = re.sub(r"[\s，。,.!！?？、；;：:\"'“”‘’]", "", str(text or ""))
        if not clean:
            return None
        if "风扇" in clean:
            if any(word in clean for word in ("关", "停", "停止")):
                return 0x04
            if any(word in clean for word in ("开", "启动")):
                return 0x03
            return None
        if "报警" in clean:
            if any(word in clean for word in ("关", "停", "停止", "取消")):
                return 0x06
            if any(word in clean for word in ("开", "启动")):
                return 0x05
            return None
        if "灯" in clean:
            for word, code in (("红", 0x09), ("绿", 0x0A), ("蓝", 0x0B), ("黄", 0x0C)):
                if word in clean:
                    return code
            if any(word in clean for word in ("关", "灭")):
                return 0x08
            if any(word in clean for word in ("开", "亮")):
                return 0x07
            return None
        return None

    def handle_voice_text(self, text, now=None):
        """处理浏览器 Web Speech API 的识别文本，复用硬件语音的指令映射。"""
        with self._lock:
            now = self.clock() if now is None else now
            code = self._voice_code_from_text(text)
            if code is None:
                message = "未识别语音指令：%s" % (str(text or "").strip()[:40] or "空")
                self.state.set_voice(active=False, message=message,
                                     finished=True, now=now)
                self._emit("voice", {"state": "error", "message": message,
                                     "source": "browser"})
                return None
            name = protocol.VOICE_RESULT_NAMES.get(code, "未知指令(0x%02X)" % code)
            self._voice_codes.append({"code": code, "name": name, "ts": now})
            self.state.set_voice(active=False, message="识别结果：%s" % name,
                                 code=code, name=name, finished=True, now=now)
            self._emit("voice", {"state": "result", "code": code, "name": name,
                                 "message": "识别结果：%s" % name,
                                 "source": "browser"})
            commands = self._voice_actions(code, now)
            if commands:
                self._dispatch(commands, now, source="voice")
            return {"code": code, "name": name}

    def _check_voice_timeout(self, now):
        if not self._voice_active or self._voice_started_ts is None:
            return
        if (now - self._voice_started_ts) < self._voice_timeout:
            return
        self._voice_active = False
        if not self._voice_stop_sent:
            self._send_voice_close()
        self.state.set_voice(active=False, message="语音识别超时",
                             finished=True, now=now)
        self._emit("voice", {"state": "timeout", "message": "语音识别超时"})

    def voice_snapshot(self):
        snap = self.state.voice_snapshot()
        snap["timeout_seconds"] = self._voice_timeout
        snap["stop_on_result"] = self._voice_stop_on_result
        snap["codes"] = list(self._voice_codes)
        snap["active"] = bool(self._voice_active)
        snap["started_at"] = self._voice_started_ts
        return snap

    # ------------------------------------------------------------------
    # 控制
    # ------------------------------------------------------------------
    def _actuator_dev(self, role):
        dev = self.devices.get("actuators", {}).get(role)
        if not dev:
            raise ValueError("未知执行器: %s" % role)
        return dev

    def _command_bytes(self, role, action, value):
        if action == "on":
            if role == "rgb_light":
                color = value if isinstance(value, (list, tuple)) and len(value) == 3 \
                    else self.engine.home_color
                return bytes(bytearray([max(0, min(255, int(x))) for x in color]))
            return bytes(bytearray([1]))
        if action == "off":
            if role == "rgb_light":
                return bytes(bytearray([0, 0, 0]))
            return bytes(bytearray([0]))
        if action == "set":
            if role == "rgb_light":
                if not (isinstance(value, (list, tuple)) and len(value) == 3):
                    raise ValueError("RGB 需要 [r,g,b]")
                return bytes(bytearray([max(0, min(255, int(x))) for x in value]))
            if role == "seven_segment":
                return bytes(bytearray([protocol.bcd_encode(value)]))
            return bytes(bytearray([1 if value else 0]))
        raise ValueError("未知动作: %s" % action)

    def _dispatch(self, commands, now, source="auto"):
        """把规则引擎命令转换成 8899 控制帧并更新状态。"""
        for cmd in commands:
            target = cmd.get("target")
            if target not in self.devices.get("actuators", {}):
                self._emit("error", {"message": "未知执行器命令: %s" % target})
                continue
            if target == "buzzer" and cmd.get("action") in ("on", "off"):
                self._handle_buzzer_command(cmd, now, source)
                continue
            dev = self.devices["actuators"][target]
            try:
                value = self._command_bytes(target, cmd["action"], cmd.get("value"))
                self._client.send_control(
                    int(dev["protocol"]), int(dev["actuator_id"], 16),
                    int(dev.get("index", 1)), value)
            except (NotConnected, ValueError, OSError) as exc:
                self._emit("error", {"message": "控制 %s 失败: %s" % (target, exc)})
                continue
            kwargs = {}
            if target == "rgb_light":
                rgb = list(bytearray(value))
                kwargs["rgb"] = rgb
                kwargs["on"] = bool(any(rgb))
                self.state.update_actuator_command(
                    target, rgb=rgb, source=source, now=now)
                self.engine.sync_actuator("rgb_light", rgb=rgb, now=now)
            else:
                on = bool(value[0]) if target != "seven_segment" else None
                if target == "seven_segment":
                    display = "%02d" % cmd["value"] if isinstance(cmd.get("value"), int) \
                        else " ".join("%02X" % b for b in bytearray(value))
                    self.state.update_actuator_command(
                        target, value=cmd.get("value"), display=display,
                        source=source, now=now)
                else:
                    self.state.update_actuator_command(
                        target, on=on, source=source, now=now)
                    self.engine.sync_actuator(target, on=on, now=now)
            self._emit("command", {
                "target": target,
                "action": cmd["action"],
                "value": list(bytearray(value)),
                "source": cmd.get("source", source),
                "reason": cmd.get("reason", ""),
            })

    def _send_buzzer_level(self, on):
        dev = self._actuator_dev("buzzer")
        self._client.send_control(
            int(dev["protocol"]), int(dev["actuator_id"], 16),
            int(dev.get("index", 1)), bytes(bytearray([1 if on else 0])))

    def _buzzer_pattern_loop(self, stop_event):
        """后台线程：以 0.5s 为半周期交替发送 00A1 的 1/0。

        注意：这里只在第一次响铃和最终停止时更新逻辑状态；中间相位
        不逐次写状态/事件，避免网页与事件日志被 0.5s 的翻转刷屏。
        """
        while not stop_event.wait(self._buzzer_half_period):
            with self._lock:
                if not self._buzzer_desired:
                    return
                next_on = not self._buzzer_phase_on
                try:
                    self._send_buzzer_level(next_on)
                except (NotConnected, ValueError, OSError) as exc:
                    self._buzzer_desired = False
                    self._buzzer_phase_on = False
                    self._emit("error", {"message": "蜂鸣器循环失败: %s" % exc})
                    return
                self._buzzer_phase_on = next_on

    def _handle_buzzer_command(self, cmd, now, source):
        action = cmd.get("action")
        cmd_source = cmd.get("source", source)
        if action == "on":
            if not self._buzzer_desired:
                try:
                    self._send_buzzer_level(True)
                except (NotConnected, ValueError, OSError) as exc:
                    self._emit("error", {"message": "控制 buzzer 失败: %s" % exc})
                    return
                self._buzzer_desired = True
                self._buzzer_phase_on = True
                self._buzzer_stop = threading.Event()
                self._buzzer_thread = threading.Thread(
                    target=self._buzzer_pattern_loop,
                    args=(self._buzzer_stop,), name="buzzer-pattern")
                self._buzzer_thread.daemon = True
                self._buzzer_thread.start()
            self.state.update_actuator_command("buzzer", on=True,
                                               source=cmd_source, now=now)
            self.engine.sync_actuator("buzzer", on=True, now=now)
            self._emit("command", {
                "target": "buzzer", "action": "on", "value": [1],
                "source": cmd_source, "reason": cmd.get("reason", ""),
                "pattern": "0.5s on / 0.5s off",
            })
            return
        if action == "off":
            self._buzzer_desired = False
            if self._buzzer_stop is not None:
                self._buzzer_stop.set()
            try:
                self._send_buzzer_level(False)
            except (NotConnected, ValueError, OSError) as exc:
                self._emit("error", {"message": "控制 buzzer 失败: %s" % exc})
            self.state.update_actuator_command("buzzer", on=False,
                                               source=cmd_source, now=now)
            self.engine.sync_actuator("buzzer", on=False, now=now)
            self._emit("command", {
                "target": "buzzer", "action": "off", "value": [0],
                "source": cmd_source, "reason": cmd.get("reason", ""),
            })

    def set_actuator(self, role, action, value=None, now=None, source="manual"):
        with self._lock:
            now = self.clock() if now is None else now
            self._actuator_dev(role)
            if role == "rgb_light" and action in ("on", "off", "set"):
                turning_on = action == "on"
                if action == "set":
                    try:
                        turning_on = bool(any(int(x) for x in value))
                    except (TypeError, ValueError):
                        turning_on = True
                # 手动开灯 → 自动照明关；仅手动关灯后重新允许自动照明。
                self.engine.set_auto_lighting(not turning_on, now=now)
            cmd = {"target": role, "action": action, "value": value,
                   "source": source, "reason": "手动/接口控制"}
            self._dispatch([cmd], now, source=source)
            return self.state.latest_actuator(role)

    def set_auto_lighting(self, enabled, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            value = self.engine.set_auto_lighting(bool(enabled), now=now)
            commands = self.engine.tick(now=now)
            self._dispatch(commands, now, source="auto")
            self._emit("auto_lighting", {"enabled": value})
            return value

    def set_scene(self, scene, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            commands = self.engine.set_scene(scene, now=now)
            self._dispatch(commands, now, source="scene")
            self._emit("scene", {"scene": scene, "auto_lighting": self.engine.auto_lighting})
            return self.engine.snapshot(now)

    def acknowledge_alarm(self, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            commands = self.engine.acknowledge_alarm(now=now)
            self._dispatch(commands, now, source="manual")
            self._dismissed_alert_seq = self._alert_seq
            self._emit("alarm", {"acknowledged": True, "state": self.engine.alarm_status(now)})
            return self.engine.alarm_status(now), list(commands)

    def dismiss_alert(self):
        with self._lock:
            self._dismissed_alert_seq = self._alert_seq
            self._emit("alarm", {"dismissed": True, "state": self.engine.alarm_status()})
            return self.alert_snapshot()

    def alert_snapshot(self, now=None):
        now = self.clock() if now is None else now
        return {
            "seq": self._alert_seq,
            "active": bool(self.engine.alarm_active),
            "muted": bool(self.engine.alarm_muted),
            "dismissed": self._dismissed_alert_seq >= self._alert_seq,
            "message": "检测到烟雾/可燃气体超标，请立即开窗通风并检查气源" if self.engine.alarm_active else "",
        }

    def _after_engine(self, now, before_active):
        active = bool(self.engine.alarm_active)
        if active and not before_active:
            self._alert_seq += 1
            self._emit("alarm", {"active": True, "seq": self._alert_seq,
                                 "state": self.engine.alarm_status(now)})
        elif before_active and not active:
            self._emit("alarm", {"active": False,
                                 "state": self.engine.alarm_status(now)})
        self._last_alarm_active = active

    # ------------------------------------------------------------------
    # 阈值配置
    # ------------------------------------------------------------------
    @staticmethod
    def _as_number(value, name, low, high):
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError("%s 必须是数字" % name)
        if number < low or number > high:
            raise ValueError("%s 超出范围 %.1f~%.1f" % (name, low, high))
        return number

    def validate_thresholds(self, patch):
        patch = patch or {}
        out = {}
        auto = patch.get("auto_lighting")
        if isinstance(auto, dict):
            item = {}
            if "enabled" in auto:
                item["enabled"] = bool(auto["enabled"])
            if "light_on_threshold" in auto:
                item["light_on_threshold"] = self._as_number(
                    auto["light_on_threshold"], "开灯阈值", 0, 65535)
            if "light_off_threshold" in auto:
                item["light_off_threshold"] = self._as_number(
                    auto["light_off_threshold"], "关灯阈值", 0, 65535)
            if "auto_light_duration" in auto:
                item["auto_light_duration"] = self._as_number(
                    auto["auto_light_duration"], "自动照明时长", 0, 3600)
            if "home_color" in auto:
                color = auto["home_color"]
                if not (isinstance(color, (list, tuple)) and len(color) == 3):
                    raise ValueError("回家灯光颜色需要 3 个分量")
                item["home_color"] = [int(self._as_number(x, "RGB", 0, 255)) for x in color]
            if item:
                out["auto_lighting"] = item
        alarm = patch.get("alarm")
        if isinstance(alarm, dict):
            item = {}
            if "smoke_threshold" in alarm:
                item["smoke_threshold"] = self._as_number(
                    alarm["smoke_threshold"], "烟雾阈值", 0, 65535)
            if "clear_hysteresis" in alarm:
                item["clear_hysteresis"] = self._as_number(
                    alarm["clear_hysteresis"], "回差", 0, 65535)
            if "debounce_samples" in alarm:
                item["debounce_samples"] = int(self._as_number(
                    alarm["debounce_samples"], "防抖次数", 1, 20))
            if "fan_linkage" in alarm:
                item["fan_linkage"] = bool(alarm["fan_linkage"])
            if item:
                out["alarm"] = item
        runtime = patch.get("runtime")
        if isinstance(runtime, dict) and "stale_seconds" in runtime:
            out["runtime"] = {"stale_seconds": self._as_number(
                runtime["stale_seconds"], "数据过期时间", 1, 600)}
        if not out:
            raise ValueError("没有可更新的阈值字段")
        auto_out = out.get("auto_lighting", {})
        if "light_on_threshold" in auto_out and "light_off_threshold" in auto_out:
            if auto_out["light_off_threshold"] < auto_out["light_on_threshold"]:
                raise ValueError("关灯阈值必须大于等于开灯阈值")
        return out

    def apply_thresholds(self, patch, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            clean = self.validate_thresholds(patch)
            if "auto_lighting" in clean:
                self.settings.setdefault("auto_lighting", {}).update(clean["auto_lighting"])
            if "alarm" in clean:
                self.settings.setdefault("alarm", {}).update(clean["alarm"])
            if "runtime" in clean:
                self.settings.setdefault("runtime", {}).update(clean["runtime"])
            self.engine.stale_seconds = float(
                self.settings.get("runtime", {}).get("stale_seconds", 30))
            thresholds = self.engine.apply_settings(self.settings, now=now)
            self._emit("thresholds", {"thresholds": thresholds})
            return thresholds

    def thresholds(self):
        return self.engine.thresholds()

    # ------------------------------------------------------------------
    # 定时
    # ------------------------------------------------------------------
    def tick(self, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            self._refresh_connection()
            commands = self.engine.tick(now=now)
            self._dispatch(commands, now, source="auto")
            self._check_voice_timeout(now)
            self._after_engine(now, self._last_alarm_active)

    # ------------------------------------------------------------------
    # 状态快照
    # ------------------------------------------------------------------
    def snapshot(self, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            self._refresh_connection()
            stale = float(self.settings.get("runtime", {}).get("stale_seconds", 30))
            data = self.state.snapshot(now=now, stale_seconds=stale)
            data["engine"] = self.engine.snapshot(now)
            data["thresholds"] = self.engine.thresholds()
            data["runtime"] = {
                "stale_seconds": stale,
                "tick_seconds": self.settings.get("runtime", {}).get("tick_seconds", 1.0),
                "sample_interval_seconds": self.settings.get("runtime", {}).get(
                    "sample_interval_seconds", 2.0),
            }
            data["voice"] = self.voice_snapshot()
            data["alert"] = self.alert_snapshot(now)
            data["connection"] = self._connection_snapshot()
            data["server_time"] = now
            return data
