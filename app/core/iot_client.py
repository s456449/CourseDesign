# -*- coding: utf-8 -*-
"""TCP 8899 客户端：可断线重连、异步收帧、发送串口切换/控制/语音帧。"""

import socket
import threading
import time

from app.core.protocol import (
    FrameStream,
    build_control_frame,
    build_switch_frame,
    build_voice_frame,
)


class NotConnected(RuntimeError):
    pass


class IotClient(object):
    def __init__(self, host="127.0.0.1", port=8899, on_packet=None,
                 reconnect_interval=1.0, switch_on_connect=1):
        self.host = host
        self.port = int(port)
        self.on_packet = on_packet
        self.reconnect_interval = float(reconnect_interval)
        self.switch_on_connect = switch_on_connect

        self._sock = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stream = FrameStream()
        self._seq = 0
        self._running = False
        self._thread = None
        self._connected_event = threading.Event()

        self.last_error = None
        self.last_rx_ts = None
        self.rx_bytes = 0
        self.packets_total = 0
        self.tx_frames = 0
        self._last_connect_ts = None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, name="iot-client")
        self._thread.daemon = True
        self._thread.start()

    def stop(self, timeout=2.0):
        self._running = False
        self._close_socket()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout)
        self._thread = None

    # 兼容语义：关闭
    close = stop

    def wait_connected(self, timeout=3.0):
        if timeout is None:
            self._connected_event.wait()
            return self.connected
        return self._connected_event.wait(timeout) and self.connected

    @property
    def connected(self):
        with self._state_lock:
            return self._sock is not None and self._connected_event.is_set()

    def status(self):
        with self._state_lock:
            return {
                "connected": self._sock is not None and self._connected_event.is_set(),
                "host": self.host,
                "port": self.port,
                "last_error": self.last_error,
                "last_rx_ts": self.last_rx_ts,
                "rx_bytes": self.rx_bytes,
                "packets_total": self.packets_total,
                "tx_frames": self.tx_frames,
            }

    # ------------------------------------------------------------------
    # 发送
    # ------------------------------------------------------------------
    def next_seq(self):
        with self._state_lock:
            self._seq = (self._seq + 1) & 0xFF
            return self._seq

    def send_frame(self, frame, seq=None):
        if isinstance(frame, dict):
            frame = frame["raw"]
        with self._send_lock:
            sock = self._sock
            if sock is None:
                raise NotConnected("8899 未连接")
            try:
                sock.sendall(frame)
            except OSError as exc:
                self.last_error = "send: %s" % exc
                self._drop_socket(sock)
                raise NotConnected(str(exc))
            self.tx_frames += 1

    def send_switch(self, module, seq=None):
        seq = self.next_seq() if seq is None else seq
        self.send_frame(build_switch_frame(module, seq))
        return seq

    def send_control(self, protocol, sensor_id, index, value, seq=None):
        seq = self.next_seq() if seq is None else seq
        self.send_frame(build_control_frame(protocol, sensor_id, index, value, seq))
        return seq

    def send_voice(self, value=1, seq=None):
        seq = self.next_seq() if seq is None else seq
        self.send_frame(build_voice_frame(seq=seq, value=value))
        return seq

    # ------------------------------------------------------------------
    # 接收线程
    # ------------------------------------------------------------------
    def _run(self):
        while self._running:
            try:
                self._connect_once()
                if self.switch_on_connect is not None:
                    try:
                        self.send_switch(self.switch_on_connect)
                    except NotConnected:
                        pass
                while self._running:
                    sock = self._sock
                    if sock is None:
                        break
                    try:
                        data = sock.recv(4096)
                    except socket.timeout:
                        continue
                    except OSError as exc:
                        self.last_error = "recv: %s" % exc
                        self._drop_socket(sock)
                        break
                    if not data:
                        self.last_error = "连接被对端关闭"
                        self._drop_socket(sock)
                        break
                    self._handle_data(data)
            except Exception as exc:  # 保证接收线程不因单次错误退出
                self.last_error = "connect: %s" % exc
                self._set_disconnected()
            if not self._running:
                break
            time.sleep(self.reconnect_interval)
        self._set_disconnected()

    def _connect_once(self):
        self._set_disconnected()
        sock = socket.create_connection((self.host, self.port), timeout=2.0)
        sock.settimeout(1.0)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with self._state_lock:
            self._sock = sock
            self._stream = FrameStream()
            self._connected_event.set()
            self.last_error = None
            self._last_connect_ts = time.time()

    def _handle_data(self, data):
        with self._state_lock:
            self.rx_bytes += len(data)
            self.last_rx_ts = time.time()
        try:
            packets = self._stream.feed(data)
        except Exception as exc:
            self.last_error = "parse: %s" % exc
            packets = []
        for packet in packets:
            self.packets_total += 1
            callback = self.on_packet
            if callback is not None:
                try:
                    callback(packet)
                except Exception as exc:
                    self.last_error = "on_packet: %s" % exc

    def _close_socket(self):
        with self._state_lock:
            sock = self._sock
            self._sock = None
            self._connected_event.clear()
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def _drop_socket(self, sock):
        with self._state_lock:
            if self._sock is sock:
                self._sock = None
                self._connected_event.clear()
        try:
            sock.close()
        except OSError:
            pass

    def _set_disconnected(self):
        with self._state_lock:
            self._sock = None
            self._connected_event.clear()
