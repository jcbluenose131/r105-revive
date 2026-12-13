"""ffprobe based structure report for ingested media."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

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
    error: str = ""

    def to_dict(self):
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "duration_sec": round(self.duration_sec, 3),
            "format_name": self.format_name,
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
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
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
        report.streams.append(summary)
    return report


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
