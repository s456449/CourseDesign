# -*- coding: utf-8 -*-
"""SQLite 持久化：采样历史、事件、运行期阈值。"""

import json
import os
import sqlite3
import threading
import time


class Database(object):
    def __init__(self, path, retention_days=30, max_samples=200000):
        self.path = path
        self.retention_days = float(retention_days)
        self.max_samples = int(max_samples)
        self._lock = threading.RLock()
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._inserts = 0
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS samples ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "ts REAL NOT NULL, role TEXT NOT NULL, data TEXT NOT NULL)")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_samples_role_ts "
                "ON samples(role, ts)")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS events ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "ts REAL NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL)")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS settings ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)")
            self._conn.commit()

    def close(self):
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except sqlite3.Error:
                pass

    def add_sample(self, role, data, ts=None):
        ts = time.time() if ts is None else float(ts)
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                "INSERT INTO samples(ts, role, data) VALUES (?, ?, ?)",
                (ts, str(role), payload))
            self._conn.commit()
            self._inserts += 1
            if self._inserts % 200 == 0:
                self._prune_locked()
        return ts

    def add_samples(self, rows):
        """rows: [(ts, role, data_dict), ...] 批量写入，减少 fsync 次数。"""
        if not rows:
            return 0
        encoded = []
        for ts, role, data in rows:
            encoded.append((float(ts), str(role),
                            json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
        with self._lock:
            self._conn.executemany(
                "INSERT INTO samples(ts, role, data) VALUES (?, ?, ?)", encoded)
            self._conn.commit()
            self._inserts += len(encoded)
            if self._inserts % 200 < len(encoded) or self._inserts % 200 == 0:
                self._prune_locked()
        return len(encoded)

    def _prune_locked(self):
        cutoff = time.time() - self.retention_days * 86400.0
        self._conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        row = self._conn.execute("SELECT COUNT(*) AS n FROM samples").fetchone()
        if row and row["n"] > self.max_samples:
            excess = row["n"] - self.max_samples
            self._conn.execute(
                "DELETE FROM samples WHERE id IN ("
                "SELECT id FROM samples ORDER BY id ASC LIMIT ?)", (excess,))
        self._conn.commit()

    def recent_samples(self, role=None, since=None, limit=2000):
        limit = max(1, min(int(limit), 5000))
        sql = "SELECT ts, role, data FROM samples"
        args = []
        clauses = []
        if role:
            clauses.append("role = ?")
            args.append(role)
        if since is not None:
            clauses.append("ts >= ?")
            args.append(float(since))
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        out = []
        for row in reversed(rows):
            try:
                data = json.loads(row["data"])
            except (TypeError, ValueError):
                data = {}
            out.append({"ts": row["ts"], "role": row["role"], "data": data})
        return out

    def add_event(self, kind, data, ts=None):
        ts = time.time() if ts is None else float(ts)
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                "INSERT INTO events(ts, kind, data) VALUES (?, ?, ?)",
                (ts, str(kind), payload))
            self._conn.commit()

    def recent_events(self, limit=100):
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, kind, data FROM events ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
        out = []
        for row in reversed(rows):
            try:
                data = json.loads(row["data"])
            except (TypeError, ValueError):
                data = {}
            out.append({"ts": row["ts"], "type": row["kind"], "data": data})
        return out

    def set_setting(self, key, value, ts=None):
        ts = time.time() if ts is None else float(ts)
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                # 不用 UPSERT（Ubuntu 16.04 的 SQLite 3.11 不支持）
                "INSERT OR REPLACE INTO settings(key, value, updated_at) "
                "VALUES (?, ?, ?)",
                (str(key), payload, ts))
            self._conn.commit()

    def get_setting(self, key, default=None):
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key = ?", (str(key),)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return default
