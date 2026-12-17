# -*- coding: utf-8 -*-
"""配置加载：config/settings.json 与 config/devices.json。

运行期阈值修改保存在 SQLite settings 表，不直接改写仓库内的 JSON。
"""

import copy
import json
import os


DEFAULT_SETTINGS = {
    "iot": {
        "host": "127.0.0.1",
        "port": 8899,
        "reconnect_seconds": 2.0,
        "switch_wait_seconds": 0.3,
    },
    "web": {"host": "0.0.0.0", "port": 8080, "token": ""},
    "runtime": {
        "stale_seconds": 30,
        "tick_seconds": 1.0,
        "sample_interval_seconds": 2.0,
        "retention_days": 30,
        "max_samples": 200000,
    },
    "auto_lighting": {
        "enabled": True,
        "light_on_threshold": 800,
        "light_off_threshold": 1000,
        "confirm_samples": 3,
        "off_delay_seconds": 60,
        "manual_pause_seconds": 300,
        "home_color": [255, 204, 128],
    },
    "alarm": {
        "smoke_threshold": 1000,
        "clear_hysteresis": 100,
        "debounce_samples": 3,
        "fan_linkage": True,
    },
    "voice": {
        "module": 3,
        "timeout_seconds": 15,
        "stop_on_result": True,
    },
}

DEFAULT_DEVICES = {"sensors": {}, "actuators": {}}


def _deep_merge(base, override):
    """递归合并字典；返回新字典，不修改入参。"""
    result = copy.deepcopy(base)
    if not isinstance(override, dict):
        return result
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _read_json(path, default):
    if not os.path.exists(path):
        return copy.deepcopy(default)
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data


def project_root():
    # app/config.py -> app -> 仓库根
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_settings(path=None):
    path = path or os.path.join(project_root(), "config", "settings.json")
    return _deep_merge(DEFAULT_SETTINGS, _read_json(path, {}))


def load_devices(path=None):
    path = path or os.path.join(project_root(), "config", "devices.json")
    data = _read_json(path, DEFAULT_DEVICES)
    if not isinstance(data, dict):
        data = copy.deepcopy(DEFAULT_DEVICES)
    data.setdefault("sensors", {})
    data.setdefault("actuators", {})
    return data


def load_config(base_dir=None):
    """加载配置，返回 dict：base_dir / settings / devices。"""
    root = base_dir or project_root()
    return {
        "base_dir": root,
        "settings": load_settings(os.path.join(root, "config", "settings.json")),
        "devices": load_devices(os.path.join(root, "config", "devices.json")),
    }
