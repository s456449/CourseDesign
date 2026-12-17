(function () {
  "use strict";

  var lastEventId = 0;
  var status = null;
  var thresholdsInitialized = false;
  var thresholdsDirty = false;
  var toastTimer = null;
  var historyCache = {};
  var currentScene = "";
  var voiceSource = "browser";
  var recognition = null;
  var browserListening = false;
  var browserVoiceTimer = null;
  var browserVoiceMessage = "";

  var SCENE_NAMES = { home: "回家模式", away: "离家模式", manual: "手动模式" };
  var TARGET_NAMES = {
    rgb_light: "RGB 灯", fan: "风扇", buzzer: "蜂鸣器", seven_segment: "数码管"
  };
  var ACTION_NAMES = { on: "开启", off: "关闭", set: "设置" };
  var SOURCE_NAMES = { web: "网页", voice: "语音", scene: "场景", auto: "自动", manual: "手动" };
  var EVENT_TAG = {
    connection: { label: "连接", cls: "connection" },
    error: { label: "错误", cls: "alarm" },
    command: { label: "控制", cls: "command" },
    scene: { label: "场景", cls: "scene" },
    thresholds: { label: "阈值", cls: "thresholds" },
    alarm: { label: "报警", cls: "alarm" },
    voice: { label: "语音", cls: "voice" }
  };
  var SHOWN_EVENTS = {
    connection: 1, error: 1, command: 1, scene: 1,
    thresholds: 1, alarm: 1, voice: 1
  };

  function $(id) { return document.getElementById(id); }

  function setText(id, text) {
    var el = $(id);
    if (el) { el.textContent = text; }
  }

  function pad2(n) { return n < 10 ? "0" + n : String(n); }

  function formatTime(ts) {
    if (!ts) { return "--:--:--"; }
    var d = new Date(ts * 1000);
    return pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }

  function formatHHMM(ms) {
    var d = new Date(ms);
    return pad2(d.getHours()) + ":" + pad2(d.getMinutes());
  }

  function ageText(seconds) {
    if (seconds === null || seconds === undefined) { return ""; }
    if (seconds < 1) { return "刚刚"; }
    if (seconds < 60) { return Math.round(seconds) + " 秒前"; }
    if (seconds < 3600) { return Math.round(seconds / 60) + " 分钟前"; }
    return Math.round(seconds / 3600) + " 小时前";
  }

  function fmtNum(value, decimals) {
    if (value === null || value === undefined || isNaN(Number(value))) { return "--"; }
    return Number(value).toFixed(decimals);
  }

  function showToast(message, type) {
    var el = $("toast");
    if (!el) { return; }
    el.textContent = message;
    el.className = "toast" + (type ? " " + type : "");
    if (toastTimer) { window.clearTimeout(toastTimer); }
    toastTimer = window.setTimeout(function () {
      el.className = "toast hidden";
    }, 3600);
  }

  function api(path, options) {
    options = options || {};
    var opts = { method: options.method || "GET", headers: {} };
    if (options.body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(options.body);
    }
    return fetch(path, opts).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        if (text) {
          try { data = JSON.parse(text); } catch (err) { data = { error: text }; }
        }
        if (!res.ok) {
          throw new Error((data && data.error) || ("请求失败：HTTP " + res.status));
        }
        return data || {};
      });
    });
  }

  function setChip(id, text, cls) {
    var el = $(id);
    if (!el) { return; }
    el.textContent = text;
    el.className = "chip" + (cls ? " " + cls : "");
  }

  function setControlsEnabled(enabled) {
    var nodes = document.querySelectorAll("[data-needs-conn]");
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].disabled = !enabled;
    }
    var presets = document.querySelectorAll(".preset");
    for (var j = 0; j < presets.length; j++) {
      presets[j].disabled = !enabled;
    }
  }

  function renderOffline(message) {
    var badge = $("connBadge");
    if (badge) { badge.className = "conn-badge offline"; }
    setText("connText", "服务不可用");
    setText("connDetail", message || "无法连接本机 Web 服务");
    setControlsEnabled(false);
  }

  function renderHeader(s) {
    var c = s.connection || {};
    var badge = $("connBadge");
    if (c.connected) {
      if (badge) { badge.className = "conn-badge online"; }
      setText("connText", "8899 已连接");
      if (c.last_frame_at) {
        setText("connDetail", "最近数据帧 " + formatTime(c.last_frame_at));
      } else {
        setText("connDetail", "已连接，等待数据帧");
      }
    } else {
      if (badge) { badge.className = "conn-badge offline"; }
      setText("connText", "8899 未连接");
      setText("connDetail", c.last_error || "正在自动重连…");
    }
    setControlsEnabled(!!c.connected);
  }

  function setBadge(id, sensor) {
    var el = $(id);
    if (!el) { return; }
    el.className = "status-dot";
    if (!sensor || !sensor.updated_at) {
      el.title = "暂无数据";
      return;
    }
    if (sensor.stale) {
      el.className = "status-dot stale";
      el.title = "数据已过期 " + Math.round(sensor.age) + " 秒";
    } else {
      el.className = "status-dot ok";
      el.title = "数据更新于 " + formatTime(sensor.updated_at);
    }
  }

  function sensorTime(sensor) {
    if (!sensor || !sensor.updated_at) { return "等待数据"; }
    if (sensor.stale) {
      return "已过期 · 最后更新 " + formatTime(sensor.updated_at);
    }
    return "更新于 " + formatTime(sensor.updated_at) + " · " + ageText(sensor.age);
  }

  function cardStale(id, sensor) {
    var el = $(id);
    if (el) { el.classList.toggle("stale", !sensor || !sensor.updated_at || !!sensor.stale); }
  }

  function renderSensors(s) {
    var sensors = s.sensors || {};
    var th = sensors.temperature_humidity;
    var td = (th && th.data) || {};
    setText("tempValue", th && th.updated_at ? fmtNum(td.temperature, 1) : "--");
    setText("humValue", th && th.updated_at ? fmtNum(td.humidity, 1) : "--");
    setText("timeTemp", sensorTime(th));
    setText("timeHum", sensorTime(th));
    setBadge("badgeTemp", th);
    setBadge("badgeHum", th);
    cardStale("cardTemp", th);
    cardStale("cardHum", th);

    var lh = sensors.light_human;
    var ld = (lh && lh.data) || {};
    setText("lightValue", lh && lh.updated_at && ld.light_raw !== undefined
      ? String(Math.round(ld.light_raw)) : "--");
    setText("timeLight", sensorTime(lh));
    setBadge("badgeLight", lh);
    cardStale("cardLight", lh);
    if (lh && lh.updated_at && ld.human !== undefined) {
      setText("humanValue", Number(ld.human) ? "有人" : "无人");
      setText("humanUnit", "PIR · 0 / 1");
    } else {
      setText("humanValue", "--");
      setText("humanUnit", "PIR · 0 / 1");
    }
    setText("timeHuman", sensorTime(lh));
    setBadge("badgeHuman", lh);
    cardStale("cardHuman", lh);

    var sm = sensors.smoke;
    var sd = (sm && sm.data) || {};
    setText("smokeValue", sm && sm.updated_at && sd.smoke_raw !== undefined
      ? String(Math.round(sd.smoke_raw)) : "--");
    setText("timeSmoke", sensorTime(sm));
    setBadge("badgeSmoke", sm);
    cardStale("cardSmoke", sm);

    var us = sensors.ultrasonic;
    var ud = (us && us.data) || {};
    setText("distanceValue", us && us.updated_at && ud.distance_cm !== undefined
      ? fmtNum(ud.distance_cm, 1) : "--");
    setText("timeDistance", sensorTime(us));
    setBadge("badgeDistance", us);
    cardStale("cardDistance", us);
  }

  function actuatorSuffix(a) {
    if (a && a.updated_at && !a.confirmed) { return "（已发送，待回读）"; }
    return "";
  }

  function renderActuators(s) {
    var actuators = s.actuators || {};
    var rgb = actuators.rgb_light;
    var rgbColor = (rgb && rgb.rgb && rgb.rgb.length === 3) ? rgb.rgb : [0, 0, 0];
    var preview = $("rgbPreview");
    if (preview) {
      preview.style.background = rgb && rgb.on
        ? "rgb(" + rgbColor.join(",") + ")"
        : "#1e293b";
    }
    if (!rgb || !rgb.updated_at) {
      setText("rgbText", "—");
    } else {
      setText("rgbText", (rgb.on ? "开 · " + rgbColor.join(",") : "关") + actuatorSuffix(rgb));
    }

    var fan = actuators.fan;
    if (!fan || !fan.updated_at) {
      setText("fanState", "—");
      setText("fanNote", "未观察到可靠状态回读，显示为最后指令。");
    } else {
      setText("fanState", (fan.on ? "开" : "关") + actuatorSuffix(fan));
      setText("fanNote", "未观察到可靠状态回读；当前显示最后指令" +
        (fan.source ? "（来源：" + (SOURCE_NAMES[fan.source] || fan.source) + "）" : "") + "。");
    }

    var buzzer = actuators.buzzer;
    if (!buzzer || !buzzer.updated_at) {
      setText("buzzerState", "—");
      setText("buzzerNote", "状态回读 0x00/0x40；报警状态下请优先使用“消音”。");
    } else {
      setText("buzzerState", (buzzer.on ? "响" : "停") + actuatorSuffix(buzzer));
      setText("buzzerNote", "状态回读 0x00/0x40；报警状态下请优先使用“消音”。");
    }

    var seg = actuators.seven_segment;
    if (!seg || !seg.updated_at) {
      setText("segState", "—");
    } else {
      var shown = seg.display !== "" && seg.display !== null && seg.display !== undefined
        ? seg.display : (seg.value !== null && seg.value !== undefined ? String(seg.value) : "—");
      setText("segState", shown + actuatorSuffix(seg));
    }
  }

  function renderEngine(s) {
    var e = s.engine || {};
    var scenes = document.querySelectorAll("[data-scene]");
    for (var i = 0; i < scenes.length; i++) {
      scenes[i].classList.toggle("active", scenes[i].getAttribute("data-scene") === e.scene);
    }
    currentScene = e.scene || "";
    setText("sceneState", SCENE_NAMES[e.scene] || "—");
    var autoText;
    if (!e.auto_feature_enabled) {
      autoText = "主开关已禁用";
    } else if (e.auto_lighting) {
      autoText = "已开启";
    } else if (e.scene === "manual") {
      autoText = "已关闭（手动模式）";
    } else {
      autoText = "已关闭";
    }
    setText("autoLightState", autoText);
    var autoBtn = $("autoToggle");
    if (autoBtn) {
      autoBtn.textContent = e.auto_lighting ? "自动照明/开" : "自动照明/关";
      autoBtn.classList.toggle("btn-primary", !!e.auto_lighting);
      autoBtn.disabled = !e.auto_feature_enabled || !(s.connection && s.connection.connected);
      autoBtn.title = e.auto_feature_enabled
        ? "点击切换自动照明；手动开灯会自动切到“关”，手动关灯会自动切回“开”"
        : "需先在阈值设置中启用自动照明";
    }

    var alarm = e.alarm || {};
    var active = !!alarm.active;
    var stateText = active ? "报警中" : (alarm.stale ? "数据过期" : "正常");
    var stateClass = active ? "danger" : (alarm.stale ? "warn" : "ok");
    setChip("alarmState", stateText, stateClass);
    setText("alarmSmokeValue", alarm.value !== null && alarm.value !== undefined
      ? String(Math.round(alarm.value)) : "--");
    setText("alarmThreshold", alarm.threshold !== null && alarm.threshold !== undefined
      ? String(Math.round(alarm.threshold)) : "--");
    var card = $("alarmCard");
    if (card) { card.classList.toggle("alerting", active); }

    var banner = $("alarmBanner");
    if (banner) { banner.classList.toggle("hidden", !active); }
    if (active) {
      var text = alarm.message || "检测到烟雾/可燃气体异常";
      if (s.alert && s.alert.muted) { text += "（已消音）"; }
      if (alarm.value !== null && alarm.value !== undefined) {
        text += "　当前 ADC " + Math.round(alarm.value) + " / 阈值 " + Math.round(alarm.threshold);
      }
      setText("alarmBannerText", text);
    }

    var alert = s.alert || {};
    var modal = $("alarmModal");
    if (active && !alert.dismissed) {
      setText("modalText", alert.message || alarm.message || "检测到异常，请立即通风并检查气源。");
      setText("modalValue", alarm.value !== null && alarm.value !== undefined
        ? String(Math.round(alarm.value)) : "--");
      setText("modalThreshold", alarm.threshold !== null && alarm.threshold !== undefined
        ? String(Math.round(alarm.threshold)) : "--");
      if (modal) { modal.classList.remove("hidden"); }
    } else if (modal) {
      modal.classList.add("hidden");
    }
  }

  function renderVoice(s) {
    var v = s.voice || {};
    var btn = $("voiceBtn");
    var serverActive = !!v.active;
    if (voiceSource === "browser") {
      var browserActive = browserListening;
      setChip("voiceState", browserActive ? "聆听中" : "空闲", browserActive ? "ok" : "muted");
      if (btn) {
        btn.textContent = browserActive ? "停止语音识别" : "开始语音识别";
        btn.classList.toggle("recording", browserActive);
        btn.disabled = false;
      }
      var browserText;
      if (browserActive) {
        browserText = "正在聆听，请说出指令…";
      } else if (browserVoiceMessage) {
        browserText = browserVoiceMessage;
      } else {
        browserText = v.message || "等待语音指令…";
      }
      setText("voiceResult", browserText);
      return;
    }
    setChip("voiceState", serverActive ? "聆听中" : "空闲", serverActive ? "ok" : "muted");
    if (btn) {
      btn.textContent = serverActive ? "停止语音识别" : "开始语音识别";
      btn.classList.toggle("recording", serverActive);
      btn.disabled = !(s.connection && s.connection.connected);
    }
    var text = v.message || "等待语音指令…";
    if (serverActive && v.message) { text = v.message; }
    setText("voiceResult", text);
  }

  function speechRecognitionCtor() {
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }

  function updateVoiceHint() {
    var el = $("voiceSourceHint");
    if (!el) { return; }
    if (voiceSource === "browser") {
      if (!window.isSecureContext) {
        el.textContent = "当前页面不是安全上下文：请改用 https://<实验箱IP>:8443/ 打开并允许麦克风；也可切回“实验箱语音模块”。";
      } else if (!speechRecognitionCtor()) {
        el.textContent = "当前浏览器不支持 Web Speech API（建议 Chrome/Edge）；请切换为“实验箱语音模块”。";
      } else {
        el.textContent = "本机浏览器模式：使用当前电脑/手机的麦克风识别，结果通过同一 Web 服务下发；需要 HTTPS 与麦克风权限。";
      }
    } else {
      el.textContent = "实验箱模式：使用实验箱本地麦克风；点击后占用 8899 串口路由，每轮识别后自动切回无线。";
    }
  }

  function startBrowserVoice() {
    var Ctor = speechRecognitionCtor();
    if (!Ctor) {
      showToast("当前浏览器不支持 Web Speech API，请切换为实验箱语音模块", "error");
      return;
    }
    if (!window.isSecureContext) {
      showToast("浏览器语音需要 HTTPS 页面，请改用 https://<实验箱IP>:8443/ 后重试", "error");
      return;
    }
    if (browserListening) { return; }
    try {
      recognition = new Ctor();
    } catch (err) {
      showToast("无法创建浏览器语音识别：" + (err.message || err), "error");
      return;
    }
    var gotResult = false;
    recognition.lang = "zh-CN";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onstart = function () {
      browserListening = true;
      browserVoiceMessage = "";
      setChip("voiceState", "聆听中", "ok");
      setText("voiceResult", "正在聆听，请说出指令…");
      var btn = $("voiceBtn");
      if (btn) {
        btn.textContent = "停止语音识别";
        btn.classList.add("recording");
      }
    };

    recognition.onresult = function (ev) {
      var text = "";
      for (var i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal && ev.results[i][0]) {
          text += ev.results[i][0].transcript || "";
        }
      }
      if (!text) { return; }
      gotResult = true;
      browserListening = false;
      window.clearTimeout(browserVoiceTimer);
      browserVoiceMessage = "识别到：“" + text + "”，正在下发…";
      setChip("voiceState", "识别中", "ok");
      setText("voiceResult", browserVoiceMessage);
      try { recognition.stop(); } catch (err) { /* 忽略 */ }
      api("/api/voice/text", { method: "POST", body: { text: text } }).then(function (res) {
        browserVoiceMessage = "";
        if (res && res.matched) {
          showToast("语音识别：" + res.name + "（" + text + "）", "ok");
        } else {
          showToast("未识别：" + text, "error");
        }
        return refreshStatus();
      }).catch(function (err) {
        browserVoiceMessage = err.message || "语音指令下发失败";
        setText("voiceResult", browserVoiceMessage);
        showToast(browserVoiceMessage, "error");
        refreshStatus().catch(function () {});
      });
    };

    recognition.onerror = function (ev) {
      browserListening = false;
      window.clearTimeout(browserVoiceTimer);
      var message = "语音识别失败：" + ((ev && ev.error) || "未知错误");
      if (ev && (ev.error === "not-allowed" || ev.error === "service-not-allowed")) {
        message = "麦克风权限被拒绝（请允许麦克风，或切换为实验箱语音模块）";
      } else if (ev && ev.error === "no-speech") {
        message = "未检测到语音，请重试";
      } else if (ev && ev.error === "network") {
        message = "浏览器语音服务网络不可用，请重试或切换为实验箱语音模块";
      }
      browserVoiceMessage = message;
      setChip("voiceState", "空闲", "muted");
      var btn = $("voiceBtn");
      if (btn) { btn.textContent = "开始语音识别"; btn.classList.remove("recording"); }
      renderVoice(status || {});
      showToast(message, "error");
    };

    recognition.onend = function () {
      browserListening = false;
      window.clearTimeout(browserVoiceTimer);
      if (!browserVoiceMessage && !gotResult) {
        browserVoiceMessage = "未识别到语音，请重试";
      }
      var btn = $("voiceBtn");
      if (btn) { btn.textContent = "开始语音识别"; btn.classList.remove("recording"); }
      renderVoice(status || {});
    };

    browserVoiceMessage = "";
    try {
      recognition.start();
    } catch (err) {
      browserListening = false;
      showToast("无法启动浏览器语音：" + (err.message || err), "error");
      return;
    }
    browserVoiceTimer = window.setTimeout(function () {
      if (browserListening) {
        browserListening = false;
        browserVoiceMessage = "45 秒内未识别到语音，已停止，请重试";
        setText("voiceResult", browserVoiceMessage);
        setChip("voiceState", "空闲", "muted");
        try { recognition.abort(); } catch (err) { /* 忽略 */ }
        renderVoice(status || {});
        showToast("浏览器语音超时", "error");
      }
    }, 45000);
  }

  function stopBrowserVoice(silent) {
    window.clearTimeout(browserVoiceTimer);
    browserListening = false;
    if (recognition) {
      try { recognition.abort(); } catch (err) { /* 忽略 */ }
      recognition = null;
    }
    if (!silent) {
      browserVoiceMessage = "已停止语音识别";
      setText("voiceResult", browserVoiceMessage);
      setChip("voiceState", "空闲", "muted");
      var btn = $("voiceBtn");
      if (btn) {
        btn.textContent = "开始语音识别";
        btn.classList.remove("recording");
      }
      showToast("已停止语音识别", "ok");
    }
    renderVoice(status || {});
  }

  function render(s) {
    renderHeader(s);
    renderSensors(s);
    renderActuators(s);
    renderEngine(s);
    renderVoice(s);
    if (!thresholdsInitialized && s.thresholds) {
      fillThresholds();
      thresholdsInitialized = true;
    }
  }

  function refreshStatus() {
    return api("/api/status").then(function (s) {
      status = s;
      render(s);
      return s;
    }).catch(function (err) {
      renderOffline(err && err.message ? err.message : "无法连接 Web 服务");
      throw err;
    });
  }

  function postAction(path, body, successMessage) {
    if (status && status.connection && !status.connection.connected) {
      showToast("8899 未连接，暂不能下发控制", "error");
      return Promise.resolve();
    }
    return api(path, { method: "POST", body: body || {} }).then(function () {
      if (successMessage) { showToast(successMessage, "ok"); }
      return refreshStatus();
    }).catch(function (err) {
      showToast(err.message || "操作失败", "error");
    });
  }

  // ------------------------------------------------------------------
  // 场景 / 执行器 / 语音
  // ------------------------------------------------------------------
  function bindActions() {
    var scenes = document.querySelectorAll("[data-scene]");
    for (var i = 0; i < scenes.length; i++) {
      (function (btn) {
        btn.addEventListener("click", function () {
          var scene = btn.getAttribute("data-scene");
          postAction("/api/scene", { scene: scene },
            "已切换：" + (SCENE_NAMES[scene] || scene));
        });
      })(scenes[i]);
    }

    $("voiceBtn").addEventListener("click", function () {
      if (voiceSource === "browser") {
        if (browserListening) {
          stopBrowserVoice(false);
        } else {
          startBrowserVoice();
        }
        return;
      }
      var active = status && status.voice && status.voice.active;
      var path = active ? "/api/voice/stop" : "/api/voice/start";
      postAction(path, {}, active ? "已停止语音识别" : "语音识别已开启，请说出指令");
    });

    var sourceRadios = document.querySelectorAll('input[name="voiceSource"]');
    for (var r = 0; r < sourceRadios.length; r++) {
      sourceRadios[r].addEventListener("change", function (ev) {
        var next = ev.target.value;
        if (next === voiceSource) { return; }
        if (voiceSource === "browser") {
          browserVoiceMessage = "";
          stopBrowserVoice(true);
        } else if (status && status.voice && status.voice.active) {
          api("/api/voice/stop", { method: "POST", body: {} }).catch(function () {});
        }
        voiceSource = next;
        browserVoiceMessage = "";
        updateVoiceHint();
        if (status) { renderVoice(status); }
      });
    }

    $("autoToggle").addEventListener("click", function () {
      var enabled = !(status && status.engine && status.engine.auto_lighting);
      postAction("/api/auto_lighting", { enabled: enabled },
        enabled ? "自动照明已开启" : "自动照明已关闭");
    });

    $("rgbOn").addEventListener("click", function () {
      postAction("/api/actuator", {
        role: "rgb_light", action: "set", value: hexToRgb($("rgbColor").value)
      }, "RGB 灯已下发");
    });
    $("rgbOff").addEventListener("click", function () {
      postAction("/api/actuator", { role: "rgb_light", action: "off" }, "RGB 灯已关闭");
    });
    var presets = document.querySelectorAll(".preset");
    for (var j = 0; j < presets.length; j++) {
      (function (btn) {
        btn.addEventListener("click", function () {
          var parts = btn.getAttribute("data-color").split(",");
          var rgb = [Number(parts[0]), Number(parts[1]), Number(parts[2])];
          $("rgbColor").value = rgbToHex(rgb);
          $("rgbPreview").style.background = "rgb(" + rgb.join(",") + ")";
          postAction("/api/actuator", { role: "rgb_light", action: "set", value: rgb },
            "RGB 灯已设为 " + rgb.join(","));
        });
      })(presets[j]);
    }
    $("rgbColor").addEventListener("input", function () {
      $("rgbPreview").style.background = $("rgbColor").value;
    });

    $("fanOn").addEventListener("click", function () {
      postAction("/api/actuator", { role: "fan", action: "on" }, "风扇开启指令已发送");
    });
    $("fanOff").addEventListener("click", function () {
      postAction("/api/actuator", { role: "fan", action: "off" }, "风扇关闭指令已发送");
    });
    $("buzzerOn").addEventListener("click", function () {
      postAction("/api/actuator", { role: "buzzer", action: "on" }, "蜂鸣器响铃指令已发送");
    });
    $("buzzerOff").addEventListener("click", function () {
      postAction("/api/actuator", { role: "buzzer", action: "off" }, "蜂鸣器停止指令已发送");
    });
    $("segSet").addEventListener("click", function () {
      var raw = $("segValue").value;
      var n = Number(raw);
      if (!/^\d+$/.test(String(raw).trim()) || n < 0 || n > 99) {
        showToast("数码管请输入 0～99 的整数", "error");
        $("segValue").focus();
        return;
      }
      postAction("/api/actuator", { role: "seven_segment", action: "set", value: n },
        "数码管已下发：" + n);
    });

    var ackButtons = document.querySelectorAll(".ack-btn");
    for (var k = 0; k < ackButtons.length; k++) {
      ackButtons[k].addEventListener("click", acknowledgeAlarm);
    }
    $("modalClose").addEventListener("click", dismissAlarm);
  }

  function acknowledgeAlarm() {
    if (status && status.connection && !status.connection.connected) {
      showToast("8899 未连接，无法消音", "error");
      return;
    }
    api("/api/alarm/ack", { method: "POST", body: {} }).then(function () {
      showToast("已消音；报警状态保留至浓度恢复", "ok");
      return refreshStatus();
    }).catch(function (err) {
      showToast(err.message || "消音失败", "error");
    });
  }

  function dismissAlarm() {
    api("/api/alarm/dismiss", { method: "POST", body: {} }).then(function () {
      var modal = $("alarmModal");
      if (modal) { modal.classList.add("hidden"); }
      return refreshStatus();
    }).catch(function (err) {
      showToast(err.message || "关闭弹窗失败", "error");
    });
  }

  // ------------------------------------------------------------------
  // 阈值表单
  // ------------------------------------------------------------------
  function rgbToHex(rgb) {
    function h(v) {
      var s = Math.max(0, Math.min(255, Math.round(Number(v)))).toString(16);
      return s.length < 2 ? "0" + s : s;
    }
    return "#" + h(rgb[0]) + h(rgb[1]) + h(rgb[2]);
  }

  function hexToRgb(hex) {
    var m = /^#?([0-9a-fA-F]{6})$/.exec(String(hex || ""));
    if (!m) { return [255, 204, 128]; }
    var n = parseInt(m[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function fillThresholds() {
    if (!status || !status.thresholds) { return; }
    var t = status.thresholds;
    var a = t.auto_lighting || {};
    var al = t.alarm || {};
    var runtime = status.runtime || {};
    $("thAutoEnabled").checked = !!a.enabled;
    $("thOn").value = a.light_on_threshold !== undefined ? a.light_on_threshold : "";
    $("thOff").value = a.light_off_threshold !== undefined ? a.light_off_threshold : "";
    $("thAutoDuration").value = a.auto_light_duration !== undefined ? a.auto_light_duration : "";
    $("thColor").value = rgbToHex(a.home_color || [255, 204, 128]);
    $("thSmoke").value = al.smoke_threshold !== undefined ? al.smoke_threshold : "";
    $("thHyst").value = al.clear_hysteresis !== undefined ? al.clear_hysteresis : "";
    $("thDebounce").value = al.debounce_samples !== undefined ? al.debounce_samples : "";
    $("thFan").checked = !!al.fan_linkage;
    $("thStale").value = runtime.stale_seconds !== undefined ? runtime.stale_seconds : "";
    clearInvalid();
    thresholdsDirty = false;
  }

  function clearInvalid() {
    var fields = ["thOn", "thOff", "thAutoDuration", "thSmoke", "thHyst", "thDebounce", "thStale"];
    for (var i = 0; i < fields.length; i++) {
      var el = $(fields[i]);
      if (el) { el.classList.remove("invalid"); }
    }
  }

  function numberField(id, label, min, max, integer) {
    var el = $(id);
    var raw = String(el.value).trim();
    if (raw === "") {
      el.classList.add("invalid");
      throw new Error(label + " 不能为空");
    }
    var value = Number(raw);
    if (!isFinite(value)) {
      el.classList.add("invalid");
      throw new Error(label + " 必须是数字");
    }
    if (integer && Math.floor(value) !== value) {
      el.classList.add("invalid");
      throw new Error(label + " 必须是整数");
    }
    if (value < min || value > max) {
      el.classList.add("invalid");
      throw new Error(label + " 超出范围 " + min + "～" + max);
    }
    return value;
  }

  function saveThresholds(ev) {
    if (ev) { ev.preventDefault(); }
    clearInvalid();
    var errorEl = $("thError");
    errorEl.classList.add("hidden");
    errorEl.textContent = "";
    var auto, alarm, runtime;
    try {
      var on = numberField("thOn", "开灯阈值", 0, 65535, true);
      var off = numberField("thOff", "关灯阈值", 0, 65535, true);
      if (off < on) {
        $("thOff").classList.add("invalid");
        throw new Error("关灯阈值必须大于等于开灯阈值");
      }
      auto = {
        enabled: $("thAutoEnabled").checked,
        light_on_threshold: on,
        light_off_threshold: off,
        auto_light_duration: numberField("thAutoDuration", "自动照明时长", 0, 3600, true),
        home_color: hexToRgb($("thColor").value)
      };
      var smoke = numberField("thSmoke", "烟雾阈值", 0, 65535, true);
      var hysteresis = numberField("thHyst", "解除回差", 0, 65535, true);
      if (hysteresis > smoke) {
        $("thHyst").classList.add("invalid");
        throw new Error("解除回差不能大于报警阈值");
      }
      alarm = {
        smoke_threshold: smoke,
        clear_hysteresis: hysteresis,
        debounce_samples: numberField("thDebounce", "防抖次数", 1, 20, true),
        fan_linkage: $("thFan").checked
      };
      runtime = {
        stale_seconds: numberField("thStale", "数据过期", 1, 600, false)
      };
    } catch (err) {
      errorEl.textContent = err.message;
      errorEl.classList.remove("hidden");
      var firstInvalid = document.querySelector(".form-row input.invalid");
      if (firstInvalid) { firstInvalid.focus(); }
      return;
    }
    api("/api/thresholds", {
      method: "POST",
      body: { auto_lighting: auto, alarm: alarm, runtime: runtime }
    }).then(function (res) {
      if (status) {
        status.thresholds = res.thresholds;
        if (!status.runtime) { status.runtime = {}; }
        status.runtime.stale_seconds = runtime.stale_seconds;
      }
      thresholdsDirty = false;
      fillThresholds();
      showToast("阈值已保存并生效", "ok");
      return refreshStatus();
    }).catch(function (err) {
      errorEl.textContent = err.message || "保存失败";
      errorEl.classList.remove("hidden");
      showToast(err.message || "保存失败", "error");
    });
  }

  function bindThresholds() {
    $("thresholdForm").addEventListener("submit", saveThresholds);
    var inputs = $("thresholdForm").querySelectorAll("input");
    for (var i = 0; i < inputs.length; i++) {
      inputs[i].addEventListener("input", function (ev) {
        thresholdsDirty = true;
        ev.target.classList.remove("invalid");
      });
      inputs[i].addEventListener("change", function () {
        thresholdsDirty = true;
      });
    }
    $("thReload").addEventListener("click", function () {
      thresholdsDirty = false;
      fillThresholds();
      $("thError").classList.add("hidden");
      showToast("已重新载入当前阈值", "ok");
    });
  }

  // ------------------------------------------------------------------
  // 历史曲线
  // ------------------------------------------------------------------
  var CHART_DEFS = [
    { role: "temperature_humidity", metric: "temperature", canvas: "chartTemp",
      range: "chartTempRange", color: "#ef4444", fill: "rgba(239,68,68,0.10)", unit: "°C", decimals: 1 },
    { role: "temperature_humidity", metric: "humidity", canvas: "chartHum",
      range: "chartHumRange", color: "#3b82f6", fill: "rgba(59,130,246,0.10)", unit: "%RH", decimals: 1 },
    { role: "light_human", metric: "light_raw", canvas: "chartLight",
      range: "chartLightRange", color: "#f59e0b", fill: "rgba(245,158,11,0.12)", unit: "ADC", decimals: 0 },
    { role: "smoke", metric: "smoke_raw", canvas: "chartSmoke",
      range: "chartSmokeRange", color: "#8b5cf6", fill: "rgba(139,92,246,0.10)", unit: "ADC", decimals: 0 },
    { role: "ultrasonic", metric: "distance_cm", canvas: "chartDistance",
      range: "chartDistanceRange", color: "#0f9f95", fill: "rgba(15,159,149,0.10)", unit: "cm", decimals: 1 }
  ];

  function loadHistory() {
    var roles = ["temperature_humidity", "light_human", "smoke", "ultrasonic"];
    var jobs = roles.map(function (role) {
      return api("/api/history?role=" + encodeURIComponent(role) + "&minutes=30&limit=900")
        .then(function (res) { historyCache[role] = res.samples || []; })
        .catch(function () { historyCache[role] = historyCache[role] || []; });
    });
    return Promise.all(jobs).then(function () {
      for (var i = 0; i < CHART_DEFS.length; i++) {
        drawChart(CHART_DEFS[i]);
      }
    });
  }

  function drawChart(def) {
    var canvas = $(def.canvas);
    if (!canvas) { return; }
    var rangeEl = $(def.range);
    var samples = historyCache[def.role] || [];
    var points = [];
    for (var i = 0; i < samples.length; i++) {
      var s = samples[i];
      var data = (s && s.data) || {};
      var v = data[def.metric];
      if (v === null || v === undefined || isNaN(Number(v))) { continue; }
      points.push({ x: Number(s.ts) * 1000, y: Number(v) });
    }
    var rect = canvas.getBoundingClientRect();
    var w = Math.max(80, rect.width);
    var h = 134;
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    var pad = { left: 42, right: 10, top: 10, bottom: 20 };
    if (!points.length) {
      ctx.fillStyle = "#a3adbb";
      ctx.font = '12px "Microsoft YaHei", sans-serif';
      ctx.textAlign = "center";
      ctx.fillText("等待采样数据", w / 2, h / 2);
      if (rangeEl) { rangeEl.textContent = "—"; }
      return;
    }

    var minX = points[0].x;
    var maxX = points[0].x;
    var minY = points[0].y;
    var maxY = points[0].y;
    for (var k = 1; k < points.length; k++) {
      minX = Math.min(minX, points[k].x);
      maxX = Math.max(maxX, points[k].x);
      minY = Math.min(minY, points[k].y);
      maxY = Math.max(maxY, points[k].y);
    }
    if (maxX === minX) { maxX = minX + 1000; }
    if (maxY === minY) { maxY = minY + 1; minY = minY - 1; }
    var yPad = (maxY - minY) * 0.10;
    minY -= yPad;
    maxY += yPad;
    var plotW = w - pad.left - pad.right;
    var plotH = h - pad.top - pad.bottom;
    function xOf(x) { return pad.left + (x - minX) / (maxX - minX) * plotW; }
    function yOf(y) { return pad.top + (maxY - y) / (maxY - minY) * plotH; }

    ctx.font = "10px 'Microsoft YaHei', sans-serif";
    ctx.strokeStyle = "#eef2f7";
    ctx.lineWidth = 1;
    ctx.fillStyle = "#8b98aa";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    var gridN = 3;
    for (var g = 0; g <= gridN; g++) {
      var ratio = g / gridN;
      var gy = pad.top + ratio * plotH;
      var gv = maxY - ratio * (maxY - minY);
      ctx.beginPath();
      ctx.moveTo(pad.left, gy);
      ctx.lineTo(w - pad.right, gy);
      ctx.stroke();
      ctx.fillText(gv.toFixed(def.decimals), pad.left - 5, gy);
    }
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = "#98a4b5";
    ctx.fillText(formatHHMM(minX), pad.left, h - 5);
    ctx.textAlign = "right";
    ctx.fillText(formatHHMM(maxX), w - pad.right, h - 5);

    ctx.beginPath();
    for (var p = 0; p < points.length; p++) {
      var px = xOf(points[p].x);
      var py = yOf(points[p].y);
      if (p === 0) { ctx.moveTo(px, py); } else { ctx.lineTo(px, py); }
    }
    ctx.strokeStyle = def.color;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.stroke();

    ctx.lineTo(xOf(points[points.length - 1].x), pad.top + plotH);
    ctx.lineTo(xOf(points[0].x), pad.top + plotH);
    ctx.closePath();
    ctx.fillStyle = def.fill;
    ctx.fill();

    if (rangeEl) {
      rangeEl.textContent = minY.toFixed(def.decimals) + "～" + maxY.toFixed(def.decimals) +
        " " + def.unit + " · " + points.length + " 点";
    }
  }

  // ------------------------------------------------------------------
  // 事件日志（长轮询）
  // ------------------------------------------------------------------
  function eventText(ev) {
    var d = ev.data || {};
    if (ev.type === "connection") {
      return d.message || (d.connected ? "8899 已连接" : "8899 连接断开");
    }
    if (ev.type === "error") {
      return d.message || "发生错误";
    }
    if (ev.type === "command") {
      var target = TARGET_NAMES[d.target] || d.target || "设备";
      var action = ACTION_NAMES[d.action] || d.action || "";
      var value = "";
      if (d.value && d.value.length !== undefined) {
        value = " [" + d.value.join(",") + "]";
      }
      var source = SOURCE_NAMES[d.source] || d.source || "";
      var reason = d.reason || "";
      return (reason ? reason + "：" : "") + target + " " + action + value +
        (source ? "（" + source + "）" : "");
    }
    if (ev.type === "scene") {
      return "场景切换为 " + (SCENE_NAMES[d.scene] || d.scene || "—") +
        (d.auto_lighting ? "，自动照明开启" : "，自动照明关闭");
    }
    if (ev.type === "thresholds") {
      return "阈值设置已更新";
    }
    if (ev.type === "alarm") {
      if (d.active === true) {
        var st = d.state || {};
        return "烟雾报警触发" + (st.value !== undefined ? "（ADC " + Math.round(st.value) + "）" : "");
      }
      if (d.active === false) { return "烟雾报警解除"; }
      if (d.acknowledged) { return "报警已消音（报警状态保留）"; }
      if (d.dismissed) { return "报警弹窗已关闭"; }
      return d.state && d.state.message ? d.state.message : "报警状态更新";
    }
    if (ev.type === "voice") {
      if (d.state === "result" && d.name) { return "识别结果：" + d.name; }
      return d.message || "语音状态更新";
    }
    return "";
  }

  function appendEvent(ev) {
    var text = eventText(ev);
    if (!text) { return; }
    var list = $("eventList");
    if (!list) { return; }
    var empty = list.querySelector(".empty");
    if (empty) { list.removeChild(empty); }
    var item = document.createElement("div");
    item.className = "event-item";
    var time = document.createElement("span");
    time.className = "event-time";
    time.textContent = formatTime(ev.ts);
    var main = document.createElement("div");
    main.className = "event-main";
    var tagInfo = EVENT_TAG[ev.type] || { label: ev.type, cls: "" };
    var tag = document.createElement("span");
    tag.className = "event-tag " + tagInfo.cls;
    tag.textContent = tagInfo.label;
    main.appendChild(tag);
    main.appendChild(document.createTextNode(text));
    item.appendChild(time);
    item.appendChild(main);
    list.appendChild(item);
    while (list.children.length > 80) { list.removeChild(list.firstChild); }
    list.scrollTop = list.scrollHeight;
    setText("eventCount", String(list.children.length));
  }

  function handleEvent(ev) {
    if (!ev || typeof ev.id !== "number") { return; }
    if (ev.id > lastEventId) { lastEventId = ev.id; }
    if (SHOWN_EVENTS[ev.type]) { appendEvent(ev); }
    if (ev.type === "voice" && ev.data && ev.data.state === "result") {
      showToast("语音识别：" + (ev.data.name || "完成"), "ok");
    }
    if (ev.type === "alarm" || ev.type === "voice" || ev.type === "command" ||
        ev.type === "scene" || ev.type === "thresholds" || ev.type === "connection") {
      refreshStatus().catch(function () { /* 状态轮询会继续重试 */ });
    }
  }

  function pollEvents() {
    api("/api/events?since=" + lastEventId + "&timeout=15").then(function (res) {
      var events = res.events || [];
      for (var i = 0; i < events.length; i++) { handleEvent(events[i]); }
      if (typeof res.last_id === "number" && res.last_id > lastEventId) {
        lastEventId = res.last_id;
      }
      window.setTimeout(pollEvents, 80);
    }).catch(function () {
      window.setTimeout(pollEvents, 2500);
    });
  }

  function debounce(fn, wait) {
    var timer = null;
    return function () {
      if (timer) { window.clearTimeout(timer); }
      timer = window.setTimeout(fn, wait);
    };
  }

  function init() {
    var browserRadio = document.querySelector('input[name="voiceSource"][value="browser"]');
    var boxRadio = document.querySelector('input[name="voiceSource"][value="box"]');
    if (!window.isSecureContext || !speechRecognitionCtor()) {
      voiceSource = "box";
      if (boxRadio) { boxRadio.checked = true; }
    } else {
      voiceSource = (browserRadio && browserRadio.checked) ? "browser" : "box";
    }
    updateVoiceHint();
    bindActions();
    bindThresholds();
    window.addEventListener("resize", debounce(function () {
      for (var i = 0; i < CHART_DEFS.length; i++) { drawChart(CHART_DEFS[i]); }
    }, 180));
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        var modal = $("alarmModal");
        if (modal && !modal.classList.contains("hidden")) { dismissAlarm(); }
      }
    });
    refreshStatus().catch(function () { /* 离线提示已显示 */ });
    loadHistory();
    pollEvents();
    window.setInterval(function () {
      refreshStatus().catch(function () { /* 离线提示已显示 */ });
    }, 2000);
    window.setInterval(loadHistory, 10000);
  }

  init();
})();
