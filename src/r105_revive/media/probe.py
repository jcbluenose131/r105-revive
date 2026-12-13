"""ffprobe based structure report for ingested media."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..paths import subprocess_kwargs
from .metadata import jpeg_has_gpano

MEDIA_SUFFIXES = {".mp4", ".jpg", ".jpeg"}


@dataclass
class StreamSummary:
    index: int
    codec_type: str
    codec_name: str = ""
    width: int = 0
    height: int = 0
    duration_sec: float = 0.0
    channels: int = 0
    sample_rate: int = 0
    spherical: bool = False


@dataclass
class ProbeReport:
    path: str
    size_bytes: int
    duration_sec: float = 0.0
    format_name: str = ""
    streams: list = field(default_factory=list)
    detected_layout: str = "unknown"
    has_gpano: bool = False
    fps: float = 0.0
    is_vfr: bool = False
    extra_data_streams: int = 0
    error: str = ""

    def to_dict(self):
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "duration_sec": round(self.duration_sec, 3),
            "format_name": self.format_name,
            "detected_layout": self.detected_layout,
            "has_gpano": self.has_gpano,
            "fps": round(self.fps, 3),
            "is_vfr": self.is_vfr,
            "extra_data_streams": self.extra_data_streams,
            "error": self.error,
            "streams": [
                {
                    "index": s.index,
                    "codec_type": s.codec_type,
                    "codec_name": s.codec_name,
                    "width": s.width,
                    "height": s.height,
                    "duration_sec": round(s.duration_sec, 3),
                    "channels": s.channels,
                    "sample_rate": s.sample_rate,
                    "spherical": s.spherical,
                }
                for s in self.streams
            ],
        }


def probe_file(path, ffprobe_bin="ffprobe"):
    """Return a structural summary of a single media file."""
    path = Path(path)
    report = ProbeReport(path=str(path), size_bytes=0)
    if not path.exists():
        report.error = "FILE_NOT_FOUND"
        return report
    report.size_bytes = path.stat().st_size
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(path),
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=60, **subprocess_kwargs()
        )
    except Exception as exc:  # pragma: no cover - environment dependent
        report.error = "FFPROBE_FAILED: %s" % exc
        return report
    if proc.returncode != 0:
        report.error = (proc.stderr or "FFPROBE_FAILED").strip()[:400]
        return report
    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        report.error = "BAD_JSON: %s" % exc
        return report

    fmt = info.get("format", {})
    report.format_name = str(fmt.get("format_name", ""))
    try:
        report.duration_sec = float(fmt.get("duration", 0.0) or 0.0)
    except (TypeError, ValueError):
        report.duration_sec = 0.0

    for raw in info.get("streams", []):
        summary = StreamSummary(
            index=int(raw.get("index", 0)),
            codec_type=str(raw.get("codec_type", "")),
            codec_name=str(raw.get("codec_name", "")),
            width=int(raw.get("width", 0) or 0),
            height=int(raw.get("height", 0) or 0),
            channels=int(raw.get("channels", 0) or 0),
            sample_rate=int(raw.get("sample_rate", 0) or 0),
        )
        try:
            summary.duration_sec = float(raw.get("duration", 0.0) or 0.0)
        except (TypeError, ValueError):
            summary.duration_sec = 0.0
        for sd in raw.get("side_data_list", []) or []:
            if sd.get("side_data_type") == "Spherical Mapping":
                summary.spherical = True
        if summary.codec_type == "video" and report.fps == 0.0:
            avg_fps = _parse_rate(raw.get("avg_frame_rate"))
            raw_fps = _parse_rate(raw.get("r_frame_rate"))
            report.fps = avg_fps or raw_fps
            if avg_fps > 0 and raw_fps > 0 and abs(avg_fps - raw_fps) > 0.5:
                report.is_vfr = True
        elif summary.codec_type not in ("video", "audio"):
            report.extra_data_streams += 1
        report.streams.append(summary)

    if path.suffix.lower() in {".jpg", ".jpeg"}:
        report.has_gpano = jpeg_has_gpano(path)
    report.detected_layout = _detect_layout(path, report.streams, report.has_gpano, ffprobe_bin)
    return report


def _parse_rate(rate_text):
    if not rate_text or "/" not in str(rate_text):
        return 0.0
    num, _, den = str(rate_text).partition("/")
    try:
        n, d = float(num), float(den)
        return n / d if d > 0 else 0.0
    except ValueError:
        return 0.0


def _detect_layout(path, streams, has_gpano, ffprobe_bin="ffprobe"):
    video_streams = [s for s in streams if s.codec_type == "video"]
    if not video_streams:
        return "unknown"
    v = video_streams[0]
    if v.spherical or has_gpano:
        return "equirectangular"
    if path.suffix.lower() in {".jpg", ".jpeg"}:
        if v.width > 0 and v.width == 2 * v.height:
            return "equirectangular" if v.width >= 4000 else "dual_fisheye"
        return "single_180" if abs(v.width - v.height) <= 16 else "unknown"
    if v.width > 0 and v.width == 2 * v.height:
        ffmpeg_bin = ffprobe_bin.replace("ffprobe", "ffmpeg")
        if shutil.which(ffmpeg_bin) or Path(ffmpeg_bin).exists():
            try:
                proc = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-v",
                        "error",
                        "-i",
                        str(path),
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=64:32,format=gray",
                        "-f",
                        "rawvideo",
                        "pipe:1",
                    ],
                    capture_output=True,
                    timeout=15,
                    **subprocess_kwargs(),
                )
                buf = proc.stdout
                if proc.returncode == 0 and len(buf) >= 64 * 32:
                    corners = [
                        buf[0],
                        buf[31],
                        buf[63],
                        buf[31 * 64],
                        buf[31 * 64 + 31],
                        buf[31 * 64 + 63],
                    ]
                    centers = [buf[16 * 64 + 16], buf[16 * 64 + 48]]
                    avg_corner = sum(corners) / len(corners)
                    avg_center = sum(centers) / len(centers)
                    if avg_corner < 35 and avg_center > avg_corner + 15:
                        return "dual_fisheye"
            except Exception:
                pass
        return "dual_fisheye"
    if v.width > 0 and abs(v.width - v.height) <= 16:
        return "single_180"
    return "unknown"


def probe_directory(directory, ffprobe_bin="ffprobe"):
    """Probe every media file below directory and return a JSON-ready report."""
    directory = Path(directory)
    if directory.is_file():
        candidates = [directory]
    elif directory.is_dir():
        candidates = sorted(
            p
            for p in directory.rglob("*")
            if p.is_file() and p.suffix.lower() in MEDIA_SUFFIXES
        )
    else:
        return {
            "root": str(directory),
            "error": "DIRECTORY_NOT_FOUND",
            "file_count": 0,
            "total_size_bytes": 0,
            "total_duration_sec": 0.0,
            "files": [],
        }

    files = []
    for candidate in candidates:
        files.append(probe_file(candidate, ffprobe_bin=ffprobe_bin).to_dict())

    return {
        "root": str(directory),
        "error": "",
        "file_count": len(files),
        "total_size_bytes": sum(f["size_bytes"] for f in files),
        "total_duration_sec": round(sum(f["duration_sec"] for f in files), 3),
        "files": files,
    }
