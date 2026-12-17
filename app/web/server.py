# -*- coding: utf-8 -*-
"""内置 HTTP API + 静态页面（标准库，兼容 Python 3.7）。"""

import json
import mimetypes
import os
import ssl
import time
import urllib.parse

try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
except ImportError:  # pragma: no cover
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from socketserver import ThreadingMixIn

    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

from app.core.iot_client import NotConnected


MAX_BODY = 1024 * 1024


class SmartHomeHandler(BaseHTTPRequestHandler):
    server_version = "SmartHomeCourseDesign/1.0"

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------
    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            BaseHTTPRequestHandler.log_message(self, fmt, *args)

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("请求体不是合法 JSON")
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _check_token(self):
        token = self.server.settings.get("web", {}).get("token") or ""
        if not token:
            return True
        provided = self.headers.get("X-API-Token") or ""
        if not provided:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            provided = (query.get("token") or [""])[0]
        if provided != token:
            self._send_json(401, {"ok": False, "error": "需要有效的 API token"})
            return False
        return True

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------
    def do_GET(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query)
            if path.startswith("/api/"):
                self._handle_api_get(path, query)
            else:
                self._serve_static(path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": "服务器内部错误: %s" % exc})

    def _handle_api_get(self, path, query):
        if path == "/api/health":
            self._send_json(200, {"ok": True, "service": "smart-home",
                                  "time": time.time()})
            return
        if path == "/api/status":
            self._send_json(200, self.server.controller.snapshot())
            return
        if not self._check_token():
            return
        if path == "/api/events":
            try:
                since = int((query.get("since") or ["0"])[0])
                timeout = float((query.get("timeout") or ["0"])[0])
            except ValueError:
                raise ValueError("since/timeout 参数不合法")
            timeout = max(0.0, min(timeout, 25.0))
            events, last_id = self.server.controller.events_since(since, timeout)
            self._send_json(200, {"ok": True, "events": events, "last_id": last_id})
            return
        if path == "/api/history":
            try:
                minutes = float((query.get("minutes") or ["30"])[0])
                limit = int((query.get("limit") or ["2000"])[0])
            except ValueError:
                raise ValueError("minutes/limit 参数不合法")
            role = (query.get("role") or [None])[0]
            since = time.time() - max(1.0, min(minutes, 60.0 * 24.0 * 30.0)) * 60.0
            samples = self.server.db.recent_samples(
                role=role, since=since, limit=max(1, min(limit, 5000)))
            self._send_json(200, {"ok": True, "role": role, "since": since,
                                  "samples": samples})
            return
        if path == "/api/events/history":
            try:
                limit = int((query.get("limit") or ["100"])[0])
            except ValueError:
                raise ValueError("limit 参数不合法")
            self._send_json(200, {"ok": True,
                                  "events": self.server.db.recent_events(limit)})
            return
        self._send_json(404, {"ok": False, "error": "接口不存在"})

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------
    def do_POST(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if not self._check_token():
                return
            body = self._read_json()
            self._handle_api_post(path, body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except NotConnected as exc:
            self._send_json(503, {"ok": False, "error": "8899 未连接: %s" % exc})
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": "服务器内部错误: %s" % exc})

    def _handle_api_post(self, path, body):
        controller = self.server.controller
        db = self.server.db
        if path == "/api/actuator":
            role = body.get("role")
            action = body.get("action")
            value = body.get("value")
            if not role or action not in ("on", "off", "set"):
                raise ValueError("需要 role 和 action(on/off/set)")
            if role == "rgb_light" and action == "set":
                if not (isinstance(value, list) and len(value) == 3):
                    raise ValueError("RGB 需要 3 个 0~255 分量")
            if role == "seven_segment" and action != "set":
                raise ValueError("数码管只支持 set 动作")
            state = controller.set_actuator(role, action, value, source="web")
            self._send_json(200, {"ok": True, "role": role, "state": state})
            return
        if path == "/api/scene":
            scene = body.get("scene")
            if scene not in ("home", "away", "manual"):
                raise ValueError("scene 必须是 home/away/manual")
            state = controller.set_scene(scene)
            self._send_json(200, {"ok": True, "engine": state})
            return
        if path == "/api/alarm/ack":
            state, commands = controller.acknowledge_alarm()
            self._send_json(200, {"ok": True, "alarm": state,
                                  "commands": commands})
            return
        if path == "/api/alarm/dismiss":
            self._send_json(200, {"ok": True,
                                  "alert": controller.dismiss_alert()})
            return
        if path == "/api/voice/start":
            result = controller.start_voice()
            self._send_json(200, {"ok": True, "voice": result})
            return
        if path == "/api/voice/stop":
            result = controller.stop_voice()
            self._send_json(200, {"ok": True, "voice": result})
            return
        if path == "/api/voice/text":
            text = body.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("需要非空的 text 字段")
            result = controller.handle_voice_text(text.strip())
            if result is None:
                self._send_json(200, {"ok": True, "matched": False,
                                      "text": text.strip()})
            else:
                self._send_json(200, {"ok": True, "matched": True,
                                      "code": result["code"],
                                      "name": result["name"]})
            return
        if path == "/api/auto_lighting":
            if "enabled" not in body:
                raise ValueError("需要 enabled 字段")
            enabled = controller.set_auto_lighting(bool(body.get("enabled")))
            self._send_json(200, {"ok": True, "enabled": enabled})
            return
        if path == "/api/thresholds":
            thresholds = controller.apply_thresholds(body)
            persisted = dict(thresholds)
            persisted["runtime"] = {
                "stale_seconds": controller.settings.get("runtime", {}).get(
                    "stale_seconds", 30)}
            db.set_setting("thresholds", persisted)
            self._send_json(200, {"ok": True, "thresholds": thresholds,
                                  "persisted": True})
            return
        self._send_json(404, {"ok": False, "error": "接口不存在"})

    # ------------------------------------------------------------------
    # 静态文件
    # ------------------------------------------------------------------
    def _serve_static(self, path):
        static_dir = self.server.static_dir
        if path in ("/", "/index.html"):
            rel = "index.html"
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
        else:
            rel = path.lstrip("/")
        base = os.path.realpath(static_dir)
        target = os.path.realpath(os.path.join(base, rel))
        if not (target == base or target.startswith(base + os.sep)):
            self._send_json(403, {"ok": False, "error": "禁止访问"})
            return
        if not os.path.isfile(target):
            self._send_json(404, {"ok": False, "error": "文件不存在"})
            return
        ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",
                                                   "application/json"):
            ctype += "; charset=utf-8"
        with open(target, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass


class SmartHomeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, controller, db, static_dir,
                 verbose=False):
        ThreadingHTTPServer.__init__(self, address, handler)
        self.controller = controller
        self.db = db
        self.static_dir = static_dir
        self.settings = controller.settings
        self.verbose = verbose


def create_server(controller, db, host="0.0.0.0", port=8080,
                  static_dir=None, verbose=False, ssl_certfile=None,
                  ssl_keyfile=None):
    if static_dir is None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    server = SmartHomeHTTPServer((host, int(port)), SmartHomeHandler,
                                 controller, db, static_dir, verbose=verbose)
    if ssl_certfile and ssl_keyfile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=ssl_certfile, keyfile=ssl_keyfile)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server


def serve(controller, db, host="0.0.0.0", port=8080, static_dir=None,
          verbose=False, ssl_certfile=None, ssl_keyfile=None):
    server = create_server(controller, db, host=host, port=port,
                           static_dir=static_dir, verbose=verbose,
                           ssl_certfile=ssl_certfile, ssl_keyfile=ssl_keyfile)
    return server
