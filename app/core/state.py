# -*- coding: utf-8 -*-
"""线程安全的运行状态存储（传感器最新值、执行器状态、连接/语音状态）。"""

import copy
import threading
import time


_SENSOR_DEFAULT = {"data": {}, "updated_at": None}


class StateStore(object):
    def __init__(self):
        self._lock = threading.RLock()
        self._sensors = {}
        self._actuators = {}
        self._connection = {
            "connected": False,
            "last_error": "",
            "last_frame_at": None,
            "connected_at": None,
            "reconnects": 0,
        }
        self._voice = {
            "active": False,
            "message": "空闲",
            "last_code": None,
            "last_name": "",
            "last_result_at": None,
            "updated_at": None,
            "session_started_at": None,
        }

    # ---------- 传感器 ----------
    def update_sensor(self, role, data, now=None):
        now = time.time() if now is None else now
        with self._lock:
            item = {
                "data": copy.deepcopy(data) if isinstance(data, dict) else data,
                "updated_at": now,
            }
            self._sensors[role] = item

    def sensor_snapshot(self, now=None, stale_seconds=30):
        now = time.time() if now is None else now
        with self._lock:
            out = {}
            for role, item in self._sensors.items():
                updated = item.get("updated_at")
                age = (now - updated) if updated is not None else None
                out[role] = {
                    "data": copy.deepcopy(item.get("data")),
                    "updated_at": updated,
                    "age": round(age, 2) if age is not None else None,
                    "stale": True if updated is None else age > stale_seconds,
                }
            return out

    def latest_sensor(self, role):
        with self._lock:
            item = self._sensors.get(role)
            return copy.deepcopy(item) if item else None

    # ---------- 执行器 ----------
    def _actuator(self, role):
        if role not in self._actuators:
            self._actuators[role] = {
                "on": False,
                "rgb": [0, 0, 0],
                "value": None,
                "display": "",
                "confirmed": False,
                "updated_at": None,
                "source": "",
            }
        return self._actuators[role]

    def update_actuator_state(self, role, on=None, rgb=None, value=None,
                              display=None, confirmed=True, now=None, source="feedback"):
        """来自设备状态帧的真实反馈（confirmed=True）。"""
        now = time.time() if now is None else now
        with self._lock:
            item = self._actuator(role)
            if on is not None:
                item["on"] = bool(on)
            if rgb is not None:
                item["rgb"] = list(rgb)
                item["on"] = bool(any(rgb))
            if value is not None:
                item["value"] = value
            if display is not None:
                item["display"] = display
            item["confirmed"] = bool(confirmed)
            item["updated_at"] = now
            item["source"] = source

    def update_actuator_command(self, role, on=None, rgb=None, value=None,
                                display=None, now=None, source="web"):
        """命令已发送：在收到状态回读前标记 confirmed=False。"""
        now = time.time() if now is None else now
        with self._lock:
            item = self._actuator(role)
            if on is not None:
                item["on"] = bool(on)
            if rgb is not None:
                item["rgb"] = list(rgb)
                item["on"] = bool(any(rgb))
            if value is not None:
                item["value"] = value
            if display is not None:
                item["display"] = display
            item["confirmed"] = False
            item["updated_at"] = now
            item["source"] = source

    def actuator_snapshot(self):
        with self._lock:
            return copy.deepcopy(self._actuators)

    def latest_actuator(self, role):
        with self._lock:
            return copy.deepcopy(self._actuator(role))

    # ---------- 连接 / 语音 ----------
    def set_connection(self, connected=None, error=None, now=None, frame=False,
                       reconnecting=False):
        now = time.time() if now is None else now
        with self._lock:
            c = self._connection
            if connected is not None:
                if connected and not c["connected"]:
                    c["connected_at"] = now
                c["connected"] = bool(connected)
                if reconnecting:
                    c["reconnects"] += 1
            if error is not None:
                c["last_error"] = str(error)
            if frame:
                c["last_frame_at"] = now
            if connected:
                c["last_error"] = ""

    def connection_snapshot(self):
        with self._lock:
            return copy.deepcopy(self._connection)

    def set_voice(self, active=None, message=None, code=None, name=None,
                  now=None, started=False, finished=False):
        now = time.time() if now is None else now
        with self._lock:
            v = self._voice
            if active is not None:
                v["active"] = bool(active)
            if message is not None:
                v["message"] = str(message)
            if code is not None:
                v["last_code"] = code
                v["last_result_at"] = now
            if name is not None:
                v["last_name"] = name
            if started:
                v["session_started_at"] = now
            if finished:
                v["session_started_at"] = None
            v["updated_at"] = now

    def voice_snapshot(self):
        with self._lock:
            return copy.deepcopy(self._voice)

    def snapshot(self, now=None, stale_seconds=30):
        now = time.time() if now is None else now
        return {
            "sensors": self.sensor_snapshot(now, stale_seconds),
            "actuators": self.actuator_snapshot(),
            "connection": self.connection_snapshot(),
            "voice": self.voice_snapshot(),
        }
