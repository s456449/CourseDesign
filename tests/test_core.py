# -*- coding: utf-8 -*-
"""核心逻辑单元测试（纯标准库，兼容 Python 3.7 / Ubuntu 16.04）。

运行：python -m unittest tests.test_core -v
"""

import os
import tempfile
import unittest

from app.config import load_devices, load_settings
from app.core import protocol
from app.core.controller import AppController
from app.core.db import Database
from app.core.rule_engine import RuleEngine


def base_settings():
    settings = load_settings()
    settings["iot"]["switch_wait_seconds"] = 0
    settings["runtime"]["tick_seconds"] = 0.1
    return settings


def light(engine, t, raw, human):
    return engine.on_sensor("light_human", {"light_raw": raw, "human": human}, now=t)


def smoke(engine, t, raw):
    return engine.on_sensor("smoke", {"smoke_raw": raw}, now=t)


class ProtocolTests(unittest.TestCase):
    def test_known_frames_and_checksum(self):
        self.assertEqual(protocol.checksum([0xAA, 0x07, 0x01, 0x01, 0x01, 0x01]), 0xB5)
        self.assertEqual(protocol.build_switch_frame(1, seq=1),
                         bytes.fromhex("AA 07 01 01 01 01 B5"))
        self.assertEqual(protocol.build_switch_frame(3, seq=1),
                         bytes.fromhex("AA 07 01 01 01 03 B7"))
        self.assertEqual(protocol.build_voice_frame(seq=0, value=1),
                         bytes.fromhex("AA 07 A0 00 01 01 53"))
        self.assertEqual(protocol.build_voice_frame(seq=0, value=0),
                         bytes.fromhex("AA 07 A0 00 01 00 52"))

    def test_voice_frames(self):
        ack = protocol.Frame(bytes.fromhex("AA 07 A0 00 02 01 54"))
        self.assertEqual(protocol.parse_voice_frame(ack)["kind"], "open_ack")
        result = protocol.Frame(bytes.fromhex("AA 07 A0 01 03 07 5C"))
        parsed = protocol.parse_voice_frame(result)
        self.assertEqual(parsed["kind"], "result")
        self.assertEqual(parsed["value"], 7)

    def test_control_roundtrip(self):
        raw = protocol.build_control_frame(0x03, 0x00A5, 1, [255, 0, 0], seq=7)
        frame = protocol.Frame(raw)
        parsed = protocol.parse_control_frame(frame)
        self.assertEqual(parsed["protocol"], 0x03)
        self.assertEqual(parsed["sensor_id"], 0x00A5)
        self.assertEqual(parsed["index"], 1)
        self.assertEqual(parsed["data"], bytes([255, 0, 0]))

    def test_sensor_decoding(self):
        cases = [
            (0x0106, bytes.fromhex("01 7C 01"), "light_human",
             {"light_raw": 380, "human": 1}),
            (0x0002, bytes.fromhex("07 08 0F 3C"), "temperature_humidity",
             {"temperature_raw": 1800, "humidity_raw": 3900,
              "temperature": 18.0, "humidity": 39.0}),
            (0x0004, bytes.fromhex("00 00 5D 00"), "ultrasonic",
             {"distance_raw": 0x5D00, "distance_cm": 93.0}),
            (0x000A, bytes.fromhex("00 06"), "smoke", {"smoke_raw": 6}),
            (0x00A1, bytes.fromhex("40"), "buzzer", {"on": 1}),
            (0x00A2, bytes.fromhex("00 42"), "seven_segment",
             {"seg_value": 42, "display": "42"}),
            (0xA5A8, bytes.fromhex("00 00 FF 00"), "rgb_light",
             {"rgb": [0, 0, 255], "on": 1}),
        ]
        for sid, data, role, expected in cases:
            decoded = protocol.decode_sensor(sid, data)
            self.assertEqual(decoded["role"], role, hex(sid))
            for key, value in expected.items():
                self.assertEqual(decoded[key], value, (hex(sid), key))
        self.assertEqual(protocol.decode_sensor(0xA9A6, b"\x00\x40")["role"],
                         "unknown_a9a6")

    def test_frame_stream_partial_and_garbage(self):
        stream = protocol.FrameStream()
        frame = protocol.make_sensor_frame(0x04, 0x0106, 1, 0x21,
                                           bytes.fromhex("01 7C 01"))
        self.assertEqual(stream.feed(b"\x00\x99" + frame[:4]), [])
        frames = stream.feed(frame[4:])
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].raw, frame)

    def test_bcd(self):
        self.assertEqual(protocol.bcd_encode(42), 0x42)
        self.assertEqual(protocol.bcd_decode(0x42), 42)
        self.assertIsNone(protocol.bcd_decode(0x4A))


class RuleEngineTests(unittest.TestCase):
    def make_engine(self, **overrides):
        settings = base_settings()
        for section, values in overrides.items():
            settings[section].update(values)
        return RuleEngine(settings, now=1000)

    def test_auto_light_confirmation_and_brightness_off(self):
        engine = self.make_engine()
        self.assertEqual(light(engine, 1000, 380, 1), [])
        self.assertEqual(light(engine, 1001, 380, 1), [])
        commands = light(engine, 1002, 380, 1)
        self.assertEqual(len(commands), 1)
        self.assertEqual(commands[0]["target"], "rgb_light")
        self.assertEqual(commands[0]["action"], "on")
        self.assertEqual(commands[0]["value"], [255, 204, 128])
        self.assertTrue(engine.light_on)
        commands = light(engine, 1003, 1100, 1)
        self.assertEqual(commands[0]["action"], "off")
        self.assertFalse(engine.light_on)

    def test_auto_light_confirm_resets_on_brightness(self):
        engine = self.make_engine()
        light(engine, 1000, 380, 1)
        light(engine, 1001, 380, 1)
        light(engine, 1002, 900, 1)
        self.assertEqual(engine.light_confirm, 0)
        self.assertEqual(light(engine, 1003, 380, 1), [])
        self.assertEqual(light(engine, 1004, 380, 1), [])
        commands = light(engine, 1005, 380, 1)
        self.assertEqual(commands[0]["action"], "on")

    def test_auto_light_off_delay(self):
        engine = self.make_engine(auto_lighting={"off_delay_seconds": 6})
        # 先用 3 次采样开灯
        light(engine, 1000, 380, 1)
        light(engine, 1001, 380, 1)
        commands = light(engine, 1002, 380, 1)
        self.assertEqual(commands[0]["action"], "on")
        # 人离开后，数据持续刷新，5 秒延时到才关灯
        self.assertEqual(light(engine, 1003, 380, 0), [])
        self.assertEqual(light(engine, 1007, 380, 0), [])
        commands = light(engine, 1008, 380, 0)
        self.assertEqual(commands[0]["action"], "off")
        self.assertFalse(engine.light_on)

    def test_manual_pause_blocks_auto_lighting(self):
        engine = self.make_engine(
            auto_lighting={"manual_pause_seconds": 300})
        engine.note_manual_light(1000)
        self.assertEqual(light(engine, 1005, 380, 1), [])
        self.assertEqual(light(engine, 1006, 380, 1), [])
        self.assertEqual(light(engine, 1007, 380, 1), [])
        self.assertFalse(engine.light_on)
        self.assertEqual(light(engine, 1301, 380, 1), [])
        self.assertEqual(light(engine, 1302, 380, 1), [])
        commands = light(engine, 1303, 380, 1)
        self.assertEqual(commands[0]["action"], "on")

    def test_stale_data_does_not_switch(self):
        engine = self.make_engine()
        light(engine, 1000, 380, 1)
        light(engine, 1001, 380, 1)
        self.assertEqual(engine.tick(now=1032), [])  # 超过 stale_seconds
        self.assertEqual(engine.light_confirm, 0)
        self.assertEqual(light(engine, 1032, 380, 1), [])
        self.assertEqual(light(engine, 1033, 380, 1), [])
        commands = light(engine, 1034, 380, 1)
        self.assertEqual(commands[0]["action"], "on")

    def test_alarm_debounce_hysteresis_and_fan_linkage(self):
        engine = self.make_engine()
        high = engine.smoke_threshold + 100
        mid = engine.smoke_threshold - engine.clear_hysteresis / 2
        low = max(0, engine.smoke_threshold - engine.clear_hysteresis - 20)
        self.assertEqual(smoke(engine, 1000, high), [])
        self.assertEqual(smoke(engine, 1001, high), [])
        commands = smoke(engine, 1002, high)
        self.assertTrue(engine.alarm_active)
        self.assertEqual([(c["target"], c["action"]) for c in commands],
                         [("buzzer", "on"), ("fan", "on")])
        # 落在阈值与回差之间：不确认解除，但计数清零
        for t in (1003, 1004, 1005):
            commands = smoke(engine, t, mid)
        self.assertEqual(commands, [])
        self.assertTrue(engine.alarm_active)
        # 低于 threshold-hysteresis 且连续 3 次才解除
        self.assertEqual(smoke(engine, 1006, low), [])
        self.assertEqual(smoke(engine, 1007, low), [])
        commands = smoke(engine, 1008, low)
        self.assertFalse(engine.alarm_active)
        self.assertEqual([(c["target"], c["action"]) for c in commands],
                         [("buzzer", "off"), ("fan", "off")])

    def test_alarm_acknowledge_keeps_alarm_state(self):
        engine = self.make_engine()
        for t in (1000, 1001, 1002):
            smoke(engine, t, 1500)
        self.assertTrue(engine.alarm_active)
        commands = engine.acknowledge_alarm(1003)
        self.assertEqual([(c["target"], c["action"]) for c in commands],
                         [("buzzer", "off")])
        self.assertTrue(engine.alarm_active)
        self.assertTrue(engine.alarm_muted)
        self.assertEqual(engine.acknowledge_alarm(1004), [])
        self.assertEqual(engine.alarm_status(1004)["state"], "alarm")

    def test_alarm_stale_freezes_state(self):
        engine = self.make_engine()
        for t in (1000, 1001, 1002):
            smoke(engine, t, 1500)
        status = engine.alarm_status(1033)
        self.assertTrue(status["active"])
        self.assertTrue(status["stale"])
        self.assertIn("传感器数据过期", status["message"])
        self.assertEqual(engine.tick(now=1033), [])  # 过期不应误清除

    def test_scenes(self):
        engine = self.make_engine()
        commands = engine.set_scene("home", now=1000)
        self.assertEqual(commands[0]["target"], "rgb_light")
        self.assertEqual(commands[0]["action"], "on")
        self.assertTrue(engine.auto_lighting)
        commands = engine.set_scene("away", now=1001)
        self.assertEqual(commands[0]["action"], "off")
        self.assertFalse(engine.auto_lighting)
        engine.set_scene("manual", now=1002)
        self.assertFalse(engine.auto_lighting)


class FakeClient(object):
    def __init__(self):
        self.connected = True
        self.on_packet = None
        self.sent = []
        self._status = {"connected": True, "last_error": "", "tx_frames": 0,
                        "rx_bytes": 0, "packets_total": 0, "last_rx_ts": None,
                        "host": "127.0.0.1", "port": 8899}

    def start(self):
        pass

    def stop(self, timeout=2.0):
        pass

    def status(self):
        return dict(self._status)

    def send_switch(self, module):
        self.sent.append(("switch", int(module)))

    def send_voice(self, on):
        self.sent.append(("voice", int(on)))

    def send_control(self, protocol_id, sensor_id, index, value):
        self.sent.append(("control", int(protocol_id), int(sensor_id), int(index),
                          bytes(bytearray(value))))


class ControllerTests(unittest.TestCase):
    def make_controller(self):
        now = [2000.0]
        client = FakeClient()
        controller = AppController(base_settings(), load_devices(), client=client,
                                   clock=lambda: now[0], auto_start_client=False)
        return controller, client, now

    def feed(self, controller, raw):
        controller.handle_packet(protocol.Frame(raw))

    def test_voice_route_open_result_close_and_switch_back(self):
        controller, client, now = self.make_controller()
        result = controller.start_voice(now=now[0])
        self.assertFalse(result["already_active"])
        self.assertEqual(client.sent[:2], [("switch", 3), ("voice", 1)])
        result_frame = protocol.build_frame(
            protocol.FT_VOICE, 1, bytes(bytearray([0x03, 0x07])))
        self.feed(controller, result_frame)
        self.assertIn(("voice", 0), client.sent)
        self.assertEqual(client.sent[-1][0], "control")
        self.assertEqual(client.sent[-1][1:4], (0x03, 0x00A5, 1))
        self.assertEqual(client.sent[-1][4], bytes([255, 204, 128]))
        self.assertEqual(controller.voice_snapshot()["last_code"], 7)
        self.assertFalse(controller.voice_snapshot()["active"])
        self.assertEqual(controller._route, 1)

    def test_alarm_end_to_end_and_acknowledge(self):
        controller, client, now = self.make_controller()
        frame = protocol.make_sensor_frame(0x02, 0x000A, 1, 0x02,
                                           bytes(bytearray([0x05, 0xDC])))
        for i in range(3):
            now[0] = 2000.0 + i
            self.feed(controller, frame)
        controls = [s for s in client.sent if s[0] == "control"]
        self.assertEqual(len(controls), 2)
        self.assertEqual({s[2] for s in controls}, {0x00A6, 0x00A1})
        self.assertTrue(controller.engine.alarm_active)
        self.assertTrue(controller.alert_snapshot()["active"])
        self.assertEqual(controller.alert_snapshot()["seq"], 1)
        now[0] = 2003.0
        status, commands = controller.acknowledge_alarm(now=now[0])
        self.assertTrue(status["muted"])
        self.assertTrue(controller.alert_snapshot()["dismissed"])
        self.assertEqual(commands[0]["target"], "buzzer")
        self.assertEqual(commands[0]["action"], "off")

    def test_threshold_validation(self):
        controller, _client, _now = self.make_controller()
        with self.assertRaises(ValueError):
            controller.apply_thresholds({"auto_lighting": {
                "light_on_threshold": 500, "light_off_threshold": 400}})
        thresholds = controller.apply_thresholds({"auto_lighting": {
            "light_on_threshold": 500, "light_off_threshold": 600}})
        self.assertEqual(thresholds["auto_lighting"]["light_on_threshold"], 500)


class DatabaseTests(unittest.TestCase):
    def test_samples_events_and_settings(self):
        fd, path = tempfile.mkstemp(prefix="sh_test_", suffix=".db")
        os.close(fd)
        try:
            db = Database(path)
            db.add_sample("smoke", {"smoke_raw": 5}, ts=1000)
            db.add_sample("smoke", {"smoke_raw": 6}, ts=1001)
            rows = db.recent_samples("smoke", since=1000)
            self.assertEqual([r["data"]["smoke_raw"] for r in rows], [5, 6])
            db.add_event("alarm", {"active": True}, ts=1002)
            self.assertEqual(db.recent_events(10)[0]["type"], "alarm")
            db.set_setting("thresholds", {"alarm": {"smoke_threshold": 900}})
            db.set_setting("thresholds", {"alarm": {"smoke_threshold": 800}})
            self.assertEqual(db.get_setting("thresholds")["alarm"]["smoke_threshold"],
                             800)
            db.close()
        finally:
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(path + suffix)
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
