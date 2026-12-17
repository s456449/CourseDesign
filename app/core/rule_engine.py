# -*- coding: utf-8 -*-
"""规则引擎：自动照明、烟雾报警、场景模式。

纯 Python，不依赖网络/Qt，便于单元测试。
命令以 dict 返回，由 AppController 统一翻译成 8899 控制帧。
"""

import copy
import time


def _cmd(target, action, source, reason, value=None):
    return {
        "target": target,
        "action": action,
        "value": value,
        "source": source,
        "reason": reason,
    }


class RuleEngine(object):
    SCENES = ("home", "away", "manual")

    def __init__(self, settings=None, now=None):
        now = time.time() if now is None else now
        settings = settings or {}
        self.scene = "home"
        self.auto_feature_enabled = True
        self.auto_lighting = True
        self.stale_seconds = 30
        self.light_on_threshold = 800
        self.light_off_threshold = 1000
        self.confirm_samples = 3
        self.off_delay_seconds = 60
        self.manual_pause_seconds = 300
        self.home_color = [255, 204, 128]
        self.smoke_threshold = 1000
        self.clear_hysteresis = 100
        self.debounce_samples = 3
        self.fan_linkage = True

        self._light_raw = None
        self._human = None
        self._light_ts = None
        self._human_ts = None
        self._last_human_seen = None
        self.light_confirm = 0
        self.manual_pause_until = 0.0
        self.light_on = False

        self._smoke_raw = None
        self._smoke_ts = None
        self.smoke_above_count = 0
        self.smoke_below_count = 0
        self.alarm_active = False
        self.alarm_muted = False
        self.fan_on = False
        self.buzzer_on = False
        self.alarm_started_at = None
        self.alarm_cleared_at = None

        self.apply_settings(settings, now=now)

    # ------------------------------------------------------------------
    # 配置
    # ------------------------------------------------------------------
    def apply_settings(self, settings, now=None):
        now = time.time() if now is None else now
        settings = settings or {}
        runtime = settings.get("runtime", {})
        if "stale_seconds" in runtime:
            self.stale_seconds = float(runtime["stale_seconds"])
        auto = settings.get("auto_lighting", {})
        if "enabled" in auto:
            self.auto_feature_enabled = bool(auto["enabled"])
        for key, target, cast in (
            ("light_on_threshold", "light_on_threshold", float),
            ("light_off_threshold", "light_off_threshold", float),
            ("confirm_samples", "confirm_samples", int),
            ("off_delay_seconds", "off_delay_seconds", float),
            ("manual_pause_seconds", "manual_pause_seconds", float),
        ):
            if key in auto:
                setattr(self, target, cast(auto[key]))
        if "home_color" in auto:
            color = auto["home_color"]
            if isinstance(color, (list, tuple)) and len(color) == 3:
                self.home_color = [max(0, min(255, int(x))) for x in color]
        alarm = settings.get("alarm", {})
        for key in ("smoke_threshold", "clear_hysteresis", "debounce_samples"):
            if key in alarm:
                setattr(self, key, float(alarm[key]) if key != "debounce_samples" else int(alarm[key]))
        if "fan_linkage" in alarm:
            self.fan_linkage = bool(alarm["fan_linkage"])
        # 约束：阈值/采样数必须合法
        if self.light_off_threshold < self.light_on_threshold:
            self.light_off_threshold = self.light_on_threshold
        if self.confirm_samples < 1:
            self.confirm_samples = 1
        if self.debounce_samples < 1:
            self.debounce_samples = 1
        if self.clear_hysteresis < 0:
            self.clear_hysteresis = 0
        if self.auto_feature_enabled and self.scene == "home" and self.manual_pause_until <= now:
            self.auto_lighting = True
        if not self.auto_feature_enabled:
            self.auto_lighting = False
        return self.thresholds()

    def thresholds(self):
        return {
            "auto_lighting": {
                "enabled": self.auto_feature_enabled,
                "light_on_threshold": self.light_on_threshold,
                "light_off_threshold": self.light_off_threshold,
                "confirm_samples": self.confirm_samples,
                "off_delay_seconds": self.off_delay_seconds,
                "manual_pause_seconds": self.manual_pause_seconds,
                "home_color": list(self.home_color),
            },
            "alarm": {
                "smoke_threshold": self.smoke_threshold,
                "clear_hysteresis": self.clear_hysteresis,
                "debounce_samples": self.debounce_samples,
                "fan_linkage": self.fan_linkage,
            },
        }

    # ------------------------------------------------------------------
    # 传感器输入
    # ------------------------------------------------------------------
    def on_sensor(self, role, data, now=None):
        now = time.time() if now is None else now
        data = data or {}
        commands = []
        if role == "light_human":
            if "light_raw" in data:
                self._light_raw = float(data["light_raw"])
                self._light_ts = now
            if "human" in data:
                self._human = 1 if data["human"] else 0
                self._human_ts = now
            commands.extend(self._evaluate_auto(now))
        elif role == "smoke":
            if "smoke_raw" in data:
                self._smoke_raw = float(data["smoke_raw"])
                self._smoke_ts = now
                commands.extend(self._evaluate_alarm(now))
        return commands

    def tick(self, now=None):
        now = time.time() if now is None else now
        commands = []
        commands.extend(self._evaluate_auto(now))
        return commands

    # ------------------------------------------------------------------
    # 自动照明
    # ------------------------------------------------------------------
    def _data_fresh(self, now):
        if self._light_raw is None or self._human is None:
            return False
        if self._light_ts is None or self._human_ts is None:
            return False
        return ((now - self._light_ts) <= self.stale_seconds and
                (now - self._human_ts) <= self.stale_seconds)

    def _evaluate_auto(self, now):
        commands = []
        if not self._data_fresh(now):
            self.light_confirm = 0
            return commands
        if self.scene != "home" or not self.auto_lighting:
            self.light_confirm = 0
            return commands
        if now < self.manual_pause_until:
            self.light_confirm = 0
            return commands

        if not self.light_on:
            if self._human == 1 and self._light_raw < self.light_on_threshold:
                self.light_confirm += 1
                if self.light_confirm >= self.confirm_samples:
                    self.light_on = True
                    self.light_confirm = 0
                    self._last_human_seen = now
                    commands.append(_cmd(
                        "rgb_light", "on", "auto",
                        "有人且光照低于开灯阈值（连续 %d 次）" % self.confirm_samples,
                        value=list(self.home_color)))
            else:
                self.light_confirm = 0
            return commands

        # 灯已开
        if self._human == 1:
            self._last_human_seen = now
        if self._light_raw > self.light_off_threshold:
            self.light_on = False
            self.light_confirm = 0
            self._last_human_seen = None
            commands.append(_cmd(
                "rgb_light", "off", "auto",
                "光照高于关灯阈值（回差）"))
            return commands
        if self._human == 0:
            if self._last_human_seen is None:
                self._last_human_seen = now
            if (now - self._last_human_seen) >= self.off_delay_seconds:
                self.light_on = False
                self.light_confirm = 0
                self._last_human_seen = None
                commands.append(_cmd(
                    "rgb_light", "off", "auto",
                    "无人持续 %d 秒" % int(self.off_delay_seconds)))
        return commands

    def note_manual_light(self, now=None):
        """手动/语音/网页改变灯光后，暂停自动照明一段时间。"""
        now = time.time() if now is None else now
        self.manual_pause_until = now + self.manual_pause_seconds
        self.light_confirm = 0
        self._last_human_seen = now

    # ------------------------------------------------------------------
    # 烟雾/可燃气体报警
    # ------------------------------------------------------------------
    def _evaluate_alarm(self, now):
        commands = []
        if self._smoke_raw is None or self._smoke_ts is None:
            return commands
        if (now - self._smoke_ts) > self.stale_seconds:
            # 数据过期冻结报警状态，不自动判定安全
            return commands
        raw = self._smoke_raw
        if raw > self.smoke_threshold:
            self.smoke_above_count += 1
            self.smoke_below_count = 0
        elif raw < (self.smoke_threshold - self.clear_hysteresis):
            self.smoke_below_count += 1
            self.smoke_above_count = 0
        else:
            self.smoke_above_count = 0
            self.smoke_below_count = 0

        if not self.alarm_active:
            if self.smoke_above_count >= self.debounce_samples:
                self.alarm_active = True
                self.alarm_muted = False
                self.alarm_started_at = now
                self.alarm_cleared_at = None
                if not self.buzzer_on:
                    self.buzzer_on = True
                    commands.append(_cmd(
                        "buzzer", "on", "alarm",
                        "烟雾/可燃气体超过阈值 %.1f" % self.smoke_threshold))
                if self.fan_linkage and not self.fan_on:
                    self.fan_on = True
                    commands.append(_cmd(
                        "fan", "on", "alarm", "烟雾/可燃气体报警联动排风"))
        else:
            if self.smoke_below_count >= self.debounce_samples:
                self.alarm_active = False
                self.alarm_muted = False
                self.alarm_cleared_at = now
                self.smoke_above_count = 0
                self.smoke_below_count = 0
                if self.buzzer_on:
                    self.buzzer_on = False
                    commands.append(_cmd(
                        "buzzer", "off", "alarm",
                        "烟雾/可燃气体恢复正常并防抖确认"))
                if self.fan_on:
                    self.fan_on = False
                    commands.append(_cmd(
                        "fan", "off", "alarm", "报警解除，关闭联动排风"))
        return commands

    def acknowledge_alarm(self, now=None):
        """消音：只关闭蜂鸣器，报警状态保留到条件解除。"""
        now = time.time() if now is None else now
        commands = []
        if self.alarm_active and not self.alarm_muted:
            self.alarm_muted = True
            if self.buzzer_on:
                self.buzzer_on = False
                commands.append(_cmd(
                    "buzzer", "off", "manual", "人工消音，报警状态保留"))
        return commands

    def alarm_status(self, now=None):
        now = time.time() if now is None else now
        stale = (self._smoke_ts is None or
                 (now - self._smoke_ts) > self.stale_seconds)
        if self.alarm_active:
            state = "alarm"
            message = ("报警（已消音）" if self.alarm_muted else "报警") if not stale else "报警（传感器数据过期）"
        else:
            state = "normal" if not stale else "stale"
            message = "正常" if not stale else "数据过期，安全状态冻结"
        return {
            "active": bool(self.alarm_active),
            "muted": bool(self.alarm_muted),
            "state": state,
            "message": message,
            "value": self._smoke_raw,
            "threshold": self.smoke_threshold,
            "hysteresis": self.clear_hysteresis,
            "debounce_samples": self.debounce_samples,
            "above_count": self.smoke_above_count,
            "below_count": self.smoke_below_count,
            "stale": bool(stale),
            "updated_at": self._smoke_ts,
            "started_at": self.alarm_started_at,
            "cleared_at": self.alarm_cleared_at,
        }

    # ------------------------------------------------------------------
    # 场景
    # ------------------------------------------------------------------
    def set_scene(self, scene, now=None):
        now = time.time() if now is None else now
        scene = str(scene)
        if scene not in self.SCENES:
            raise ValueError("scene must be one of %s" % (self.SCENES,))
        commands = []
        self.scene = scene
        self.manual_pause_until = 0.0
        self.light_confirm = 0
        if scene == "home":
            self.auto_lighting = bool(self.auto_feature_enabled)
            self.light_on = True
            self._last_human_seen = now
            commands.append(_cmd(
                "rgb_light", "on", "scene", "回家模式：打开灯光",
                value=list(self.home_color)))
            if not self.alarm_active:
                if self.fan_on:
                    self.fan_on = False
                    commands.append(_cmd(
                        "fan", "off", "scene", "回家模式：关闭风扇"))
                if self.buzzer_on:
                    self.buzzer_on = False
                    commands.append(_cmd(
                        "buzzer", "off", "scene", "回家模式：关闭蜂鸣器"))
        elif scene == "away":
            self.auto_lighting = False
            if self.light_on:
                self.light_on = False
                commands.append(_cmd(
                    "rgb_light", "off", "scene", "离家模式：关闭灯光"))
            self._last_human_seen = None
            if not self.alarm_active:
                if self.fan_on:
                    self.fan_on = False
                    commands.append(_cmd(
                        "fan", "off", "scene", "离家模式：关闭风扇"))
                if self.buzzer_on:
                    self.buzzer_on = False
                    commands.append(_cmd(
                        "buzzer", "off", "scene", "离家模式：关闭蜂鸣器"))
        else:  # manual
            self.auto_lighting = False
            # 手动模式不主动改设备；环境报警仍生效
        return commands

    def set_auto_lighting(self, enabled, now=None):
        """显式开启/暂停自动照明（只影响 home 场景）。"""
        now = time.time() if now is None else now
        self.auto_lighting = bool(enabled) and self.auto_feature_enabled and self.scene == "home"
        self.light_confirm = 0
        if self.auto_lighting:
            self.manual_pause_until = 0.0
            self._last_human_seen = now
        return self.auto_lighting

    # ------------------------------------------------------------------
    # 反馈同步 / 状态
    # ------------------------------------------------------------------
    def sync_actuator(self, role, on=None, rgb=None, now=None):
        if role == "rgb_light":
            if rgb is not None:
                self.light_on = bool(any(rgb))
            elif on is not None:
                self.light_on = bool(on)
        elif role == "fan" and on is not None:
            self.fan_on = bool(on)
        elif role == "buzzer" and on is not None:
            self.buzzer_on = bool(on)

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        return {
            "scene": self.scene,
            "auto_lighting": bool(self.auto_lighting),
            "manual_pause_until": self.manual_pause_until,
            "manual_paused": now < self.manual_pause_until,
            "light_on": bool(self.light_on),
            "light_raw": self._light_raw,
            "human": self._human,
            "fan_on": bool(self.fan_on),
            "buzzer_on": bool(self.buzzer_on),
            "alarm": self.alarm_status(now),
        }
