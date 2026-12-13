"""Hardware encoder discovery with a real one-frame encode probe.

Nothing here trusts the encoder list advertised by FFmpeg: every candidate is
verified by actually encoding a synthetic frame. A codec that is listed but
cannot run (for example an NVENC build requiring a newer driver) is rejected.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from ..paths import subprocess_kwargs


@dataclass(frozen=True)
class EncoderProfile:
    codec: str
    pix_fmt: str
    backend: str
    is_hardware: bool
    uses_nvidia_vram: bool
    extra_args: tuple = ()

    def to_dict(self):
        return {
            "codec": self.codec,
            "pix_fmt": self.pix_fmt,
            "backend": self.backend,
            "is_hardware": self.is_hardware,
            "uses_nvidia_vram": self.uses_nvidia_vram,
            "extra_args": list(self.extra_args),
        }


H264_CANDIDATES = (
    EncoderProfile(
        "h264_nvenc",
        "yuv420p",
        "nvenc",
        True,
        True,
        ("-preset", "p5", "-rc", "vbr", "-cq", "18", "-b:v", "0"),
    ),
    EncoderProfile(
        "h264_qsv", "nv12", "qsv", True, False, ("-preset", "slow", "-global_quality", "18")
    ),
    EncoderProfile(
        "h264_amf",
        "nv12",
        "amf",
        True,
        False,
        ("-quality", "quality", "-rc", "cqp", "-qp_i", "18", "-qp_p", "18"),
    ),
    EncoderProfile("h264_videotoolbox", "yuv420p", "videotoolbox", True, False, ("-q:v", "72")),
    EncoderProfile("libx264", "yuv420p", "cpu", False, False, ("-preset", "medium", "-crf", "17")),
)

HEVC_CANDIDATES = (
    EncoderProfile(
        "hevc_nvenc",
        "yuv420p",
        "nvenc",
        True,
        True,
        ("-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "0"),
    ),
    EncoderProfile(
        "hevc_qsv", "nv12", "qsv", True, False, ("-preset", "slow", "-global_quality", "20")
    ),
    EncoderProfile(
        "hevc_amf",
        "nv12",
        "amf",
        True,
        False,
        ("-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20"),
    ),
    EncoderProfile("hevc_videotoolbox", "yuv420p", "videotoolbox", True, False, ("-q:v", "70")),
    EncoderProfile("libx265", "yuv420p", "cpu", False, False, ("-preset", "medium", "-crf", "19")),
)


def probe_encoder(ffmpeg_bin, profile):
    """Return True only when FFmpeg can really encode one frame with the profile."""
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=30",
        "-t",
        "0.2",
        "-pix_fmt",
        profile.pix_fmt,
        "-c:v",
        profile.codec,
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, **subprocess_kwargs())
        return res.returncode == 0
    except Exception:
        return False


def detect_best_encoder(ffmpeg_bin="ffmpeg", prefer_hevc=False, override=None):
    """Pick the first candidate that survives a real one-frame encode."""
    pool = HEVC_CANDIDATES if prefer_hevc else H264_CANDIDATES
    all_map = {p.codec: p for p in (*H264_CANDIDATES, *HEVC_CANDIDATES)}
    if override and str(override).strip():
        chosen = all_map.get(str(override).strip())
        if chosen and probe_encoder(ffmpeg_bin, chosen):
            return chosen
    for candidate in pool:
        if probe_encoder(ffmpeg_bin, candidate):
            return candidate
    return pool[-1]


def probe_all_encoders(ffmpeg_bin="ffmpeg", candidates=None):
    """Return the availability map for every candidate (used by doctor)."""
    pool = tuple(candidates) if candidates else (*H264_CANDIDATES, *HEVC_CANDIDATES)
    return {profile.codec: probe_encoder(ffmpeg_bin, profile) for profile in pool}
