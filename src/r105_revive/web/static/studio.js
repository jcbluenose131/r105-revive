/* R105-Revive Web Studio: native WebGL ray-casting 360 degree player.
   No mesh, no pole distortion, and the yaw/pitch/fov values shown in the HUD can
   be copied straight into an FFmpeg reframe command. */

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
    "varying vec2 v_uv;",
    "",
    "const float PI = 3.14159265359;",
    "",
    "void main() {",
    "    float halfW = tan(u_fov * 0.5);",
    "    float halfH = halfW / max(u_aspect, 0.1);",
    "    vec3 dir = normalize(vec3(v_uv.x * halfW, v_uv.y * halfH, 1.0));",
    "",
    "    float cp = cos(u_pitch);",
    "    float sp = sin(u_pitch);",
    "    vec3 dirP = vec3(dir.x, dir.y * cp - dir.z * sp, dir.y * sp + dir.z * cp);",
    "",
    "    float cy = cos(u_yaw);",
    "    float sy = sin(u_yaw);",
    "    vec3 dirW = vec3(dirP.x * cy + dirP.z * sy, dirP.y, -dirP.x * sy + dirP.z * cy);",
    "",
    "    float lon = atan(dirW.x, dirW.z);",
    "    float lat = asin(clamp(dirW.y, -1.0, 1.0));",
    "    vec2 equirectUV = vec2(fract(0.5 + lon / (2.0 * PI)), clamp(0.5 - lat / PI, 0.0, 1.0));",
    "    gl_FragColor = texture2D(u_tex, equirectUV);",
    "}"
  ].join("\n");

  var el = {
    canvas: document.getElementById("viewer"),
    empty: document.getElementById("viewer-empty"),
    video: document.getElementById("src-video"),
    hudYaw: document.getElementById("hud-yaw"),
    hudPitch: document.getElementById("hud-pitch"),
    hudFov: document.getElementById("hud-fov"),
    sys: document.getElementById("sys-line"),
    systemCard: document.getElementById("system-card"),
    files: document.getElementById("file-list"),
    ingestHint: document.getElementById("ingest-hint"),
    jobHint: document.getElementById("job-hint"),
    banner: document.getElementById("ffmpeg-banner"),
    shutdown: document.getElementById("btn-shutdown")
  };

  var state = {
    yaw: 0,
    pitch: 0,
    fov: 90,
    bucket: "raw",
    files: [],
    current: null,
    gl: null,
    program: null,
    texture: null,
    ready: false,
    hasMedia: false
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

  function setHint(node, text) {
    if (node) node.textContent = text;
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

  function initGl() {
    if (!el.canvas) return false;
    var gl = null;
    try {
      gl = el.canvas.getContext("webgl", { antialias: true, preserveDrawingBuffer: true });
    } catch (err) {
      gl = null;
    }
    if (!gl) {
      setHint(el.empty, "此環境未提供 WebGL，預覽停用（其他功能正常）");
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
        new Uint8Array([0, 0, 0, 255])
      );

      state.gl = gl;
      state.program = program;
      state.texture = texture;
      state.ready = true;
      render();
      return true;
    } catch (err) {
      setHint(el.empty, "WebGL 初始化失敗: " + err.message);
      return false;
    }
  }

  function uploadTextureSource(source) {
    var gl = state.gl;
    if (!gl || !state.texture || !source) return false;
    try {
      gl.bindTexture(gl.TEXTURE_2D, state.texture);
      gl.texImage2D(
        gl.TEXTURE_2D,
        0,
        gl.RGBA,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        source
      );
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
        setHint(el.empty, "360° 預覽貼圖寫入失敗");
      }
    };
    img.onerror = function () {
      setHint(el.empty, "無法載入預覽圖片");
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
      setHint(el.empty, "貼圖更新失敗: " + err.message);
    }
  }

  function render() {
    var gl = state.gl;
    if (!gl) return;
    var program = state.program;
    gl.viewport(0, 0, el.canvas.width, el.canvas.height);
    gl.useProgram(program);
    gl.uniform1f(gl.getUniformLocation(program, "u_yaw"), (state.yaw * Math.PI) / 180);
    gl.uniform1f(gl.getUniformLocation(program, "u_pitch"), (state.pitch * Math.PI) / 180);
    gl.uniform1f(gl.getUniformLocation(program, "u_fov"), (state.fov * Math.PI) / 180);
    gl.uniform1f(
      gl.getUniformLocation(program, "u_aspect"),
      el.canvas.width / Math.max(1, el.canvas.height)
    );
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    updateHud();
    window.requestAnimationFrame(render);
  }

  function updateHud() {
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
      state.fov = Math.max(20, Math.min(120, state.fov + (event.deltaY > 0 ? 2 : -2)));
    }, { passive: false });
  }

  function loadSystem() {
    return api("/api/system").then(function (payload) {
      var encoder = (payload.encoder && payload.encoder.codec) || "-";
      var sys = encoder + " | ffmpeg " + (payload.ffmpeg_ok ? "OK" : "MISSING") +
        " | 剩餘 " + payload.free_gb + " GB";
      setHint(el.sys, sys);
      if (el.systemCard) {
        el.systemCard.innerHTML = "";
        var rows = [
          ["編碼器", encoder],
          ["後端", (payload.encoder && payload.encoder.backend) || "-"],
          ["NVIDIA VRAM", payload.encoder && payload.encoder.uses_nvidia_vram ? "是" : "否"],
          ["FFmpeg", payload.ffmpeg_ok ? "OK" : "MISSING"],
          ["可用空間", payload.free_gb + " GB"],
          ["MTP 裝置", (payload.mtp_devices || []).length
            ? payload.mtp_devices[0].name + " (" + payload.mtp_devices[0].item_count + ")"
            : "未連線"]
        ];
        rows.push(["執行模式", payload.portable_mode ? "可攜版" : "開發態"]);
        rows.push(["ffprobe", payload.ffprobe_ok ? "OK" : "MISSING"]);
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

  function loadFiles() {
    return api("/api/media").then(function (payload) {
      state.files = payload[state.bucket] || [];
      renderFiles();
    }).catch(function (err) {
      setHint(el.ingestHint, "素材清單載入失敗: " + err.message);
    });
  }

  function renderFiles() {
    if (!el.files) return;
    el.files.innerHTML = "";
    state.files.forEach(function (item) {
      var li = document.createElement("li");
      var name = document.createElement("span");
      name.textContent = item.name;
      var meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = item.size_mb + " MB";
      li.appendChild(name);
      li.appendChild(meta);
      li.addEventListener("click", function () {
        selectFile(item.name);
        Array.prototype.forEach.call(el.files.children, function (node) {
          node.classList.remove("active");
        });
        li.classList.add("active");
      });
      el.files.appendChild(li);
    });
    if (!state.files.length) {
      var li = document.createElement("li");
      li.textContent = "（尚無素材）";
      el.files.appendChild(li);
    }
  }

  function bindVideoEvents() {
    if (!el.video) return;
    el.video.addEventListener("seeked", drawVideoToTexture);
    el.video.addEventListener("canplay", drawVideoToTexture);
    el.video.addEventListener("timeupdate", function () {
      if (!el.video.paused) drawVideoToTexture();
    });
    el.video.addEventListener("loadeddata", function () {
      drawVideoToTexture();
      try {
        el.video.currentTime = 0.5;
      } catch (err) {
        /* some codecs refuse to seek before metadata, ignore */
      }
    });
    el.video.addEventListener("error", function () {
      if (state.current && /\.(jpg|jpeg)$/i.test(state.current)) return;
      if (el.empty) el.empty.style.display = "flex";
      setHint(el.empty, "此檔案無法在瀏覽器直接解碼，請改用「預覽接縫」或 stitched 資料夾的 mp4");
    });
  }

  function selectFile(name) {
    state.current = name;
    var url = "/api/files/" + state.bucket + "/" + encodeURIComponent(name);
    if (/\.(jpg|jpeg)$/i.test(name)) {
      if (el.video) {
        el.video.pause();
        el.video.removeAttribute("src");
      }
      loadImageIntoViewer(url);
      return;
    }
    if (!el.video) return;
    el.video.src = url;
    el.video.load();
    var play = el.video.play();
    if (play && typeof play.catch === "function") {
      play.catch(function () {
        /* autoplay may be blocked, the seeked frame is enough for the preview */
      });
    }
    if (el.empty) el.empty.style.display = "none";
  }

  function bindUi() {
    Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (tab) {
      tab.addEventListener("click", function () {
        Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (node) {
          node.classList.remove("active");
        });
        tab.classList.add("active");
        state.bucket = tab.getAttribute("data-bucket") || "raw";
        loadFiles();
      });
    });

    if (el.shutdown) {
      el.shutdown.addEventListener("click", function () {
        el.shutdown.disabled = true;
        setHint(el.sys, "正在關閉工作台…");
        post("/api/system/shutdown", {}).then(function (payload) {
          setHint(el.sys, payload.message || "已送出關閉要求");
        }).catch(function () {
          setHint(el.sys, "關閉要求失敗，請直接關閉視窗");
        });
      });
    }

    var mtpBtn = document.getElementById("btn-mtp");
    if (mtpBtn) {
      mtpBtn.addEventListener("click", function () {
        setHint(el.ingestHint, "拉檔中…");
        post("/api/ingest/mtp", { overwrite: false }).then(function (payload) {
          setHint(
            el.ingestHint,
            payload.ok
              ? "已拉取 " + payload.pulled + " 檔，略過 " + payload.skipped + " 檔"
              : "MTP 裝置未連線，請短按相機電源鍵 1 秒再開機"
          );
          loadFiles();
        }).catch(function (err) {
          setHint(el.ingestHint, "拉檔失敗: " + err.message);
        });
      });
    }

    var calSave = document.getElementById("btn-calibration-save");
    var readProfileForm = function () {
      return {
        ih_fov: Number((document.getElementById("cal-ih-fov") || {}).value) || 192,
        iv_fov: Number((document.getElementById("cal-iv-fov") || {}).value) || 192,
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
          setHint(el.jobHint, "請先選擇一個 raw 影片");
          return;
        }
        setHint(el.jobHint, "渲染接縫預覽中…");
        post("/api/calibration/preview", {
          filename: state.current,
          timestamp_sec: 0.5,
          profile: readProfileForm()
        }).then(function (payload) {
          var box = document.getElementById("preview-pair");
          var pImg = document.getElementById("img-preview");
          var zImg = document.getElementById("img-seam-zoom");
          var pUrl = payload.preview_url + "?t=" + Date.now();
          if (pImg) pImg.src = pUrl;
          if (zImg) zImg.src = payload.seam_zoom_url + "?t=" + Date.now();
          if (box) box.hidden = false;
          loadImageIntoViewer(pUrl);
          setHint(el.jobHint, "接縫預覽已更新（360° 視窗已載入）");
        }).catch(function (err) {
          setHint(el.jobHint, "預覽失敗: " + err.message);
        });
      });
    }

    if (calSave) {
      calSave.addEventListener("click", function () {
        post("/api/calibration", readProfileForm()).then(function () {
          setHint(el.jobHint, "校準已儲存");
        }).catch(function (err) {
          setHint(el.jobHint, "校準儲存失敗: " + err.message);
        });
      });
    }

    var stitchBtn = document.getElementById("btn-stitch");
    if (stitchBtn) {
      stitchBtn.addEventListener("click", function () {
        if (!state.current) {
          setHint(el.jobHint, "請先選擇一個 raw 素材");
          return;
        }
        post("/api/jobs/stitch", { filename: state.current, audio_mode: "copy" })
          .then(function (payload) {
            trackJob(payload.job_id, "縫合");
          })
          .catch(function (err) {
            setHint(el.jobHint, "縫合排程失敗: " + err.message);
          });
      });
    }

    var tagPhotoBtn = document.getElementById("btn-tag-photo");
    if (tagPhotoBtn) {
      tagPhotoBtn.addEventListener("click", function () {
        if (!state.current) {
          setHint(el.jobHint, "請先選擇一張 raw JPG 照片");
          return;
        }
        setHint(el.jobHint, "寫入 GPano XMP 中…");
        post("/api/jobs/tag-photo", { filename: state.current })
          .then(function (payload) {
            setHint(el.jobHint, "照片 GPano 已完成: " + (payload.output_file || ""));
            loadFiles();
          })
          .catch(function (err) {
            setHint(el.jobHint, "GPano 寫入失敗: " + err.message);
          });
      });
    }

    var reframeBtn = document.getElementById("btn-reframe");
    if (reframeBtn) {
      reframeBtn.addEventListener("click", function () {
        if (!state.current) {
          setHint(el.jobHint, "請先選擇一個 stitched 素材");
          return;
        }
        var aspectEl = document.getElementById("reframe-aspect");
        var aspectVal = aspectEl ? aspectEl.value : "9:16";
        post("/api/jobs/reframe", {
          filename: state.current,
          aspect: aspectVal,
          keyframes: [{
            t: 0,
            yaw: Number(state.yaw.toFixed(1)),
            pitch: Number(state.pitch.toFixed(1)),
            roll: 0,
            fov: Number(state.fov.toFixed(1))
          }]
        })
          .then(function (payload) {
            trackJob(payload.job_id, "Reframe (" + aspectVal + ")");
          })
          .catch(function (err) {
            setHint(el.jobHint, "Reframe 排程失敗: " + err.message);
          });
      });
    }
  }

  function trackJob(jobId, label) {
    setHint(el.jobHint, label + " 工作中…");
    var attempts = 0;
    var timer = window.setInterval(function () {
      attempts += 1;
      api("/api/jobs/" + jobId).then(function (payload) {
        if (payload.status === "done") {
          window.clearInterval(timer);
          setHint(el.jobHint, label + " 完成: " + (payload.output_file || ""));
          loadFiles();
        } else if (payload.status === "failed") {
          window.clearInterval(timer);
          setHint(el.jobHint, label + " 失敗: " + (payload.error || ""));
        } else if (attempts > 240) {
          window.clearInterval(timer);
          setHint(el.jobHint, label + " 逾時");
        }
      }).catch(function (err) {
        window.clearInterval(timer);
        setHint(el.jobHint, label + " 狀態查詢失敗: " + err.message);
      });
    }, 1000);
  }

  function boot() {
    bindViewer();
    bindVideoEvents();
    bindUi();
    initGl();
    loadSystem();
    loadFiles();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.R105Studio = { state: state };
})();
