/* R105-Revive Web Studio v1.1: Pro NLE Darkroom UI + native WebGL 360 & Little Planet player. */

(function () {
  "use strict";

  var VERTEX_SRC = [
    "attribute vec2 a_pos;",
    "varying vec2 v_uv;",
    "void main() {",
    "    v_uv = a_pos;",
    "    gl_Position = vec4(a_pos, 0.0, 1.0);",
    "}"
  ].join("\n");

  var FRAGMENT_SRC = [
    "precision highp float;",
    "uniform sampler2D u_tex;",
    "uniform float u_yaw;",
    "uniform float u_pitch;",
    "uniform float u_fov;",
    "uniform float u_aspect;",
    "uniform float u_mode;",
    "uniform float u_source_mode;",
    "uniform float u_dfisheye_fov;",
    "uniform float u_blend_rad;",
    "varying vec2 v_uv;",
    "",
    "const float PI = 3.14159265359;",
    "",
    "void main() {",
    "    if (u_source_mode > 1.5) {",
    "        vec2 fit = vec2(v_uv.x * 0.5 + 0.5, 0.5 - v_uv.y * 0.5 * (u_aspect > 2.0 ? u_aspect * 0.5 : 1.0) / (u_aspect < 2.0 ? 2.0 / max(u_aspect, 0.2) : 1.0));",
    "        if (fit.x < 0.0 || fit.x > 1.0 || fit.y < 0.0 || fit.y > 1.0) {",
    "            gl_FragColor = vec4(0.02, 0.024, 0.032, 1.0);",
    "        } else {",
    "            gl_FragColor = texture2D(u_tex, fit);",
    "        }",
    "        return;",
    "    }",
    "",
    "    vec3 dir;",
    "    if (u_mode > 0.5) {",
    "        float scale = tan(clamp(u_fov, 0.35, 2.4) * 0.5) * 1.15;",
    "        vec2 p = vec2(v_uv.x * max(u_aspect, 0.1), v_uv.y) * scale;",
    "        float r = length(p);",
    "        float theta = 2.0 * atan(r);",
    "        vec2 dir2 = r > 1e-5 ? (p / r) : vec2(1.0, 0.0);",
    "        dir = vec3(sin(theta) * dir2.x, -cos(theta), sin(theta) * dir2.y);",
    "    } else {",
    "        float halfW = tan(u_fov * 0.5);",
    "        float halfH = halfW / max(u_aspect, 0.1);",
    "        dir = normalize(vec3(v_uv.x * halfW, v_uv.y * halfH, 1.0));",
    "    }",
    "",
    "    float cp = cos(u_pitch);",
    "    float sp = sin(u_pitch);",
    "    vec3 dirP = vec3(dir.x, dir.y * cp - dir.z * sp, dir.y * sp + dir.z * cp);",
    "",
    "    float cy = cos(u_yaw);",
    "    float sy = sin(u_yaw);",
    "    vec3 dirW = vec3(dirP.x * cy + dirP.z * sy, dirP.y, -dirP.x * sy + dirP.z * cy);",
    "",
    "    if (u_source_mode > 0.5) {",
    "        float halfFov = max(u_dfisheye_fov * 0.5, 0.5);",
    "        float halfBlend = max(u_blend_rad * 0.5, 0.01);",
    "        float plen = length(dirW.xy);",
    "        vec2 axis = plen > 1e-6 ? (dirW.xy / plen) : vec2(1.0, 0.0);",
    "        float thetaF = acos(clamp(dirW.z, -1.0, 1.0));",
    "        float thetaB = PI - thetaF;",
    "        float rf = (thetaF / halfFov) * 0.985;",
    "        float rb = (thetaB / halfFov) * 0.985;",
    "        vec2 uvF = vec2(0.75 + axis.x * rf * 0.25, 0.5 - axis.y * rf * 0.5);",
    "        vec2 uvB = vec2(0.25 - axis.x * rb * 0.25, 0.5 - axis.y * rb * 0.5);",
    "        float t = clamp((0.5 * PI + halfBlend - thetaF) / (2.0 * halfBlend), 0.0, 1.0);",
    "        float w = 0.5 - 0.5 * cos(PI * t);",
    "        gl_FragColor = mix(texture2D(u_tex, clamp(uvB, vec2(0.001), vec2(0.499, 0.999))), texture2D(u_tex, clamp(uvF, vec2(0.501, 0.001), vec2(0.999))), w);",
    "        return;",
    "    }",
    "",
    "    float lon = atan(dirW.x, dirW.z);",
    "    float lat = asin(clamp(dirW.y, -1.0, 1.0));",
    "    vec2 equirectUV = vec2(fract(0.5 + lon / (2.0 * PI)), clamp(0.5 - lat / PI, 0.0, 1.0));",
    "    gl_FragColor = texture2D(u_tex, equirectUV);",
    "}"
  ].join("\n");

  var el = {
    stage: document.getElementById("viewport-stage"),
    canvas: document.getElementById("viewer"),
    empty: document.getElementById("viewer-empty"),
    emptyTitle: document.getElementById("viewer-empty-title"),
    video: document.getElementById("src-video"),
    flatVideo: document.getElementById("flat-video"),
    hudTop: document.getElementById("hud-top"),
    transportBar: document.getElementById("transport-bar"),
    btnModeRaw: document.getElementById("btn-mode-raw"),
    hudFile: document.getElementById("hud-file"),
    hudYaw: document.getElementById("hud-yaw"),
    hudPitch: document.getElementById("hud-pitch"),
    hudFov: document.getElementById("hud-fov"),
    pillEncoder: document.getElementById("pill-encoder"),
    pillMtp: document.getElementById("pill-mtp"),
    sys: document.getElementById("sys-line"),
    systemCard: document.getElementById("system-card"),
    files: document.getElementById("file-list"),
    search: document.getElementById("file-search"),
    selectAll: document.getElementById("chk-select-all"),
    batchDelete: document.getElementById("btn-batch-delete"),
    sdDrives: document.getElementById("sd-drives"),
    dropzone: document.getElementById("dropzone"),
    uploadInput: document.getElementById("file-upload-input"),
    ingestHint: document.getElementById("ingest-hint"),
    jobHint: document.getElementById("job-hint"),
    jobDot: document.getElementById("job-dot"),
    banner: document.getElementById("ffmpeg-banner"),
    shutdown: document.getElementById("btn-shutdown"),
    selectedSummary: document.getElementById("selected-summary"),
    selectedActions: document.getElementById("selected-actions"),
    btnPlayPause: document.getElementById("btn-play-pause"),
    btnMute: document.getElementById("btn-mute"),
    btnCaptureKf: document.getElementById("btn-capture-kf"),
    trSeek: document.getElementById("tr-seek"),
    trCurrent: document.getElementById("tr-current"),
    trDuration: document.getElementById("tr-duration"),
    kfList: document.getElementById("kf-list"),
    kfCount: document.getElementById("kf-count"),
    mtpModal: document.getElementById("mtp-modal"),
    mtpModalSub: document.getElementById("mtp-modal-sub"),
    mtpModalStatus: document.getElementById("mtp-modal-status"),
    mtpRows: document.getElementById("mtp-file-rows"),
    mtpCheckAll: document.getElementById("mtp-check-all"),
    mtpDeleteSel: document.getElementById("btn-mtp-delete-sel"),
    confirmModal: document.getElementById("confirm-modal"),
    confirmTitle: document.getElementById("confirm-title"),
    confirmMessage: document.getElementById("confirm-message"),
    confirmOk: document.getElementById("btn-confirm-ok"),
    confirmCancel: document.getElementById("btn-confirm-cancel")
  };

  var state = {
    yaw: 0,
    pitch: 0,
    fov: 90,
    projMode: "rectilinear",
    sourceLayout: "equirectangular",
    bucket: "raw",
    files: [],
    selectedNames: {},
    current: null,
    currentMeta: null,
    keyframes: [],
    mtpItems: [],
    mtpSelected: {},
    gl: null,
    program: null,
    texture: null,
    ready: false,
    hasMedia: false,
    seeking: false
  };

  function api(path, options) {
    return fetch(path, options || {}).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (body) {
          throw new Error("HTTP " + response.status + " " + body.slice(0, 160));
        });
      }
      return response.json();
    });
  }

  function post(path, payload) {
    return api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {})
    });
  }

  function del(path) {
    return api(path, { method: "DELETE" });
  }

  function setHint(node, text) {
    if (node) node.textContent = text;
  }

  function setJobStatus(text, level) {
    setHint(el.jobHint, text);
    if (!el.jobDot) return;
    el.jobDot.className = "job-dot" + (level ? " " + level : "");
  }

  function fmtTime(sec) {
    var s = Math.max(0, Math.floor(Number(sec) || 0));
    var m = Math.floor(s / 60);
    var r = s % 60;
    return (m < 10 ? "0" : "") + m + ":" + (r < 10 ? "0" : "") + r;
  }

  function showConfirm(title, message) {
    return new Promise(function (resolve) {
      if (!el.confirmModal) {
        resolve(false);
        return;
      }
      el.confirmTitle.textContent = title || "確認操作";
      el.confirmMessage.textContent = message || "確定要繼續嗎？";
      el.confirmModal.hidden = false;

      function cleanup(result) {
        el.confirmModal.hidden = true;
        el.confirmOk.removeEventListener("click", onOk);
        el.confirmCancel.removeEventListener("click", onCancel);
        resolve(result);
      }
      function onOk() { cleanup(true); }
      function onCancel() { cleanup(false); }

      el.confirmOk.addEventListener("click", onOk);
      el.confirmCancel.addEventListener("click", onCancel);
    });
  }

  function compileShader(gl, type, source) {
    var shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      var log = gl.getShaderInfoLog(shader);
      gl.deleteShader(shader);
      throw new Error("shader compile failed: " + log);
    }
    return shader;
  }

  function resizeCanvas() {
    if (!el.canvas || !el.stage) return;
    var rect = el.stage.getBoundingClientRect();
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.max(320, Math.round(rect.width * dpr));
    var h = Math.max(240, Math.round(rect.height * dpr));
    if (el.canvas.width !== w || el.canvas.height !== h) {
      el.canvas.width = w;
      el.canvas.height = h;
    }
  }

  function initGl() {
    if (!el.canvas) return false;
    resizeCanvas();
    if (typeof ResizeObserver === "function" && el.stage) {
      new ResizeObserver(resizeCanvas).observe(el.stage);
    } else {
      window.addEventListener("resize", resizeCanvas);
    }
    var gl = null;
    try {
      gl = el.canvas.getContext("webgl", { antialias: true, preserveDrawingBuffer: true });
    } catch (err) {
      gl = null;
    }
    if (!gl) {
      setHint(el.emptyTitle, "此環境未提供 WebGL，預覽停用（其他功能正常）");
      return false;
    }
    try {
      var program = gl.createProgram();
      gl.attachShader(program, compileShader(gl, gl.VERTEX_SHADER, VERTEX_SRC));
      gl.attachShader(program, compileShader(gl, gl.FRAGMENT_SHADER, FRAGMENT_SRC));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        throw new Error("link failed: " + gl.getProgramInfoLog(program));
      }
      gl.useProgram(program);

      var buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(
        gl.ARRAY_BUFFER,
        new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
        gl.STATIC_DRAW
      );
      var loc = gl.getAttribLocation(program, "a_pos");
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

      var texture = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texImage2D(
        gl.TEXTURE_2D,
        0,
        gl.RGBA,
        1,
        1,
        0,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        new Uint8Array([10, 12, 16, 255])
      );

      state.gl = gl;
      state.program = program;
      state.texture = texture;
      state.ready = true;
      render();
      return true;
    } catch (err) {
      setHint(el.emptyTitle, "WebGL 初始化失敗: " + err.message);
      return false;
    }
  }

  function uploadTextureSource(source) {
    var gl = state.gl;
    if (!gl || !state.texture || !source) return false;
    try {
      gl.bindTexture(gl.TEXTURE_2D, state.texture);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      state.hasMedia = true;
      if (el.empty) el.empty.style.display = "none";
      return true;
    } catch (err) {
      return false;
    }
  }

  function loadImageIntoViewer(url) {
    if (!url) return;
    var img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = function () {
      if (!uploadTextureSource(img)) {
        if (el.empty) el.empty.style.display = "flex";
        setHint(el.emptyTitle, "360° 預覽貼圖寫入失敗");
      }
    };
    img.onerror = function () {
      if (el.empty) el.empty.style.display = "flex";
      setHint(el.emptyTitle, "無法載入預覽圖片");
    };
    img.src = url;
  }

  function drawVideoToTexture() {
    var gl = state.gl;
    if (!gl || !el.video || el.video.readyState < 2) return;
    if (uploadTextureSource(el.video)) return;
    try {
      var scratch = document.createElement("canvas");
      scratch.width = el.video.videoWidth || 1024;
      scratch.height = el.video.videoHeight || 512;
      var ctx = scratch.getContext("2d");
      if (!ctx) return;
      ctx.drawImage(el.video, 0, 0, scratch.width, scratch.height);
      uploadTextureSource(scratch);
    } catch (err) {
      setHint(el.emptyTitle, "貼圖更新失敗: " + err.message);
    }
  }

  function render() {
    var gl = state.gl;
    if (!gl) return;
    if (el.video && !el.video.paused && !el.video.ended && el.video.readyState >= 2) {
      drawVideoToTexture();
    }
    var program = state.program;
    var dfovDeg = Number((document.getElementById("cal-ih-fov") || {}).value) || 194;
    var blendDeg = Number((document.getElementById("cal-blend") || {}).value);
    if (!Number.isFinite(blendDeg)) blendDeg = 14;
    var srcMode = 0.0;
    if (state.projMode === "raw") {
      srcMode = 2.0;
    } else if (state.sourceLayout === "dual_fisheye") {
      srcMode = 1.0;
    }
    gl.viewport(0, 0, el.canvas.width, el.canvas.height);
    gl.useProgram(program);
    gl.uniform1f(gl.getUniformLocation(program, "u_yaw"), (state.yaw * Math.PI) / 180);
    gl.uniform1f(gl.getUniformLocation(program, "u_pitch"), (state.pitch * Math.PI) / 180);
    gl.uniform1f(gl.getUniformLocation(program, "u_fov"), (state.fov * Math.PI) / 180);
    gl.uniform1f(gl.getUniformLocation(program, "u_aspect"), el.canvas.width / Math.max(1, el.canvas.height));
    gl.uniform1f(gl.getUniformLocation(program, "u_mode"), state.projMode === "planet" ? 1.0 : 0.0);
    gl.uniform1f(gl.getUniformLocation(program, "u_source_mode"), srcMode);
    gl.uniform1f(gl.getUniformLocation(program, "u_dfisheye_fov"), (dfovDeg * Math.PI) / 180);
    gl.uniform1f(gl.getUniformLocation(program, "u_blend_rad"), (blendDeg * Math.PI) / 180);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    updateHud();
    window.requestAnimationFrame(render);
  }

  function updateHud() {
    if (el.hudFile) el.hudFile.textContent = state.current || "未選擇";
    if (el.hudYaw) el.hudYaw.textContent = "yaw " + state.yaw.toFixed(0) + "°";
    if (el.hudPitch) el.hudPitch.textContent = "pitch " + state.pitch.toFixed(0) + "°";
    if (el.hudFov) el.hudFov.textContent = "fov " + state.fov.toFixed(0) + "°";
  }

  function bindViewer() {
    if (!el.canvas) return;
    var dragging = false;
    var lastX = 0;
    var lastY = 0;

    el.canvas.addEventListener("mousedown", function (event) {
      dragging = true;
      lastX = event.clientX;
      lastY = event.clientY;
    });
    window.addEventListener("mouseup", function () {
      dragging = false;
    });
    window.addEventListener("mousemove", function (event) {
      if (!dragging) return;
      state.yaw -= (event.clientX - lastX) * 0.25;
      state.pitch -= (event.clientY - lastY) * 0.25;
      state.pitch = Math.max(-89, Math.min(89, state.pitch));
      lastX = event.clientX;
      lastY = event.clientY;
    });
    el.canvas.addEventListener("wheel", function (event) {
      event.preventDefault();
      state.fov = Math.max(25, Math.min(135, state.fov + (event.deltaY > 0 ? 3 : -3)));
    }, { passive: false });
  }

  function loadSystem() {
    return api("/api/system").then(function (payload) {
      var encoder = (payload.encoder && payload.encoder.codec) || "-";
      var hasMtp = (payload.mtp_devices || []).length > 0;
      if (el.pillEncoder) {
        el.pillEncoder.textContent = encoder + (payload.ffmpeg_ok ? " · FFmpeg OK" : " · FFmpeg 遺失");
        el.pillEncoder.className = "pill " + (payload.ffmpeg_ok ? "online" : "offline");
      }
      if (el.pillMtp) {
        el.pillMtp.textContent = hasMtp
          ? "📷 相機已連線 (" + payload.mtp_devices[0].item_count + " 檔)"
          : "📷 相機未連線 (點此管理)";
        el.pillMtp.className = "pill pill-btn " + (hasMtp ? "online" : "offline");
      }
      setHint(el.sys, "可用 " + payload.free_gb + " GB · " + payload.media_root);
      if (el.systemCard) {
        el.systemCard.innerHTML = "";
        var rows = [
          ["編碼器", encoder],
          ["後端", (payload.encoder && payload.encoder.backend) || "-"],
          ["NVIDIA VRAM", payload.encoder && payload.encoder.uses_nvidia_vram ? "是" : "否"],
          ["FFmpeg", payload.ffmpeg_ok ? "OK" : "MISSING"],
          ["ffprobe", payload.ffprobe_ok ? "OK" : "MISSING"],
          ["執行模式", payload.portable_mode ? "可攜版 (.exe)" : "開發態"],
          ["媒體庫根目錄", payload.media_root || "-"],
          ["可用空間", payload.free_gb + " GB"],
          ["MTP 裝置", hasMtp ? payload.mtp_devices[0].name + " (" + payload.mtp_devices[0].item_count + ")" : "未連線"]
        ];
        rows.forEach(function (row) {
          var dt = document.createElement("dt");
          dt.textContent = row[0];
          var dd = document.createElement("dd");
          dd.textContent = row[1];
          el.systemCard.appendChild(dt);
          el.systemCard.appendChild(dd);
        });
      }
      if (el.banner) el.banner.hidden = payload.ffmpeg_ok !== false;
    }).catch(function (err) {
      setHint(el.sys, "系統資訊取得失敗: " + err.message);
    });
  }

  function loadCalibration() {
    api("/api/calibration").then(function (prof) {
      if (!prof) return;
      var setVal = function (id, val) {
        var node = document.getElementById(id);
        if (node && val !== undefined && val !== null) node.value = val;
      };
      setVal("cal-ih-fov", prof.ih_fov);
      setVal("cal-iv-fov", prof.iv_fov);
      setVal("cal-blend", prof.blend_deg);
      setVal("cal-yaw", prof.yaw);
      setVal("cal-pitch", prof.pitch);
      setVal("cal-roll", prof.roll);
      setVal("cal-exposure", prof.exposure_balance);
    }).catch(function () { /* ignore */ });
  }

  function loadDrives() {
    if (!el.sdDrives) return;
    api("/api/ingest/drives").then(function (payload) {
      var drives = payload.drives || [];
      el.sdDrives.innerHTML = "";
      if (!drives.length) {
        el.sdDrives.hidden = true;
        return;
      }
      el.sdDrives.hidden = false;
      drives.forEach(function (drv) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sd-pill";
        btn.textContent = "💾 " + drv.letter + ":\\" + (drv.has_dcim ? "DCIM" : "") + " (" + drv.media_count + " 檔)";
        btn.title = "從 " + drv.path + " 匯入素材";
        btn.addEventListener("click", function () {
          ingestFromFolder(drv.path);
        });
        el.sdDrives.appendChild(btn);
      });
    }).catch(function () { /* non-critical */ });
  }

  function loadFiles() {
    return api("/api/media").then(function (payload) {
      state.files = payload[state.bucket] || [];
      var existing = {};
      state.files.forEach(function (f) { existing[f.name] = true; });
      Object.keys(state.selectedNames).forEach(function (name) {
        if (!existing[name]) delete state.selectedNames[name];
      });
      renderFiles();
      updateSelectedCard();
    }).catch(function (err) {
      setHint(el.ingestHint, "素材清單載入失敗: " + err.message);
    });
  }

  function updateBatchUi() {
    var count = Object.keys(state.selectedNames).length;
    if (el.batchDelete) {
      el.batchDelete.hidden = count === 0;
      el.batchDelete.textContent = "刪除 (" + count + ")";
    }
    if (el.selectAll) {
      el.selectAll.checked = state.files.length > 0 && count === state.files.length;
    }
  }

  function updateSelectedCard() {
    if (!el.selectedSummary || !el.selectedActions) return;
    if (!state.current) {
      el.selectedSummary.textContent = "尚未選取任何檔案";
      el.selectedActions.hidden = true;
      return;
    }
    var meta = state.currentMeta || {};
    var probe = meta.probe || {};
    var streams = probe.streams || [];
    var v = streams.find(function (s) { return s.codec_type === "video"; });
    var lines = [state.bucket + " / " + state.current];
    if (meta.size_mb !== undefined) lines.push(meta.size_mb + " MB");
    if (v) lines.push(v.width + "×" + v.height);
    if (probe.duration_sec) lines.push(probe.duration_sec.toFixed(1) + " 秒");
    if (probe.detected_layout) lines.push(probe.detected_layout);
    if (probe.has_gpano) lines.push("GPano");
    el.selectedSummary.textContent = lines.join(" · ");
    el.selectedActions.hidden = false;
  }

  function renderFiles() {
    if (!el.files) return;
    el.files.innerHTML = "";
    var query = (el.search ? el.search.value : "").trim().toLowerCase();
    var filtered = state.files.filter(function (item) {
      return !query || item.name.toLowerCase().indexOf(query) !== -1;
    });

    filtered.forEach(function (item) {
      var li = document.createElement("li");
      li.className = "file-card" + (state.current === item.name ? " active" : "");

      var chk = document.createElement("input");
      chk.type = "checkbox";
      chk.className = "file-chk";
      chk.checked = Boolean(state.selectedNames[item.name]);
      chk.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (chk.checked) {
          state.selectedNames[item.name] = true;
        } else {
          delete state.selectedNames[item.name];
        }
        updateBatchUi();
      });

      var thumb = document.createElement("div");
      thumb.className = "file-thumb";
      var img = document.createElement("img");
      img.loading = "lazy";
      img.alt = item.name;
      img.src = "/api/files/thumb/" + state.bucket + "/" + encodeURIComponent(item.name);
      img.onerror = function () {
        thumb.innerHTML = "";
        thumb.textContent = /\.mp4$/i.test(item.name) ? "MP4" : "JPG";
      };
      thumb.appendChild(img);

      var info = document.createElement("div");
      info.className = "file-info";
      var nameEl = document.createElement("div");
      nameEl.className = "file-name";
      nameEl.textContent = item.name;
      nameEl.title = item.name;

      var metaEl = document.createElement("div");
      metaEl.className = "file-meta";
      var sizeSpan = document.createElement("span");
      sizeSpan.textContent = item.size_mb + " MB";
      metaEl.appendChild(sizeSpan);

      var probe = item.probe || {};
      if (probe.duration_sec > 0) {
        var durSpan = document.createElement("span");
        durSpan.textContent = fmtTime(probe.duration_sec);
        metaEl.appendChild(durSpan);
      }
      if (probe.detected_layout === "equirectangular") {
        var b360 = document.createElement("span");
        b360.className = "badge badge-360";
        b360.textContent = "360°";
        metaEl.appendChild(b360);
      } else if (probe.detected_layout === "dual_fisheye") {
        var bdf = document.createElement("span");
        bdf.className = "badge";
        bdf.textContent = "雙魚眼";
        metaEl.appendChild(bdf);
      }
      if (probe.has_gpano) {
        var bgp = document.createElement("span");
        bgp.className = "badge badge-gpano";
        bgp.textContent = "GPano";
        metaEl.appendChild(bgp);
      }
      info.appendChild(nameEl);
      info.appendChild(metaEl);

      var actions = document.createElement("div");
      actions.className = "file-actions";

      var btnReveal = document.createElement("button");
      btnReveal.type = "button";
      btnReveal.className = "icon-act";
      btnReveal.title = "在 Windows Explorer 顯示";
      btnReveal.textContent = "📂";
      btnReveal.addEventListener("click", function (ev) {
        ev.stopPropagation();
        post("/api/files/reveal", { bucket: state.bucket, filename: item.name }).catch(function () {});
      });

      var btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "icon-act del";
      btnDel.title = "刪除本地檔案";
      btnDel.textContent = "🗑";
      btnDel.addEventListener("click", function (ev) {
        ev.stopPropagation();
        deleteSingleFile(state.bucket, item.name);
      });

      actions.appendChild(btnReveal);
      actions.appendChild(btnDel);

      li.appendChild(chk);
      li.appendChild(thumb);
      li.appendChild(info);
      li.appendChild(actions);

      li.addEventListener("click", function () {
        selectFile(item.name, item);
        Array.prototype.forEach.call(el.files.children, function (node) {
          node.classList.remove("active");
        });
        li.classList.add("active");
      });
      el.files.appendChild(li);
    });

    if (!filtered.length) {
      var empty = document.createElement("li");
      empty.className = "file-empty-msg";
      empty.textContent = state.files.length ? "找不到符合搜尋的檔案" : "此分類目前尚無素材，可從上方拉檔或拖曳上傳";
      el.files.appendChild(empty);
    }
    updateBatchUi();
  }

  function deleteSingleFile(bucket, filename) {
    showConfirm("刪除本地素材", "確定要永久刪除「" + bucket + "/" + filename + "」？此操作無法復原。").then(function (yes) {
      if (!yes) return;
      del("/api/files/" + bucket + "/" + encodeURIComponent(filename)).then(function () {
        if (state.current === filename) {
          state.current = null;
          state.currentMeta = null;
          updateSelectedCard();
        }
        setJobStatus("已刪除本地檔案: " + filename, "ok");
        loadFiles();
        loadSystem();
      }).catch(function (err) {
        setJobStatus("刪除失敗: " + err.message, "err");
      });
    });
  }

  function syncTransportState() {
    var isVideo = Boolean(state.current && /\.mp4$/i.test(state.current));
    if (el.btnPlayPause) {
      el.btnPlayPause.disabled = !isVideo;
      el.btnPlayPause.textContent = (el.video && !el.video.paused) ? "⏸" : "▶";
    }
    if (el.btnMute) {
      el.btnMute.disabled = !isVideo;
      el.btnMute.textContent = (el.video && el.video.muted) ? "🔇" : "🔊";
    }
    if (el.trSeek) el.trSeek.disabled = !isVideo;
    if (el.btnCaptureKf) el.btnCaptureKf.disabled = !state.current;
    if (!isVideo) {
      if (el.trCurrent) el.trCurrent.textContent = "00:00";
      if (el.trDuration) el.trDuration.textContent = "00:00";
      if (el.trSeek) el.trSeek.value = "0";
    }
  }

  function bindVideoEvents() {
    if (!el.video) return;
    el.video.addEventListener("seeked", drawVideoToTexture);
    el.video.addEventListener("canplay", drawVideoToTexture);
    el.video.addEventListener("play", syncTransportState);
    el.video.addEventListener("pause", syncTransportState);
    el.video.addEventListener("volumechange", syncTransportState);
    el.video.addEventListener("loadedmetadata", function () {
      if (el.trDuration) el.trDuration.textContent = fmtTime(el.video.duration);
      if (el.trSeek) el.trSeek.max = String(el.video.duration || 100);
    });
    el.video.addEventListener("timeupdate", function () {
      if (!el.video.paused) drawVideoToTexture();
      if (!state.seeking && el.trSeek && el.video.duration) {
        el.trSeek.value = String(el.video.currentTime);
      }
      if (el.trCurrent) el.trCurrent.textContent = fmtTime(el.video.currentTime);
    });
    el.video.addEventListener("loadeddata", function () {
      drawVideoToTexture();
      try {
        el.video.currentTime = 0.25;
      } catch (err) { /* ignore */ }
    });
    el.video.addEventListener("error", function () {
      if (state.current && /\.(jpg|jpeg)$/i.test(state.current)) return;
      if (el.empty) el.empty.style.display = "flex";
      setHint(el.emptyTitle, "此檔案無法在瀏覽器直接解碼，請使用右側「渲染接縫預覽」或改選 stitched 素材");
    });

    if (el.btnPlayPause) {
      el.btnPlayPause.addEventListener("click", function () {
        if (!el.video || !state.current) return;
        if (el.video.paused) {
          el.video.play().catch(function () {});
        } else {
          el.video.pause();
        }
      });
    }
    if (el.btnMute) {
      el.btnMute.addEventListener("click", function () {
        if (!el.video) return;
        el.video.muted = !el.video.muted;
      });
    }
    if (el.trSeek) {
      el.trSeek.addEventListener("input", function () {
        state.seeking = true;
        if (el.video) el.video.currentTime = Number(el.trSeek.value) || 0;
      });
      el.trSeek.addEventListener("change", function () {
        state.seeking = false;
      });
    }
  }

  function selectFile(name, metaItem) {
    state.current = name;
    state.currentMeta = metaItem || state.files.find(function (f) { return f.name === name; }) || null;
    updateSelectedCard();
    var url = "/api/files/" + state.bucket + "/" + encodeURIComponent(name);
    var probe = (state.currentMeta && state.currentMeta.probe) || {};
    var isFlatClip = state.bucket === "reframe";

    if (isFlatClip) {
      if (el.video) {
        el.video.pause();
        el.video.removeAttribute("src");
      }
      if (el.empty) el.empty.style.display = "none";
      if (el.hudTop) el.hudTop.hidden = true;
      if (el.transportBar) el.transportBar.hidden = true;
      if (el.flatVideo) {
        el.flatVideo.hidden = false;
        el.flatVideo.src = url;
        el.flatVideo.load();
        var fp = el.flatVideo.play();
        if (fp && typeof fp.catch === "function") fp.catch(function () {});
      }
      syncTransportState();
      return;
    }

    if (el.flatVideo) {
      el.flatVideo.pause();
      el.flatVideo.removeAttribute("src");
      el.flatVideo.hidden = true;
    }
    if (el.hudTop) el.hudTop.hidden = false;
    if (el.transportBar) el.transportBar.hidden = false;

    state.sourceLayout = probe.detected_layout || (state.bucket === "raw" ? "dual_fisheye" : "equirectangular");
    if (el.btnModeRaw) {
      el.btnModeRaw.hidden = state.sourceLayout !== "dual_fisheye";
    }
    if (state.projMode === "raw" && state.sourceLayout !== "dual_fisheye") {
      state.projMode = "rectilinear";
      var m360 = document.getElementById("btn-mode-360");
      var mPl = document.getElementById("btn-mode-planet");
      if (m360) m360.classList.add("active");
      if (mPl) mPl.classList.remove("active");
      if (el.btnModeRaw) el.btnModeRaw.classList.remove("active");
    }

    if (/\.(jpg|jpeg)$/i.test(name)) {
      if (el.video) {
        el.video.pause();
        el.video.removeAttribute("src");
      }
      syncTransportState();
      loadImageIntoViewer(url);
      return;
    }
    if (!el.video) return;
    el.video.src = url;
    el.video.load();
    var play = el.video.play();
    if (play && typeof play.catch === "function") {
      play.catch(function () {});
    }
    if (el.empty) el.empty.style.display = "none";
    syncTransportState();
  }

  function ingestFromFolder(sourceDir) {
    if (!sourceDir) return;
    setHint(el.ingestHint, "正在匯入 " + sourceDir + " …");
    post("/api/ingest/folder", { source_dir: sourceDir, copy_files: true }).then(function (payload) {
      setHint(el.ingestHint, "已匯入 " + payload.pulled + " 檔，略過重複 " + payload.skipped + " 檔");
      loadFiles();
      loadSystem();
    }).catch(function (err) {
      setHint(el.ingestHint, "資料夾匯入失敗: " + err.message);
    });
  }

  function uploadFiles(fileList) {
    var list = Array.prototype.slice.call(fileList || []);
    if (!list.length) return;
    var okCount = 0;
    var failCount = 0;
    setHint(el.ingestHint, "正在上傳 " + list.length + " 個檔案…");
    list.reduce(function (chain, file) {
      return chain.then(function () {
        var bucket = state.bucket === "stitched_360" ? "stitched_360" : "raw";
        return fetch("/api/files/upload?bucket=" + bucket + "&filename=" + encodeURIComponent(file.name), {
          method: "POST",
          body: file
        }).then(function (resp) {
          if (!resp.ok) throw new Error("HTTP " + resp.status);
          okCount += 1;
        }).catch(function () {
          failCount += 1;
        });
      });
    }, Promise.resolve()).then(function () {
      setHint(el.ingestHint, "上傳完成：" + okCount + " 成功" + (failCount ? "，" + failCount + " 失敗（僅支援 mp4/jpg）" : ""));
      loadFiles();
      loadSystem();
    });
  }

  function renderKeyframes() {
    if (!el.kfList) return;
    el.kfList.innerHTML = "";
    if (el.kfCount) el.kfCount.textContent = String(state.keyframes.length);
    if (!state.keyframes.length) {
      var empty = document.createElement("li");
      empty.className = "kf-empty";
      empty.textContent = "未設定關鍵影格：匯出時將鎖定目前 360° 視角";
      el.kfList.appendChild(empty);
      return;
    }
    state.keyframes.forEach(function (kf, idx) {
      var li = document.createElement("li");
      var text = document.createElement("span");
      text.textContent = "#" + (idx + 1) + " t=" + kf.t + "s yaw=" + kf.yaw + "° pitch=" + kf.pitch + "° fov=" + kf.fov + "°";
      var rm = document.createElement("button");
      rm.type = "button";
      rm.className = "icon-act del";
      rm.textContent = "✕";
      rm.addEventListener("click", function () {
        state.keyframes.splice(idx, 1);
        renderKeyframes();
      });
      li.appendChild(text);
      li.appendChild(rm);
      el.kfList.appendChild(li);
    });
  }

  function openMtpManager() {
    if (!el.mtpModal) return;
    el.mtpModal.hidden = false;
    refreshMtpFiles();
  }

  function refreshMtpFiles() {
    if (!el.mtpRows) return;
    el.mtpRows.innerHTML = "<tr><td colspan='5'>掃描相機 MTP 中…</td></tr>";
    setHint(el.mtpModalStatus, "");
    api("/api/ingest/mtp/files").then(function (payload) {
      if (!payload.ok) {
        setHint(el.mtpModalSub, "相機未連線（請短按電源 1 秒開機）");
        el.mtpRows.innerHTML = "<tr><td colspan='5'>找不到 LG 360 CAM MTP 裝置：" + (payload.error || "MTP_DEVICE_NOT_FOUND") + "</td></tr>";
        state.mtpItems = [];
        updateMtpDeleteBtn();
        return;
      }
      state.mtpItems = payload.items || [];
      state.mtpSelected = {};
      setHint(el.mtpModalSub, (payload.device || "LG-R105") + " · 共 " + state.mtpItems.length + " 筆檔案");
      renderMtpRows();
    }).catch(function (err) {
      setHint(el.mtpModalSub, "掃描失敗: " + err.message);
    });
  }

  function updateMtpDeleteBtn() {
    var count = Object.keys(state.mtpSelected).length;
    if (el.mtpDeleteSel) {
      el.mtpDeleteSel.disabled = count === 0;
      el.mtpDeleteSel.textContent = count ? "從相機永久刪除選取 (" + count + ")" : "從相機永久刪除選取";
    }
    if (el.mtpCheckAll) {
      el.mtpCheckAll.checked = state.mtpItems.length > 0 && count === state.mtpItems.length;
    }
  }

  function renderMtpRows() {
    if (!el.mtpRows) return;
    el.mtpRows.innerHTML = "";
    if (!state.mtpItems.length) {
      el.mtpRows.innerHTML = "<tr><td colspan='5'>相機記憶卡目前沒有媒體檔案</td></tr>";
      updateMtpDeleteBtn();
      return;
    }
    state.mtpItems.forEach(function (item) {
      var tr = document.createElement("tr");
      var tdChk = document.createElement("td");
      var chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(state.mtpSelected[item.name]);
      chk.addEventListener("change", function () {
        if (chk.checked) state.mtpSelected[item.name] = true;
        else delete state.mtpSelected[item.name];
        updateMtpDeleteBtn();
      });
      tdChk.appendChild(chk);

      var tdName = document.createElement("td");
      tdName.textContent = item.name;
      var tdSize = document.createElement("td");
      tdSize.textContent = ((item.size || 0) / (1024 * 1024)).toFixed(2) + " MB";
      var tdTime = document.createElement("td");
      tdTime.textContent = item.modified || "-";
      var tdState = document.createElement("td");
      var badge = document.createElement("span");
      badge.className = "badge " + (item.already_pulled ? "badge-gpano" : "badge-360");
      badge.textContent = item.already_pulled ? "已在電腦" : "僅在相機";
      tdState.appendChild(badge);

      tr.appendChild(tdChk);
      tr.appendChild(tdName);
      tr.appendChild(tdSize);
      tr.appendChild(tdTime);
      tr.appendChild(tdState);
      el.mtpRows.appendChild(tr);
    });
    updateMtpDeleteBtn();
  }

  function bindUi() {
    // Left bucket tabs
    Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (tab) {
      tab.addEventListener("click", function () {
        Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (node) {
          node.classList.remove("active");
        });
        tab.classList.add("active");
        state.bucket = tab.getAttribute("data-bucket") || "raw";
        state.selectedNames = {};
        loadFiles();
      });
    });

    // Right inspector tabs
    Array.prototype.forEach.call(document.querySelectorAll(".ins-tab"), function (tab) {
      tab.addEventListener("click", function () {
        var target = tab.getAttribute("data-ins");
        Array.prototype.forEach.call(document.querySelectorAll(".ins-tab"), function (node) {
          node.classList.remove("active");
        });
        tab.classList.add("active");
        Array.prototype.forEach.call(document.querySelectorAll(".ins-panel"), function (panel) {
          panel.hidden = panel.getAttribute("data-ins-panel") !== target;
        });
      });
    });

    // Projection mode switch & reset
    var mode360 = document.getElementById("btn-mode-360");
    var modePlanet = document.getElementById("btn-mode-planet");
    var modeRaw = document.getElementById("btn-mode-raw");
    var setProjMode = function (proj) {
      state.projMode = proj;
      if (mode360) mode360.classList.toggle("active", proj === "rectilinear");
      if (modePlanet) modePlanet.classList.toggle("active", proj === "planet");
      if (modeRaw) modeRaw.classList.toggle("active", proj === "raw");
    };
    if (mode360) mode360.addEventListener("click", function () { setProjMode("rectilinear"); });
    if (modePlanet) modePlanet.addEventListener("click", function () { setProjMode("planet"); });
    if (modeRaw) modeRaw.addEventListener("click", function () { setProjMode("raw"); });
    var resetBtn = document.getElementById("btn-reset-view");
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        state.yaw = 0;
        state.pitch = 0;
        state.fov = 90;
      });
    }

    // Header actions
    if (el.pillMtp) el.pillMtp.addEventListener("click", openMtpManager);
    var openMediaRoot = document.getElementById("btn-open-media-root");
    if (openMediaRoot) {
      openMediaRoot.addEventListener("click", function () {
        post("/api/files/open-root", { bucket: "media_root" }).catch(function () {});
      });
    }
    var openRootBtn = document.getElementById("btn-open-root");
    if (openRootBtn) {
      openRootBtn.addEventListener("click", function () {
        post("/api/files/open-root", { bucket: state.bucket }).catch(function () {});
      });
    }
    var refreshBtn = document.getElementById("btn-refresh-files");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", function () {
        loadFiles();
        loadDrives();
        loadSystem();
      });
    }

    if (el.shutdown) {
      var shutdownOverlay = document.getElementById("shutdown-overlay");
      var tryCloseBtn = document.getElementById("btn-try-close-tab");
      if (tryCloseBtn) {
        tryCloseBtn.addEventListener("click", function () {
          window.close();
        });
      }
      var showShutdownDone = function () {
        if (shutdownOverlay) shutdownOverlay.hidden = false;
        setHint(el.sys, "工作台已安全關閉");
        try { window.close(); } catch (e) {}
      };
      var restoreShutdownBtn = function (msg) {
        el.shutdown.disabled = false;
        el.shutdown.textContent = "關閉工作台";
        setHint(el.sys, msg);
      };
      el.shutdown.addEventListener("click", function () {
        if (el.video) {
          el.video.pause();
          el.video.removeAttribute("src");
          try { el.video.load(); } catch (e) {}
        }
        el.shutdown.disabled = true;
        el.shutdown.textContent = "關閉中…";
        setHint(el.sys, "正在安全關閉工作台…");
        post("/api/system/shutdown", {}).then(function (payload) {
          if (payload && payload.ok) {
            showShutdownDone();
          } else {
            restoreShutdownBtn((payload && payload.message) || "此模式無法從網頁關閉");
          }
        }).catch(function () {
          window.setTimeout(function () {
            fetch("/api/system", { cache: "no-store" }).then(function () {
              restoreShutdownBtn("工作台仍在執行，請再按一次或檢查本機行程");
            }).catch(function () {
              showShutdownDone();
            });
          }, 400);
        });
      });
    }

    // Ingest buttons
    var mtpBtn = document.getElementById("btn-mtp");
    if (mtpBtn) {
      mtpBtn.addEventListener("click", function () {
        setHint(el.ingestHint, "從相機拉檔中（大檔可能需要數十秒）…");
        post("/api/ingest/mtp", { overwrite: false }).then(function (payload) {
          setHint(
            el.ingestHint,
            payload.ok
              ? "已拉取 " + payload.pulled + " 檔，略過 " + payload.skipped + " 檔（可點「管理相機內存」清理原檔）"
              : "MTP 裝置未連線，請短按相機電源鍵 1 秒再開機"
          );
          loadFiles();
          loadSystem();
        }).catch(function (err) {
          setHint(el.ingestHint, "拉檔失敗: " + err.message);
        });
      });
    }

    var folderBtn = document.getElementById("btn-folder");
    if (folderBtn) {
      folderBtn.addEventListener("click", function () {
        setHint(el.ingestHint, "正在開啟 Windows 資料夾選擇視窗…");
        post("/api/system/pick-folder", {}).then(function (res) {
          if (res.ok && res.path) {
            ingestFromFolder(res.path);
          } else if (res.cancelled) {
            setHint(el.ingestHint, "已取消選擇資料夾");
          } else {
            setHint(el.ingestHint, "資料夾對話框無法開啟：" + (res.error || ""));
          }
        }).catch(function (err) {
          setHint(el.ingestHint, "資料夾選擇失敗: " + err.message);
        });
      });
    }

    var mtpMgrBtn = document.getElementById("btn-mtp-manager");
    if (mtpMgrBtn) mtpMgrBtn.addEventListener("click", openMtpManager);

    // Drag & drop + file input
    if (el.dropzone && el.uploadInput) {
      el.dropzone.addEventListener("click", function () { el.uploadInput.click(); });
      el.uploadInput.addEventListener("change", function () {
        uploadFiles(el.uploadInput.files);
        el.uploadInput.value = "";
      });
      ["dragenter", "dragover"].forEach(function (evt) {
        el.dropzone.addEventListener(evt, function (e) {
          e.preventDefault();
          el.dropzone.classList.add("dragover");
        });
      });
      ["dragleave", "drop"].forEach(function (evt) {
        el.dropzone.addEventListener(evt, function (e) {
          e.preventDefault();
          el.dropzone.classList.remove("dragover");
        });
      });
      el.dropzone.addEventListener("drop", function (e) {
        uploadFiles(e.dataTransfer && e.dataTransfer.files);
      });
    }

    // Search + batch selection
    if (el.search) el.search.addEventListener("input", renderFiles);
    if (el.selectAll) {
      el.selectAll.addEventListener("change", function () {
        if (el.selectAll.checked) {
          state.files.forEach(function (f) { state.selectedNames[f.name] = true; });
        } else {
          state.selectedNames = {};
        }
        renderFiles();
      });
    }
    if (el.batchDelete) {
      el.batchDelete.addEventListener("click", function () {
        var names = Object.keys(state.selectedNames);
        if (!names.length) return;
        showConfirm("批次刪除本地檔案", "確定要從 " + state.bucket + " 永久刪除這 " + names.length + " 個檔案？").then(function (yes) {
          if (!yes) return;
          post("/api/files/delete-batch", { bucket: state.bucket, filenames: names }).then(function (res) {
            state.selectedNames = {};
            if (state.current && names.indexOf(state.current) !== -1) {
              state.current = null;
              state.currentMeta = null;
            }
            setJobStatus("已批次刪除 " + (res.deleted || []).length + " 個本地檔案", "ok");
            loadFiles();
            loadSystem();
          }).catch(function (err) {
            setJobStatus("批次刪除失敗: " + err.message, "err");
          });
        });
      });
    }

    var revealSel = document.getElementById("btn-reveal-selected");
    if (revealSel) {
      revealSel.addEventListener("click", function () {
        if (!state.current) return;
        post("/api/files/reveal", { bucket: state.bucket, filename: state.current }).catch(function () {});
      });
    }
    var deleteSel = document.getElementById("btn-delete-selected");
    if (deleteSel) {
      deleteSel.addEventListener("click", function () {
        if (state.current) deleteSingleFile(state.bucket, state.current);
      });
    }

    // MTP modal bindings
    var mtpClose = document.getElementById("btn-mtp-close");
    if (mtpClose && el.mtpModal) mtpClose.addEventListener("click", function () { el.mtpModal.hidden = true; });
    var mtpRefresh = document.getElementById("btn-mtp-refresh");
    if (mtpRefresh) mtpRefresh.addEventListener("click", refreshMtpFiles);
    var mtpSelectPulled = document.getElementById("btn-mtp-select-pulled");
    if (mtpSelectPulled) {
      mtpSelectPulled.addEventListener("click", function () {
        state.mtpSelected = {};
        state.mtpItems.forEach(function (i) {
          if (i.already_pulled) state.mtpSelected[i.name] = true;
        });
        renderMtpRows();
      });
    }
    var mtpClearSel = document.getElementById("btn-mtp-clear-sel");
    if (mtpClearSel) {
      mtpClearSel.addEventListener("click", function () {
        state.mtpSelected = {};
        renderMtpRows();
      });
    }
    if (el.mtpCheckAll) {
      el.mtpCheckAll.addEventListener("change", function () {
        state.mtpSelected = {};
        if (el.mtpCheckAll.checked) {
          state.mtpItems.forEach(function (i) { state.mtpSelected[i.name] = true; });
        }
        renderMtpRows();
      });
    }
    var mtpPullAll = document.getElementById("btn-mtp-pull-all");
    if (mtpPullAll) {
      mtpPullAll.addEventListener("click", function () {
        setHint(el.mtpModalStatus, "正在同步相機檔案至電腦…");
        post("/api/ingest/mtp", { overwrite: false }).then(function (payload) {
          setHint(el.mtpModalStatus, "同步完成：拉取 " + payload.pulled + "、略過 " + payload.skipped);
          loadFiles();
          refreshMtpFiles();
        }).catch(function (err) {
          setHint(el.mtpModalStatus, "同步失敗: " + err.message);
        });
      });
    }
    if (el.mtpDeleteSel) {
      el.mtpDeleteSel.addEventListener("click", function () {
        var names = Object.keys(state.mtpSelected);
        if (!names.length) return;
        showConfirm(
          "從 LG 360 CAM 刪除原檔",
          "確定要從相機記憶卡永久刪除 " + names.length + " 個檔案？請確認已在電腦保留需要的檔案。"
        ).then(function (yes) {
          if (!yes) return;
          setHint(el.mtpModalStatus, "正在刪除相機內存檔案…");
          post("/api/ingest/mtp/delete", { names: names }).then(function (res) {
            setHint(el.mtpModalStatus, "相機內存已刪除 " + (res.deleted || 0) + " 筆檔案");
            refreshMtpFiles();
            loadSystem();
          }).catch(function (err) {
            setHint(el.mtpModalStatus, "相機刪檔失敗: " + err.message);
          });
        });
      });
    }

    // Calibration controls
    var readProfileForm = function () {
      var blendVal = Number((document.getElementById("cal-blend") || {}).value);
      return {
        ih_fov: Number((document.getElementById("cal-ih-fov") || {}).value) || 194,
        iv_fov: Number((document.getElementById("cal-iv-fov") || {}).value) || 194,
        blend_deg: Number.isFinite(blendVal) ? blendVal : 14,
        yaw: Number((document.getElementById("cal-yaw") || {}).value) || 0,
        pitch: Number((document.getElementById("cal-pitch") || {}).value) || 0,
        roll: Number((document.getElementById("cal-roll") || {}).value) || 0,
        exposure_balance: Number((document.getElementById("cal-exposure") || {}).value) || 0
      };
    };

    var calPreview = document.getElementById("btn-calibration-preview");
    if (calPreview) {
      calPreview.addEventListener("click", function () {
        if (!state.current) {
          setJobStatus("請先選擇一個 raw 素材", "err");
          return;
        }
        setJobStatus("渲染接縫預覽中…", "busy");
        post("/api/calibration/preview", {
          filename: state.current,
          timestamp_sec: (el.video && el.video.currentTime) ? Number(el.video.currentTime.toFixed(2)) : 0.5,
          profile: readProfileForm()
        }).then(function (payload) {
          var box = document.getElementById("preview-pair");
          var pImg = document.getElementById("img-preview");
          var zImg = document.getElementById("img-seam-zoom");
          var pUrl = payload.preview_url + "?t=" + Date.now();
          if (pImg) pImg.src = pUrl;
          if (zImg) zImg.src = payload.seam_zoom_url + "?t=" + Date.now();
          if (box) box.hidden = false;
          state.sourceLayout = "equirectangular";
          loadImageIntoViewer(pUrl);
          setJobStatus("接縫預覽已更新（360° 視窗與 200% 接縫放大已載入）", "ok");
        }).catch(function (err) {
          setJobStatus("預覽失敗: " + err.message, "err");
        });
      });
    }

    var calSave = document.getElementById("btn-calibration-save");
    if (calSave) {
      calSave.addEventListener("click", function () {
        post("/api/calibration", readProfileForm()).then(function () {
          setJobStatus("雙魚眼校準參數已儲存", "ok");
        }).catch(function (err) {
          setJobStatus("校準儲存失敗: " + err.message, "err");
        });
      });
    }

    // Stitch / GPano / Reframe + Keyframes
    var stitchBtn = document.getElementById("btn-stitch");
    if (stitchBtn) {
      stitchBtn.addEventListener("click", function () {
        if (!state.current) {
          setJobStatus("請先選擇一個 raw 素材", "err");
          return;
        }
        var amEl = document.getElementById("stitch-audio-mode");
        var audioMode = amEl ? amEl.value : "copy";
        post("/api/jobs/stitch", { filename: state.current, audio_mode: audioMode })
          .then(function (payload) { trackJob(payload.job_id, "360° 縫合"); })
          .catch(function (err) { setJobStatus("縫合排程失敗: " + err.message, "err"); });
      });
    }

    var tagPhotoBtn = document.getElementById("btn-tag-photo");
    if (tagPhotoBtn) {
      tagPhotoBtn.addEventListener("click", function () {
        if (!state.current) {
          setJobStatus("請先選擇一張 raw JPG 照片", "err");
          return;
        }
        setJobStatus("寫入 GPano XMP 中…", "busy");
        post("/api/jobs/tag-photo", { filename: state.current })
          .then(function (payload) {
            setJobStatus("照片 GPano 已完成: " + (payload.output_file || ""), "ok");
            loadFiles();
          })
          .catch(function (err) {
            setJobStatus("GPano 寫入失敗: " + err.message, "err");
          });
      });
    }

    if (el.btnCaptureKf) {
      el.btnCaptureKf.addEventListener("click", function () {
        var tVal = (el.video && el.video.duration) ? Number(el.video.currentTime.toFixed(2)) : 0;
        state.keyframes.push({
          t: tVal,
          yaw: Number(state.yaw.toFixed(1)),
          pitch: Number(state.pitch.toFixed(1)),
          roll: 0,
          fov: Number(state.fov.toFixed(1))
        });
        state.keyframes.sort(function (a, b) { return a.t - b.t; });
        renderKeyframes();
        setJobStatus("已新增關鍵影格 t=" + tVal + "s (yaw=" + state.yaw.toFixed(0) + "°)", "ok");
      });
    }
    var clearKfBtn = document.getElementById("btn-clear-kf");
    if (clearKfBtn) {
      clearKfBtn.addEventListener("click", function () {
        state.keyframes = [];
        renderKeyframes();
      });
    }

    var reframeBtn = document.getElementById("btn-reframe");
    if (reframeBtn) {
      reframeBtn.addEventListener("click", function () {
        if (!state.current) {
          setJobStatus("請先選擇一個 stitched 素材", "err");
          return;
        }
        var aspectEl = document.getElementById("reframe-aspect");
        var aspectVal = aspectEl ? aspectEl.value : "9:16";
        var keyframes = state.keyframes.length
          ? state.keyframes
          : [{
            t: 0,
            yaw: Number(state.yaw.toFixed(1)),
            pitch: Number(state.pitch.toFixed(1)),
            roll: 0,
            fov: Number(state.fov.toFixed(1))
          }];
        post("/api/jobs/reframe", {
          filename: state.current,
          aspect: aspectVal,
          keyframes: keyframes
        })
          .then(function (payload) { trackJob(payload.job_id, "Reframe (" + aspectVal + ")"); })
          .catch(function (err) { setJobStatus("Reframe 排程失敗: " + err.message, "err"); });
      });
    }
  }

  function trackJob(jobId, label) {
    setJobStatus(label + " 工作中…", "busy");
    var attempts = 0;
    var timer = window.setInterval(function () {
      attempts += 1;
      api("/api/jobs/" + jobId).then(function (payload) {
        if (payload.status === "done") {
          window.clearInterval(timer);
          setJobStatus(label + " 完成: " + (payload.output_file || ""), "ok");
          loadFiles();
          loadSystem();
        } else if (payload.status === "failed") {
          window.clearInterval(timer);
          setJobStatus(label + " 失敗: " + (payload.error || ""), "err");
        } else if (attempts > 240) {
          window.clearInterval(timer);
          setJobStatus(label + " 逾時", "err");
        }
      }).catch(function (err) {
        window.clearInterval(timer);
        setJobStatus(label + " 狀態查詢失敗: " + err.message, "err");
      });
    }, 1000);
  }

  function boot() {
    bindViewer();
    bindVideoEvents();
    bindUi();
    initGl();
    loadCalibration();
    loadSystem();
    loadDrives();
    loadFiles();
    syncTransportState();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.R105Studio = { state: state };
})();
