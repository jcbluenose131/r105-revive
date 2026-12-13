'''Reframe a 360 video into flat, social ready clips.

The camera operator describes the wanted camera path with a handful of
keyframes (time, yaw, pitch, roll, field of view). Angles always travel along
the shortest arc and the motion is eased with a smoothstep curve, so the
result never shows the jitter of a hand operated gimbal.

The interpolation is executed inside FFmpeg: the v360 filter exposes yaw,
pitch, roll and h_fov as runtime parameters and the sendcmd filter drives them
with a per frame expression. That keeps the whole move in a single pass, with
no segment splitting and no concat, while still matching the interpolation
mathematics defined by the engineering spec.
'''

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from ..hooks.vram_lock import OptionalVramLock
from ..paths import subprocess_kwargs
from .stitcher import check_free_space, run_ffmpeg

ASPECT_SIZES = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}

DEFAULT_FOV = 90.0
SOCIAL_AUDIO_ARGS = ["-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "192k"]


class Keyframe(BaseModel):
    """One point of the wanted camera path."""

    t: float = Field(default=0.0, ge=0.0)
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    fov: float = DEFAULT_FOV


def shortest_arc_delta(a, b):
    """Signed shortest distance from angle a to angle b, in (-180, 180]."""
    return ((b - a + 180.0) % 360.0) - 180.0


def ease_in_out(t):
    """Smoothstep easing: 3t^2 - 2t^3."""
    t = max(0.0, min(1.0, float(t)))
    return 3.0 * t * t - 2.0 * t * t * t


def interpolate_angle(a, b, t):
    """Interpolate between two angles along the shortest arc with easing."""
    delta = shortest_arc_delta(a, b)
    return a + delta * ease_in_out(t)


def _num(value):
    text = ("%.6f" % float(value)).rstrip("0").rstrip(".")
    return text if text not in ("", "-0", "-") else "0"


def _expr(a, b):
    """Build a sendcmd expression that eases from a to b over the interval."""
    delta = shortest_arc_delta(a, b)
    if abs(delta) < 1e-9:
        return "%s" % _num(a)
    return "%s+(%s)*(3*TI*TI-2*TI*TI*TI)" % (_num(a), _num(delta))


def _interval_string(start, end):
    if end is None or end <= start:
        return "%s" % _num(start)
    return "%s-%s" % (_num(start), _num(end))


def _fov_pair(fov_deg, width, height):
    """Compute square-pixel (h_fov, v_fov) matching the target frame aspect ratio."""
    fov = float(fov_deg)
    if height > width:
        v_fov = max(35.0, min(125.0, fov * 1.05))
        h_rad = 2.0 * math.atan(math.tan(math.radians(v_fov) * 0.5) * (width / float(height)))
        h_fov = max(20.0, min(120.0, math.degrees(h_rad)))
        return h_fov, v_fov
    h_fov = max(25.0, min(130.0, fov))
    v_rad = 2.0 * math.atan(math.tan(math.radians(h_fov) * 0.5) * (height / float(width)))
    v_fov = max(20.0, min(125.0, math.degrees(v_rad)))
    return h_fov, v_fov


def build_reframe_filter(keyframes, aspect="16:9", interp="lanczos"):
    """Return the FFmpeg filter chain that reframes an equirectangular source."""
    width, height = ASPECT_SIZES.get(aspect, ASPECT_SIZES["16:9"])
    frames = list(keyframes or [])
    if not frames:
        frames = [Keyframe()]

    frames.sort(key=lambda k: float(k.t))
    base = frames[0]
    base_hfov, base_vfov = _fov_pair(base.fov, width, height)
    geometry = "w=%d:h=%d:interp=%s" % (width, height, interp)

    if len(frames) == 1:
        return (
            "v360=input=equirect:output=flat:yaw=%s:pitch=%s:roll=%s:h_fov=%s:v_fov=%s:%s"
            % (
                _num(base.yaw),
                _num(base.pitch),
                _num(base.roll),
                _num(base_hfov),
                _num(base_vfov),
                geometry,
            )
        )

    intervals = []
    for index in range(len(frames) - 1):
        current = frames[index]
        following = frames[index + 1]
        cur_h, cur_v = _fov_pair(current.fov, width, height)
        next_h, next_v = _fov_pair(following.fov, width, height)
        span = _interval_string(current.t, following.t)
        commands = [
            "[expr] v360 yaw %s" % _expr(current.yaw, following.yaw),
            "[expr] v360 pitch %s" % _expr(current.pitch, following.pitch),
            "[expr] v360 roll %s" % _expr(current.roll, following.roll),
            "[expr] v360 h_fov %s" % _expr(cur_h, next_h),
            "[expr] v360 v_fov %s" % _expr(cur_v, next_v),
        ]
        intervals.append("%s %s" % (span, ",".join(commands)))

    tail = frames[-1]
    tail_h, tail_v = _fov_pair(tail.fov, width, height)
    intervals.append(
        "%s %s"
        % (
            _interval_string(tail.t, None),
            ",".join(
                [
                    "[expr] v360 yaw %s" % _num(tail.yaw),
                    "[expr] v360 pitch %s" % _num(tail.pitch),
                    "[expr] v360 roll %s" % _num(tail.roll),
                    "[expr] v360 h_fov %s" % _num(tail_h),
                    "[expr] v360 v_fov %s" % _num(tail_v),
                ]
            ),
        )
    )

    commands = ";".join(intervals)
    return (
        "sendcmd=c='%s',v360=input=equirect:output=flat:yaw=%s:pitch=%s:roll=%s:h_fov=%s:v_fov=%s:%s"
        % (
            commands,
            _num(base.yaw),
            _num(base.pitch),
            _num(base.roll),
            _num(base_hfov),
            _num(base_vfov),
            geometry,
        )
    )


def has_audio_stream(path, ffprobe_bin="ffprobe"):
    """Return True when the source carries at least one audio stream."""
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=index",
        "-of",
        "csv=p=0",
        str(path),
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=30, **subprocess_kwargs()
        )
    except Exception:
        return False
    return proc.returncode == 0 and bool((proc.stdout or "").strip())


def reframe_video(
    input_mp4,
    output_mp4,
    keyframes,
    aspect="16:9",
    ffmpeg_bin="ffmpeg",
    ffprobe_bin="ffprobe",
    encoder=None,
    pix_fmt="yuv420p",
    timeout=3600,
    vram_lock_addr=None,
    gpu_device="gpu0",
):
    """Render a reframed clip with guaranteed stereo AAC 48 kHz audio."""
    input_mp4 = Path(input_mp4)
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    space_ok, space_msg = check_free_space(input_mp4, output_mp4)
    if not space_ok:
        return {"ok": False, "output": str(output_mp4), "error": space_msg}

    vf = build_reframe_filter(keyframes, aspect=aspect)
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_mp4),
    ]
    silent_audio = not has_audio_stream(input_mp4, ffprobe_bin=ffprobe_bin)
    if silent_audio:
        # Social platforms reject a clip without a track, so a silent stereo
        # bed is generated when the source carries no audio at all.
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    cmd += [
        "-map",
        "0:v:0",
        "-map",
        "1:a:0" if silent_audio else "0:a?",
        "-vf",
        vf,
    ]
    if encoder is not None:
        cmd += ["-c:v", encoder.codec, "-pix_fmt", encoder.pix_fmt]
        cmd += list(encoder.extra_args)
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", pix_fmt]
    cmd += SOCIAL_AUDIO_ARGS
    if silent_audio:
        cmd += ["-shortest"]
    cmd += ["-movflags", "+faststart", str(output_mp4)]

    use_lock = bool(encoder and getattr(encoder, "uses_nvidia_vram", False))
    with OptionalVramLock(vram_lock_addr, device=gpu_device, enabled=use_lock):
        ok, output = run_ffmpeg(cmd, timeout=timeout)
    return {
        "ok": ok,
        "output": str(output_mp4),
        "filter": vf,
        "command": cmd,
        "error": "" if ok else output[-2000:],
    }
