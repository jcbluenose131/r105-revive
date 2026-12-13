'''FastAPI control plane of the R105-Revive Web Studio.'''

from __future__ import annotations

import ctypes
import hashlib
import shutil
import string
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..config import Settings
from ..media.calibration import CalibrationProfile, load_profile, save_profile
from ..media.encoder import detect_best_encoder
from ..media.metadata import inject_photo_gpano_metadata, inject_video_360_metadata
from ..media.probe import MEDIA_SUFFIXES, probe_file
from ..media.reframe import Keyframe, reframe_video
from ..media.stitcher import render_preview, stitch
from ..paths import is_frozen, subprocess_kwargs, web_static_dir

settings = Settings()
settings.ensure_dirs()

STATIC_DIR = web_static_dir()

app = FastAPI(title="R105-Revive Studio", version="0.1.0")

JOBS: dict = {}
JOBS_LOCK = threading.Lock()
_PROBE_CACHE: dict[tuple[str, int, int], dict] = {}
_PROBE_CACHE_LOCK = threading.Lock()

_SHUTDOWN_HOOK = None


def set_shutdown_hook(fn):
    """Register the callback used by the portable launcher to stop the server."""
    global _SHUTDOWN_HOOK
    _SHUTDOWN_HOOK = fn


def _tool_ok(tool_bin: str) -> bool:
    return shutil.which(tool_bin) is not None or Path(tool_bin).is_file()


def buckets():
    return {
        "raw": settings.raw_dir,
        "stitched_360": settings.stitched_dir,
        "reframe": settings.reframe_dir,
        "calibration": settings.calibration_dir,
    }


class IngestMtpRequest(BaseModel):
    overwrite: bool = False


class IngestFolderRequest(BaseModel):
    source_dir: str
    copy_files: bool = True


class ProbeRequest(BaseModel):
    path: str


class PreviewRequest(BaseModel):
    filename: str
    timestamp_sec: float = 0.0
    profile: CalibrationProfile = Field(default_factory=CalibrationProfile)


class StitchRequest(BaseModel):
    filename: str
    audio_mode: str = "copy"
    prefer_hevc: bool = False


class ReframeRequest(BaseModel):
    filename: str
    aspect: str = "16:9"
    keyframes: list = Field(default_factory=list)


class TagPhotoRequest(BaseModel):
    filename: str


class FileRefRequest(BaseModel):
    bucket: str = "raw"
    filename: str


class BatchDeleteRequest(BaseModel):
    bucket: str
    filenames: list[str] = Field(default_factory=list)


class OpenRootRequest(BaseModel):
    bucket: str = "raw"


class MtpDeleteRequest(BaseModel):
    names: list[str] = Field(default_factory=list)


def _update_job(job_id: str, **fields):
    with JOBS_LOCK:
        job = JOBS.setdefault(job_id, {"job_id": job_id, "started_at": time.time()})
        job.update(fields)
        return dict(job)


def _job_view(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return None
        view = dict(job)
    started = view.get("started_at")
    finished = view.get("finished_at")
    if started and finished:
        view["elapsed_sec"] = round(finished - started, 3)
    elif started:
        view["elapsed_sec"] = round(time.time() - started, 3)
    else:
        view["elapsed_sec"] = 0.0
    view.setdefault("status", "queued")
    view.setdefault("output_file", None)
    view.setdefault("error", None)
    return view


def _spawn(job_id: str, work):
    def runner():
        _update_job(job_id, status="running")
        try:
            output = work()
            _update_job(
                job_id,
                status="done",
                output_file=str(output) if output else None,
                finished_at=time.time(),
                error=None,
            )
        except Exception as exc:  # pragma: no cover - defensive
            _update_job(job_id, status="failed", error=str(exc), finished_at=time.time())

    threading.Thread(target=runner, daemon=True).start()


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/system")
def system():
    encoder = detect_best_encoder(
        settings.ffmpeg_bin, override=settings.encoder_override
    )
    devices = []
    try:
        from ..ingest.mtp_windows import list_mtp_items

        payload = list_mtp_items()
        if payload.get("ok"):
            devices.append(
                {
                    "name": payload.get("device"),
                    "item_count": len(payload.get("items") or []),
                    "connected": True,
                }
            )
    except Exception:
        devices = []

    free_bytes = shutil.disk_usage(settings.media_root).free
    return {
        "encoder": encoder.to_dict(),
        "ffmpeg_ok": _tool_ok(settings.ffmpeg_bin),
        "ffprobe_ok": _tool_ok(settings.ffprobe_bin),
        "ffmpeg_path": settings.ffmpeg_bin,
        "portable_mode": is_frozen(),
        "media_root": str(settings.media_root),
        "free_gb": round(free_bytes / (1024 ** 3), 2),
        "mtp_devices": devices,
    }


@app.post("/api/system/shutdown")
def system_shutdown():
    if _SHUTDOWN_HOOK is not None:
        threading.Timer(0.15, _SHUTDOWN_HOOK).start()
        return JSONResponse(
            {"ok": True, "message": "工作台正在安全關閉，可拔除相機 USB 並關閉分頁"},
            headers={"Connection": "close"},
        )
    return JSONResponse(
        {"ok": False, "message": "Shutdown hook only active in launcher mode"},
        headers={"Connection": "close"},
    )


@app.post("/api/ingest/mtp")
def ingest_mtp(request: IngestMtpRequest):
    from ..ingest.mtp_windows import MtpError, pull_from_mtp

    try:
        result = pull_from_mtp(settings.raw_dir, overwrite=request.overwrite)
    except MtpError as exc:
        return {
            "ok": False,
            "device": None,
            "pulled": 0,
            "skipped": 0,
            "items": [],
            "error": str(exc),
        }
    items = result.get("items") or []
    return {
        "ok": bool(result.get("ok")),
        "device": result.get("device"),
        "pulled": sum(1 for i in items if i.get("status") == "pulled"),
        "skipped": sum(1 for i in items if i.get("status") == "skipped"),
        "items": items,
        "error": result.get("error"),
    }


@app.get("/api/ingest/drives")
def ingest_drives():
    drives = []
    if sys.platform != "win32":
        return {"drives": drives}
    get_type = ctypes.windll.kernel32.GetDriveTypeW
    for letter in string.ascii_uppercase:
        if letter in ("A", "B", "C"):
            continue
        root = Path(f"{letter}:\\")
        try:
            if get_type(str(root)) != 2 or not root.exists():  # DRIVE_REMOVABLE == 2
                continue
        except OSError:
            continue
        dcim = root / "DCIM"
        scan_root = dcim if dcim.is_dir() else root
        media_count = 0
        try:
            for item in scan_root.rglob("*"):
                if item.is_file() and item.suffix.lower() in MEDIA_SUFFIXES:
                    media_count += 1
                    if media_count >= 500:
                        break
        except OSError:
            pass
        drives.append(
            {
                "letter": letter,
                "path": str(scan_root),
                "has_dcim": dcim.is_dir(),
                "media_count": media_count,
            }
        )
    return {"drives": drives}


@app.post("/api/system/pick-folder")
def pick_folder():
    if sys.platform != "win32":
        return {"ok": False, "cancelled": False, "path": "", "error": "WINDOWS_ONLY"}
    ps_script = "\n".join(
        [
            "Add-Type -AssemblyName System.Windows.Forms",
            "$owner = New-Object System.Windows.Forms.Form",
            "$owner.TopMost = $true",
            "$owner.StartPosition = 'Manual'",
            "$owner.Location = New-Object System.Drawing.Point(-32000, -32000)",
            "$owner.ShowInTaskbar = $false",
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog",
            "$dlg.Description = '選擇要匯入的 LG 360 CAM 素材資料夾 (例如 microSD 記憶卡 DCIM)'",
            "$dlg.ShowNewFolderButton = $false",
            "$res = $dlg.ShowDialog($owner)",
            "$owner.Dispose()",
            "if ($res -eq [System.Windows.Forms.DialogResult]::OK) {",
            "    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8",
            "    Write-Output $dlg.SelectedPath",
            "}",
        ]
    )
    ps_bin = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell"
    tmp_dir = Path(tempfile.mkdtemp(prefix="r105_pick_"))
    script_path = tmp_dir / "pick_folder.ps1"
    script_path.write_text(ps_script, encoding="utf-8-sig")
    try:
        proc = subprocess.run(
            [ps_bin, "-Sta", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            **subprocess_kwargs(),
        )
        chosen = (proc.stdout or "").strip()
        if chosen:
            return {"ok": True, "cancelled": False, "path": chosen}
        return {"ok": False, "cancelled": True, "path": ""}
    except Exception as exc:
        return {"ok": False, "cancelled": False, "path": "", "error": str(exc)}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@app.get("/api/ingest/mtp/files")
def list_mtp_files():
    from ..ingest.mtp_windows import MtpError, list_mtp_items

    try:
        payload = list_mtp_items()
    except MtpError as exc:
        return {"ok": False, "device": None, "items": [], "error": str(exc)}
    raw_sizes = {}
    if settings.raw_dir.exists():
        for p in settings.raw_dir.iterdir():
            if p.is_file():
                try:
                    raw_sizes[p.name.lower()] = p.stat().st_size
                except OSError:
                    pass
    enriched = []
    for item in payload.get("items") or []:
        row = dict(item)
        name_lower = str(row.get("name", "")).lower()
        size = int(row.get("size") or 0)
        local_size = raw_sizes.get(name_lower)
        row["already_pulled"] = bool(local_size is not None and (size <= 0 or local_size == size))
        enriched.append(row)
    return {
        "ok": bool(payload.get("ok")),
        "device": payload.get("device"),
        "items": enriched,
        "error": payload.get("error"),
    }


@app.post("/api/ingest/mtp/delete")
def delete_mtp_files(request: MtpDeleteRequest):
    from ..ingest.mtp_windows import MtpError, delete_mtp_items

    try:
        payload = delete_mtp_items(request.names)
    except MtpError as exc:
        return {"ok": False, "device": None, "deleted": 0, "items": [], "error": str(exc)}
    items = payload.get("items") or []
    return {
        "ok": bool(payload.get("ok")),
        "device": payload.get("device"),
        "deleted": sum(1 for i in items if i.get("status") == "deleted"),
        "items": items,
        "error": payload.get("error"),
    }


@app.post("/api/ingest/folder")
def ingest_folder(request: IngestFolderRequest):
    from ..ingest.folder import pull_from_folder

    try:
        result = pull_from_folder(
            Path(request.source_dir), settings.raw_dir, copy_files=request.copy_files
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    items = result.get("items") or []
    return {
        "ok": True,
        "device": result.get("device"),
        "pulled": sum(1 for i in items if i.get("status") == "pulled"),
        "skipped": sum(1 for i in items if i.get("status") == "skipped"),
        "items": items,
    }


def _probe_cached(path: Path) -> dict:
    try:
        st = path.stat()
    except OSError:
        return {}
    key = (str(path), int(st.st_mtime_ns), int(st.st_size))
    with _PROBE_CACHE_LOCK:
        cached = _PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    report = probe_file(path, ffprobe_bin=settings.ffprobe_bin)
    payload = report.to_dict()
    summary = {
        "duration_sec": payload["duration_sec"],
        "format_name": payload["format_name"],
        "detected_layout": payload.get("detected_layout", "unknown"),
        "has_gpano": payload.get("has_gpano", False),
        "streams": payload["streams"],
        "error": payload["error"],
    }
    with _PROBE_CACHE_LOCK:
        if len(_PROBE_CACHE) > 2048:
            _PROBE_CACHE.clear()
        _PROBE_CACHE[key] = summary
    return summary


def _bucket_entries(directory: Path):
    entries = []
    if not directory.exists():
        return entries
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        st = path.stat()
        summary = {
            "name": path.name,
            "size_mb": round(st.st_size / (1024 ** 2), 3),
            "mtime": int(st.st_mtime),
            "probe": {},
        }
        if path.suffix.lower() in MEDIA_SUFFIXES:
            summary["probe"] = _probe_cached(path)
        entries.append(summary)
    return entries


@app.get("/api/media")
def media():
    return {
        "raw": _bucket_entries(settings.raw_dir),
        "stitched_360": _bucket_entries(settings.stitched_dir),
        "reframe": _bucket_entries(settings.reframe_dir),
    }


@app.post("/api/probe")
def probe(request: ProbeRequest):
    path = Path(request.path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="FILE_NOT_FOUND: %s" % path)
    return probe_file(path, ffprobe_bin=settings.ffprobe_bin).to_dict()


@app.get("/api/calibration")
def get_calibration():
    return load_profile(settings.calibration_dir).model_dump()


@app.post("/api/calibration")
def put_calibration(profile: CalibrationProfile):
    save_profile(settings.calibration_dir, profile)
    return profile.model_dump()


@app.post("/api/calibration/preview")
def calibration_preview(request: PreviewRequest):
    source = settings.raw_dir / request.filename
    if not source.exists():
        raise HTTPException(status_code=404, detail="FILE_NOT_FOUND: %s" % request.filename)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    preview_path = settings.calibration_dir / ("preview_%s.jpg" % stamp)
    zoom_path = settings.calibration_dir / ("seam_zoom_%s.jpg" % stamp)
    result = render_preview(
        source,
        request.profile,
        preview_path,
        zoom_path,
        timestamp_sec=request.timestamp_sec,
        ffmpeg_bin=settings.ffmpeg_bin,
    )
    if not result["ok"]:
        raise HTTPException(status_code=500, detail=result["error"])
    return {
        "preview_url": "/api/files/calibration/%s" % preview_path.name,
        "seam_zoom_url": "/api/files/calibration/%s" % zoom_path.name,
        "profile": request.profile.model_dump(),
    }


@app.post("/api/jobs/stitch")
def jobs_stitch(request: StitchRequest):
    source = settings.raw_dir / request.filename
    if not source.exists():
        raise HTTPException(status_code=404, detail="FILE_NOT_FOUND: %s" % request.filename)
    job_id = uuid.uuid4().hex[:12]
    _update_job(job_id, status="queued", output_file=None, error=None)
    target = settings.stitched_dir / (source.stem + "_360.mp4")
    profile = load_profile(settings.calibration_dir)
    profile.audio_mode = request.audio_mode

    def work():
        encoder = detect_best_encoder(
            settings.ffmpeg_bin,
            prefer_hevc=request.prefer_hevc,
            override=settings.encoder_override,
        )
        result = stitch(
            source,
            target,
            profile,
            settings.ffmpeg_bin,
            encoder=encoder,
            vram_lock_addr=settings.vram_lock_addr,
            gpu_device=settings.gpu_device,
        )
        if not result["ok"]:
            raise RuntimeError(result["error"])
        meta = inject_video_360_metadata(target, target, source_tag="r105-revive")
        if not meta.ok:
            raise RuntimeError(meta.details)
        return target

    _spawn(job_id, work)
    return {"job_id": job_id, "status": "queued"}


@app.post("/api/jobs/reframe")
def jobs_reframe(request: ReframeRequest):
    source = settings.stitched_dir / request.filename
    if not source.exists():
        raise HTTPException(status_code=404, detail="FILE_NOT_FOUND: %s" % request.filename)
    job_id = uuid.uuid4().hex[:12]
    _update_job(job_id, status="queued", output_file=None, error=None)
    target = settings.reframe_dir / (
        "%s_%s.mp4" % (source.stem, request.aspect.replace(":", "x"))
    )
    keyframes = [
        Keyframe(**{k: v for k, v in dict(kf).items() if k in Keyframe.model_fields})
        for kf in request.keyframes
    ] or [Keyframe()]

    def work():
        encoder = detect_best_encoder(
            settings.ffmpeg_bin, override=settings.encoder_override
        )
        result = reframe_video(
            source,
            target,
            keyframes,
            aspect=request.aspect,
            ffmpeg_bin=settings.ffmpeg_bin,
            ffprobe_bin=settings.ffprobe_bin,
            encoder=encoder,
            vram_lock_addr=settings.vram_lock_addr,
            gpu_device=settings.gpu_device,
        )
        if not result["ok"]:
            raise RuntimeError(result["error"])
        return target

    _spawn(job_id, work)
    return {"job_id": job_id, "status": "queued"}


@app.post("/api/jobs/tag-photo")
def jobs_tag_photo(request: TagPhotoRequest):
    source = settings.raw_dir / request.filename
    if not source.exists():
        raise HTTPException(status_code=404, detail="FILE_NOT_FOUND: %s" % request.filename)
    if source.suffix.lower() not in {".jpg", ".jpeg"}:
        raise HTTPException(status_code=400, detail="NOT_A_JPEG: %s" % request.filename)
    target = settings.stitched_dir / ("%s_gpano.jpg" % source.stem)
    res = inject_photo_gpano_metadata(source, target)
    if not res.ok:
        raise HTTPException(status_code=500, detail=res.details)
    return {"ok": True, "output_file": str(target), "details": res.details}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    view = _job_view(job_id)
    if view is None:
        raise HTTPException(status_code=404, detail="UNKNOWN_JOB")
    return view


def _media_type(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".mp4":
        return "video/mp4"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".json":
        return "application/json"
    return "application/octet-stream"


def _resolve_bucket_file(bucket: str, filename: str, must_exist: bool = True) -> Path:
    root = buckets().get(bucket)
    if root is None:
        raise HTTPException(status_code=404, detail="UNKNOWN_BUCKET")
    if not filename or Path(filename).name != filename or filename.startswith("."):
        raise HTTPException(status_code=400, detail="INVALID_FILENAME")
    root = root.resolve()
    path = (root / filename).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(status_code=400, detail="PATH_ESCAPE")
    if must_exist and not path.is_file():
        raise HTTPException(status_code=404, detail="FILE_NOT_FOUND")
    return path


def _thumbs_dir() -> Path:
    d = settings.calibration_dir / ".thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _remove_cached_thumbs(bucket: str, filename: str) -> None:
    tdir = settings.calibration_dir / ".thumbs"
    if not tdir.is_dir():
        return
    prefix = hashlib.sha1(f"{bucket}:{filename}".encode("utf-8")).hexdigest()[:16]
    for p in tdir.glob(f"{prefix}_*.jpg"):
        p.unlink(missing_ok=True)


@app.post("/api/files/upload")
async def upload_raw_file(
    request: Request,
    filename: str = Query(..., description="Original media filename"),
    bucket: str = Query("raw"),
):
    if bucket not in ("raw", "stitched_360"):
        raise HTTPException(status_code=400, detail="UPLOAD_BUCKET_NOT_ALLOWED")
    clean_name = Path(unquote(filename)).name
    if not clean_name or Path(clean_name).suffix.lower() not in MEDIA_SUFFIXES:
        raise HTTPException(status_code=400, detail="UNSUPPORTED_MEDIA_TYPE")
    dest = _resolve_bucket_file(bucket, clean_name, must_exist=False)
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="EMPTY_BODY")
    tmp = dest.with_name(f".upload_{uuid.uuid4().hex[:8]}_{clean_name}")
    tmp.write_bytes(data)
    shutil.move(str(tmp), str(dest))
    _remove_cached_thumbs(bucket, clean_name)
    return {
        "ok": True,
        "bucket": bucket,
        "name": clean_name,
        "size_mb": round(dest.stat().st_size / (1024 ** 2), 3),
    }


@app.post("/api/files/delete-batch")
def delete_files_batch(request: BatchDeleteRequest):
    if request.bucket not in ("raw", "stitched_360", "reframe", "calibration"):
        raise HTTPException(status_code=404, detail="UNKNOWN_BUCKET")
    deleted = []
    missing = []
    for name in request.filenames:
        try:
            path = _resolve_bucket_file(request.bucket, name, must_exist=True)
        except HTTPException as exc:
            if exc.status_code == 404 and exc.detail == "FILE_NOT_FOUND":
                missing.append(name)
                continue
            raise
        path.unlink()
        _remove_cached_thumbs(request.bucket, name)
        deleted.append(name)
    return {"ok": True, "bucket": request.bucket, "deleted": deleted, "missing": missing}


@app.post("/api/files/reveal")
def reveal_file(request: FileRefRequest):
    path = _resolve_bucket_file(request.bucket, request.filename, must_exist=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", f"/select,{path}"], **subprocess_kwargs())
        return {"ok": True, "path": str(path)}
    return {"ok": False, "path": str(path), "message": "WINDOWS_ONLY"}


@app.post("/api/files/open-root")
def open_root(request: OpenRootRequest):
    target = buckets().get(request.bucket) or settings.media_root
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", str(target.resolve())], **subprocess_kwargs())
        return {"ok": True, "path": str(target.resolve())}
    return {"ok": False, "path": str(target.resolve()), "message": "WINDOWS_ONLY"}


@app.delete("/api/files/{bucket}/{filename}")
def delete_file(bucket: str, filename: str):
    path = _resolve_bucket_file(bucket, filename, must_exist=True)
    path.unlink()
    _remove_cached_thumbs(bucket, filename)
    return {"ok": True, "bucket": bucket, "deleted": filename}


@app.get("/api/files/thumb/{bucket}/{filename}")
def serve_thumbnail(bucket: str, filename: str):
    path = _resolve_bucket_file(bucket, filename, must_exist=True)
    if path.suffix.lower() not in MEDIA_SUFFIXES:
        raise HTTPException(status_code=404, detail="NO_THUMB_FOR_TYPE")
    st = path.stat()
    key_prefix = hashlib.sha1(f"{bucket}:{filename}".encode("utf-8")).hexdigest()[:16]
    thumb_path = _thumbs_dir() / f"{key_prefix}_{int(st.st_mtime_ns)}_{int(st.st_size)}.jpg"
    if not thumb_path.is_file():
        if not _tool_ok(settings.ffmpeg_bin):
            raise HTTPException(status_code=404, detail="FFMPEG_MISSING")
        tmp_thumb = thumb_path.with_name(f".tmp_{uuid.uuid4().hex[:8]}.jpg")
        cmd = [settings.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
        if path.suffix.lower() == ".mp4":
            cmd += ["-ss", "0.5"]
        cmd += [
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            "scale=320:-2",
            "-q:v",
            "5",
            str(tmp_thumb),
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=20, **subprocess_kwargs()
            )
            if proc.returncode != 0 or not tmp_thumb.is_file() or tmp_thumb.stat().st_size == 0:
                tmp_thumb.unlink(missing_ok=True)
                raise HTTPException(status_code=404, detail="THUMB_RENDER_FAILED")
            shutil.move(str(tmp_thumb), str(thumb_path))
        except HTTPException:
            raise
        except Exception as exc:
            tmp_thumb.unlink(missing_ok=True)
            raise HTTPException(status_code=404, detail=f"THUMB_ERROR: {exc}") from exc
    return FileResponse(
        thumb_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/files/{bucket}/{filename}")
def serve_file(bucket: str, filename: str, request: Request):
    path = _resolve_bucket_file(bucket, filename, must_exist=True)

    size = path.stat().st_size
    media_type = _media_type(path)
    range_header = request.headers.get("range")
    if not range_header or not range_header.startswith("bytes="):
        return FileResponse(path, media_type=media_type)

    spec = range_header.split("=", 1)[1].split(",")[0].strip()
    start_text, _, end_text = spec.partition("-")
    try:
        start = int(start_text) if start_text else 0
    except ValueError as exc:
        raise HTTPException(status_code=416, detail="BAD_RANGE") from exc
    if end_text:
        try:
            end = int(end_text)
        except ValueError as exc:
            raise HTTPException(status_code=416, detail="BAD_RANGE") from exc
    else:
        end = size - 1
    end = min(end, size - 1)
    if start > end or start >= size:
        raise HTTPException(status_code=416, detail="RANGE_NOT_SATISFIABLE")

    with path.open("rb") as handle:
        handle.seek(start)
        chunk = handle.read(end - start + 1)
    return Response(
        content=chunk,
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": "bytes %d-%d/%d" % (start, end, size),
            "Accept-Ranges": "bytes",
            "Content-Length": str(len(chunk)),
        },
    )


if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
