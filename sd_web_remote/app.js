/* LG 360 CAM SD card web remote. Zero dependencies, zero network calls to the
   outside world, works fully offline with ?mock=1. */

(function () {
  "use strict";

  var params = new URLSearchParams(window.location.search);
  var BASE = params.get("base") || "";
  var OFFLINE = params.get("mock") === "1" || params.get("mock") === "true";
  var RECORDING_LIMIT_SEC = 19 * 60 + 15;

  var el = {
    dot: document.getElementById("link-dot"),
    link: document.getElementById("link-label"),
    battery: document.getElementById("battery-value"),
    fingerprint: document.getElementById("fingerprint"),
    recPill: document.getElementById("rec-pill"),
    sessionPill: document.getElementById("session-pill"),
    timer: document.getElementById("timer"),
    warn: document.getElementById("warn"),
    safeContinue: document.getElementById("safe-continue"),
    frame: document.getElementById("rec-frame"),
    photo: document.getElementById("btn-photo"),
    record: document.getElementById("btn-record"),
    sync: document.getElementById("btn-sync"),
    files: document.getElementById("btn-files"),
    diagnostics: document.getElementById("btn-diagnostics"),
    log: document.getElementById("log"),
    mode: document.getElementById("mode-label"),
    apiLabel: document.getElementById("api-label")
  };

  var state = {
    online: false,
    mock: OFFLINE,
    sessionId: "",
    recording: false,
    recordingSince: 0,
    battery: null,
    fingerprint: "",
    api: [],
    commands: [],
    lastState: {},
    lastError: ""
  };

  function log(message) {
    if (!el.log) return;
    var line = document.createElement("div");
    var now = new Date();
    var stamp = ("0" + now.getHours()).slice(-2) + ":" + ("0" + now.getMinutes()).slice(-2) +
      ":" + ("0" + now.getSeconds()).slice(-2);
    line.textContent = stamp + "  " + message;
    el.log.appendChild(line);
    while (el.log.childElementCount > 40) {
      el.log.removeChild(el.log.firstChild);
    }
  }

  function setLink(kind, label) {
    if (el.dot) el.dot.className = "dot " + kind;
    if (el.link) el.link.textContent = label;
    if (el.mode) el.mode.textContent = state.mock ? "MOCK" : "LIVE";
  }

  function mockInfo() {
    return {
      api: [
        "camera.startSession",
        "camera.setOptions",
        "camera.takePicture",
        "camera.startCapture",
        "camera.stopCapture",
        "camera.listFiles",
        "camera.getStorageInformation"
      ]
    };
  }

  function mockState() {
    return {
      state: {
        batteryLevel: 0.87,
        recording: state.recording,
        recordingElapsedSec: state.recording
          ? Math.round((Date.now() - state.recordingSince) / 1000)
          : 0,
        sessionId: state.sessionId,
        fingerprint: "mock-fingerprint-0001",
        storage: { free: 29012345678, total: 32212254720 }
      }
    };
  }

  function mockExecute(name) {
    if (name === "camera.startSession") {
      state.sessionId = "mocksession0001";
      return { results: { sessionId: state.sessionId } };
    }
    if (name === "camera.startCapture") {
      state.recording = true;
      state.recordingSince = Date.now();
    }
    if (name === "camera.stopCapture") {
      state.recording = false;
    }
    return { results: { ok: true } };
  }

  function request(path, options) {
    if (state.mock && !BASE) {
      return Promise.resolve(null);
    }
    return fetch(BASE + path, options).then(function (response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    });
  }

  function oscInfo() {
    return request("/osc/info").then(function (payload) {
      if (!payload) return mockInfo();
      return payload;
    }).catch(function (err) {
      state.lastError = String(err);
      state.mock = true;
      return mockInfo();
    }).then(function (payload) {
      state.api = (payload && payload.api) || [];
      var hasFiles = state.api.indexOf("camera.listFiles") !== -1;
      var hasImages = state.api.indexOf("camera.listImages") !== -1;
      state.commands = hasFiles ? ["camera.listFiles"] : (hasImages ? ["camera.listImages"] : []);
      if (el.apiLabel) {
        el.apiLabel.textContent = state.commands.length ? state.commands[0].replace("camera.", "") : "-";
      }
      log("OSC API: " + state.api.length + " 指令");
      return payload;
    });
  }

  function execute(name, params) {
    var body = JSON.stringify({ name: name, parameters: params || {} });
    return request("/osc/commands/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body
    }).then(function (payload) {
      if (!payload) return mockExecute(name);
      return payload;
    }).catch(function (err) {
      state.lastError = String(err);
      state.mock = true;
      return mockExecute(name);
    });
  }

  function pollState() {
    return request("/osc/state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}"
    }).then(function (payload) {
      if (!payload) return mockState();
      return payload;
    }).catch(function (err) {
      state.lastError = String(err);
      state.mock = true;
      return mockState();
    }).then(function (payload) {
      var data = (payload && payload.state) || {};
      state.lastState = data;
      state.online = true;
      applyState(data);
      setLink(state.mock ? "mock" : "live", state.mock ? "離線模擬" : "已連線");
    });
  }

  function applyState(data) {
    var raw = data.batteryLevel;
    if (typeof raw === "number" && isFinite(raw)) {
      var percent = raw <= 1 ? raw * 100 : raw;
      state.battery = Math.round(percent);
      if (el.battery) el.battery.textContent = String(state.battery);
    }
    if (data.fingerprint) {
      state.fingerprint = String(data.fingerprint);
      if (el.fingerprint) el.fingerprint.textContent = state.fingerprint;
    }
    if (typeof data.recording === "boolean") {
      state.recording = data.recording;
    }
    if (el.sessionPill) {
      el.sessionPill.textContent = state.sessionId ? "session " + state.sessionId.slice(0, 6) : "未連線";
    }
    renderRecording();
  }

  function renderRecording() {
    var elapsed = 0;
    if (state.recording) {
      elapsed = Math.floor((Date.now() - state.recordingSince) / 1000);
    }
    var mm = ("0" + Math.floor(elapsed / 60)).slice(-2);
    var ss = ("0" + (elapsed % 60)).slice(-2);
    if (el.timer) el.timer.textContent = mm + ":" + ss;

    if (el.recPill) {
      el.recPill.textContent = state.recording ? "錄影中" : "待機";
      el.recPill.className = state.recording ? "pill rec" : "pill";
    }
    if (el.frame) {
      el.frame.className = state.recording ? "rec-frame on" : "rec-frame";
    }
    if (el.record) {
      el.record.className = state.recording ? "btn big rec on" : "btn big rec";
      var label = el.record.querySelector(".label");
      var sub = el.record.querySelector(".sub");
      if (label) label.textContent = state.recording ? "停止錄影" : "開始錄影";
      if (sub) sub.textContent = state.recording ? "STOP CAPTURE" : "START CAPTURE";
    }
    if (el.warn) {
      el.warn.hidden = !(state.recording && elapsed >= RECORDING_LIMIT_SEC);
    }
  }

  function pad(value) {
    return ("0" + value).slice(-2);
  }

  function syncClock() {
    var now = new Date();
    var tzMinutes = -now.getTimezoneOffset();
    var tzSign = tzMinutes >= 0 ? "+" : "-";
    var tzAbs = Math.abs(tzMinutes);
    var stamp = now.getFullYear() + ":" + pad(now.getMonth() + 1) + ":" + pad(now.getDate()) +
      " " + pad(now.getHours()) + ":" + pad(now.getMinutes()) + ":" + pad(now.getSeconds()) +
      tzSign + pad(Math.floor(tzAbs / 60)) + ":" + pad(tzAbs % 60);
    return execute("camera.setOptions", { options: { dateTimeZone: stamp } }).then(function () {
      log("已對時 " + stamp);
    });
  }

  function setCaptureMode(mode) {
    return execute("camera.setOptions", { options: { captureMode: mode } });
  }

  function takePicture() {
    setCaptureMode("image")
      .then(function () {
        return execute("camera.takePicture", {});
      })
      .then(function () {
        log("拍照指令已送出");
      });
  }

  function toggleRecording() {
    if (state.recording) {
      execute("camera.stopCapture", {}).then(function () {
        state.recording = false;
        state.recordingSince = 0;
        log("已停止錄影");
        renderRecording();
      });
      return;
    }
    setCaptureMode("video")
      .then(function () {
        return execute("camera.startCapture", {});
      })
      .then(function () {
        state.recording = true;
        state.recordingSince = Date.now();
        log("開始錄影");
        renderRecording();
      });
  }

  function listFiles() {
    var name = state.commands.length ? state.commands[0] : "camera.listFiles";
    return execute(name, {}).then(function (payload) {
      var results = (payload && payload.results) || {};
      var files = results.files || [];
      log(name + ": " + files.length + " 個檔案");
    });
  }

  function diagnostics() {
    var report = {
      generatedAt: new Date().toISOString(),
      base: BASE || "(same origin)",
      offlineMode: state.mock,
      sessionId: state.sessionId,
      api: state.api,
      commands: state.commands,
      recording: state.recording,
      batteryLevel: state.battery,
      fingerprint: state.fingerprint,
      lastState: state.lastState,
      lastError: state.lastError
    };
    var text = JSON.stringify(report, null, 2);
    log("診斷檔已產生 (" + text.length + " bytes)");
    try {
      var blob = new Blob([text], { type: "application/json" });
      var url = URL.createObjectURL(blob);
      var link = document.createElement("a");
      link.href = url;
      link.download = "osc-diagnostics-" + Date.now() + ".json";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(function () {
        URL.revokeObjectURL(url);
      }, 2000);
    } catch (err) {
      log("下載被瀏覽器阻擋，診斷內容已留在記錄區");
    }
    return report;
  }

  function bind() {
    if (el.photo) el.photo.addEventListener("click", takePicture);
    if (el.record) el.record.addEventListener("click", toggleRecording);
    if (el.sync) el.sync.addEventListener("click", syncClock);
    if (el.files) el.files.addEventListener("click", listFiles);
    if (el.diagnostics) el.diagnostics.addEventListener("click", diagnostics);
    if (el.safeContinue) {
      el.safeContinue.addEventListener("click", function () {
        if (state.recording) {
          execute("camera.stopCapture", {}).then(function () {
            state.recording = false;
            state.recordingSince = 0;
            renderRecording();
          });
        }
        setTimeout(toggleRecording, 400);
      });
    }
  }

  function boot() {
    bind();
    setLink("mock", state.mock ? "離線模擬" : "連線中");
    oscInfo()
      .then(function () {
        return execute("camera.startSession", {});
      })
      .then(function (payload) {
        var results = (payload && payload.results) || {};
        state.sessionId = results.sessionId || state.sessionId;
        log("session " + (state.sessionId || "-"));
        return syncClock();
      })
      .then(function () {
        return pollState();
      })
      .then(function () {
        window.setInterval(pollState, 2000);
        window.setInterval(renderRecording, 500);
        log("遠端已就緒");
      })
      .catch(function (err) {
        state.lastError = String(err);
        setLink("dead", "離線");
        log("啟動失敗: " + err);
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.R105Remote = {
    state: state,
    takePicture: takePicture,
    toggleRecording: toggleRecording,
    syncClock: syncClock,
    diagnostics: diagnostics
  };
})();
