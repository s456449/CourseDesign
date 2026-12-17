# -*- coding: utf-8 -*-
"""本地 8899 模拟器：无实验箱时演示/联调 Web 与规则引擎。"""

import copy
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.core import protocol


class _Client(object):
    def __init__(self, sock):
        self.sock = sock
        self.route = 1
        self.send_lock = threading.Lock()
        self.voice_pending = None
        self.voice_sent = False


class Simulator(object):
    def __init__(self, host="127.0.0.1", port=8899, sample_interval=1.5,
                 voice_delay=1.2, log=None, control_port=None):
        self.host = host
        self.port = int(port)
        self.sample_interval = float(sample_interval)
        self.voice_delay = float(voice_delay)
        self.control_port = control_port
        self.log = log
        self._lock = threading.RLock()
        self._clients = []
        self._server = None
        self._accept_thread = None
        self._broadcast_thread = None
        self._control_server = None
        self._control_thread = None
        self._running = False
        self._next_seq = 0
        self._voice_code = 0x07
        self._state = {
            "temperature_raw": 2450,
            "humidity_raw": 5500,
            "light_raw": 380,
            "human": 1,
            "distance_cm": 50.0,
            "smoke_raw": 5,
            "rgb": [0, 0, 0],
            "fan": 0,
            "buzzer": 0,
            "seg": 0,
        }
        self._started_at = time.time()

    # ------------------------------------------------------------------
    # 控制/观测 API（测试与演示）
    # ------------------------------------------------------------------
    def set_input(self, **kwargs):
        with self._lock:
            for key, value in kwargs.items():
                if key in self._state:
                    self._state[key] = value
        return self.snapshot()

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._state)

    def set_voice_code(self, code):
        self._voice_code = int(code) & 0xFF

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self):
        if self._running:
            return self
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind((self.host, self.port))
        self._server.listen(8)
        self._server.settimeout(1.0)
        self.port = self._server.getsockname()[1]
        self._running = True
        self._accept_thread = threading.Thread(target=self._accept_loop,
                                               name="sim-accept")
        self._accept_thread.daemon = True
        self._accept_thread.start()
        self._broadcast_thread = threading.Thread(target=self._broadcast_loop,
                                                  name="sim-broadcast")
        self._broadcast_thread.daemon = True
        self._broadcast_thread.start()
        if self.control_port:
            self._start_control()
        self._log("simulator listening on %s:%s" % (self.host, self.port))
        return self

    def stop(self, timeout=2.0):
        self._running = False
        try:
            if self._server is not None:
                self._server.close()
        except OSError:
            pass
        with self._lock:
            clients = list(self._clients)
            self._clients = []
        for client in clients:
            try:
                client.sock.close()
            except OSError:
                pass
        for thread in (self._accept_thread, self._broadcast_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout)
        if self._control_server is not None:
            try:
                self._control_server.shutdown()
                self._control_server.server_close()
            except Exception:
                pass
            self._control_server = None
        if self._control_thread is not None and \
                self._control_thread is not threading.current_thread():
            self._control_thread.join(timeout)
            self._control_thread = None
        self._accept_thread = None
        self._broadcast_thread = None
        self._server = None

    # ------------------------------------------------------------------
    # 模拟器 HTTP 控制口（仅本机回环）：演示/测试时注入光照、人员、烟雾等
    # ------------------------------------------------------------------
    def _start_control(self):
        simulator = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code, payload):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

            def do_GET(self):
                if self.path.split("?", 1)[0] == "/state":
                    self._send(200, {"ok": True, "state": simulator.snapshot()})
                else:
                    self._send(404, {"ok": False,
                                     "error": "use GET /state or POST /state"})

            def do_POST(self):
                if self.path.split("?", 1)[0] != "/state":
                    self._send(404, {"ok": False, "error": "use POST /state"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length > 4096:
                        raise ValueError("body too large")
                    data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                    if not isinstance(data, dict):
                        raise ValueError("body must be a JSON object")
                    simulator.set_input(**data)
                except (ValueError, TypeError) as exc:
                    self._send(400, {"ok": False, "error": str(exc)})
                    return
                self._send(200, {"ok": True, "state": simulator.snapshot()})

            def log_message(self, fmt, *args):
                return

        self._control_server = ThreadingHTTPServer(
            ("127.0.0.1", int(self.control_port)), Handler)
        self._control_server.daemon_threads = True
        self.control_port = self._control_server.server_address[1]
        self._control_thread = threading.Thread(
            target=self._control_server.serve_forever,
            kwargs={"poll_interval": 0.2}, name="sim-control")
        self._control_thread.daemon = True
        self._control_thread.start()
        self._log("simulator control http://127.0.0.1:%s/state" % self.control_port)

    def _log(self, message):
        if self.log is not None:
            try:
                self.log(message)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # 网络
    # ------------------------------------------------------------------
    def _accept_loop(self):
        while self._running:
            try:
                sock, addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            client = _Client(sock)
            with self._lock:
                self._clients.append(client)
            thread = threading.Thread(target=self._client_loop, args=(client,),
                                      name="sim-client")
            thread.daemon = True
            thread.start()

    def _client_loop(self, client):
        stream = protocol.FrameStream()
        try:
            while self._running:
                data = client.sock.recv(4096)
                if not data:
                    break
                for frame in stream.feed(data):
                    self._handle_frame(client, frame)
        except OSError:
            pass
        finally:
            with self._lock:
                if client in self._clients:
                    self._clients.remove(client)
            try:
                client.sock.close()
            except OSError:
                pass

    def _send(self, client, data):
        with client.send_lock:
            try:
                client.sock.sendall(data)
            except OSError:
                return False
        return True

    def _handle_frame(self, client, frame):
        if frame.frame_type == protocol.FT_SWITCH and frame.command == protocol.CMD_SWITCH_MODULE:
            module = frame.payload[1] if len(frame.payload) > 1 else 1
            client.route = module
            client.voice_pending = None
            ack = protocol.build_frame(protocol.FT_SWITCH, frame.seq,
                                       bytes(bytearray([protocol.CMD_SWITCH_ACK, module])))
            self._send(client, ack)
            self._log("client switch -> module %d" % module)
            return
        if frame.frame_type == protocol.FT_WIRELESS and frame.command == protocol.CMD_CONTROL:
            parsed = protocol.parse_control_frame(frame)
            if parsed is None:
                return
            self._apply_control(parsed)
            return
        if frame.frame_type == protocol.FT_VOICE:
            parsed = protocol.parse_voice_frame(frame)
            if parsed is None:
                return
            if parsed["kind"] == "open_command":
                client.voice_pending = time.time()
                client.voice_sent = False
                ack = protocol.build_frame(protocol.FT_VOICE, 0,
                                           bytes(bytearray([0x02, 0x01])))
                self._send(client, ack)
            elif parsed["kind"] == "close_command":
                client.voice_pending = None
                ack = protocol.build_frame(protocol.FT_VOICE, 0,
                                           bytes(bytearray([0x02, 0x00])))
                self._send(client, ack)

    def _apply_control(self, parsed):
        proto = parsed["protocol"]
        sid = parsed["sensor_id"]
        data = parsed["data"]
        with self._lock:
            if proto == 3 and sid == 0x00A5 and len(data) >= 3:
                self._state["rgb"] = [data[0], data[1], data[2]]
            elif proto == 2 and sid == 0x00A6 and data:
                self._state["fan"] = 1 if data[0] else 0
            elif proto == 1 and sid == 0x00A1 and data:
                self._state["buzzer"] = 1 if data[0] else 0
            elif proto == 4 and sid == 0x00A2 and data:
                self._state["seg"] = data[0]
        self._log("control proto=%d sid=%04X data=%s" % (
            proto, sid, protocol.hexstr(data)))

    # ------------------------------------------------------------------
    # 周期广播
    # ------------------------------------------------------------------
    def _next(self):
        self._next_seq = (self._next_seq + 1) & 0xFF
        return self._next_seq

    def _sensor_frames(self):
        with self._lock:
            s = copy.deepcopy(self._state)
        seq = self._next()
        light = int(s["light_raw"])
        frames = [
            protocol.make_sensor_frame(
                4, 0x0106, 1, 0x21,
                bytes(bytearray([(light >> 8) & 0xFF, light & 0xFF,
                                 1 if s["human"] else 0])), seq=seq),
            protocol.make_sensor_frame(
                1, 0x0002, 1, 0xF0,
                bytes(bytearray([
                    (int(s["temperature_raw"]) >> 8) & 0xFF,
                    int(s["temperature_raw"]) & 0xFF,
                    (int(s["humidity_raw"]) >> 8) & 0xFF,
                    int(s["humidity_raw"]) & 0xFF])), seq=seq),
            protocol.make_sensor_frame(
                2, 0x000A, 1, 0x02,
                bytes(bytearray([(int(s["smoke_raw"]) >> 8) & 0xFF,
                                 int(s["smoke_raw"]) & 0xFF])), seq=seq),
        ]
        distance_raw = int(round(float(s["distance_cm"]) * 256.0)) & 0xFFFFFFFF
        frames.append(protocol.make_sensor_frame(
            1, 0x0004, 1, 0x03,
            bytes(bytearray([(distance_raw >> 24) & 0xFF,
                             (distance_raw >> 16) & 0xFF,
                             (distance_raw >> 8) & 0xFF,
                             distance_raw & 0xFF])), seq=seq))
        # 状态回读
        frames.append(protocol.make_sensor_frame(
            1, 0x00A1, 1, 0x00,
            bytes(bytearray([0x40 if s["buzzer"] else 0x00])), seq=seq))
        rgb = [int(x) & 0xFF for x in s["rgb"]]
        frames.append(protocol.make_sensor_frame(
            3, 0xA5A8, 1, 0x31,
            bytes(bytearray(rgb + [0])), seq=seq))
        seg = int(s["seg"]) & 0xFF
        frames.append(protocol.make_sensor_frame(
            4, 0x00A2, 1, 0x02,
            bytes(bytearray([0x00, seg])), seq=seq))
        return frames

    def _broadcast_loop(self):
        last = 0.0
        while self._running:
            now = time.time()
            if now - last >= self.sample_interval:
                last = now
                frames = self._sensor_frames()
                with self._lock:
                    clients = list(self._clients)
                for client in clients:
                    if client.route != 1:
                        continue
                    for frame in frames:
                        self._send(client, frame)
            with self._lock:
                clients = list(self._clients)
            for client in clients:
                if client.route == 3 and client.voice_pending is not None:
                    if not client.voice_sent and \
                            (now - client.voice_pending) >= self.voice_delay:
                        client.voice_sent = True
                        frame = protocol.build_frame(
                            protocol.FT_VOICE, 1,
                            bytes(bytearray([0x03, self._voice_code])))
                        self._send(client, frame)
            time.sleep(0.1)
