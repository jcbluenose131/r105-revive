'''Dual fisheye to equirectangular stitching with FFmpeg v360.

The filter graph follows the fixed recipe from the engineering spec:

* plain dual fisheye -> a single v360 filter;
* per-eye crop or exposure balance -> crop both eyes, hstack them back, then v360;
* already equirectangular source -> v360 with input=equirect.

Long recordings keep their original timestamps (-fps_mode passthrough) so the
5.1 audio of the camera never drifts away from the picture.
'''

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ..hooks.vram_lock import OptionalVramLock
from ..paths import subprocess_kwargs

FREE_SPACE_FACTOR = 2.5
SEAM_CROP = "crop=iw/4:ih/2:iw*3/8:ih/4,scale=iw*2:ih*2"


def _fmt(value):
    """Trim trailing zeros so the filter string stays readable."""
    text = ("%f" % float(value)).rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def build_v360_filter(profile):
    """Return the FFmpeg filter chain that turns the source into equirectangular."""
    geometry = (
        "yaw=%s:pitch=%s:roll=%s:interp=%s:w=%d:h=%d"
        % (
            _fmt(profile.yaw),
            _fmt(profile.pitch),
            _fmt(profile.roll),
            profile.interp,
            profile.output_width,
            profile.output_height,
        )
    )

    if profile.layout == "equirectangular":
        return "v360=input=equirect:output=equirect:" + geometry

    if not profile.has_crop() and not profile.needs_exposure():
        return (
            "v360=input=dfisheye:output=equirect:ih_fov=%s:iv_fov=%s:%s"
            % (_fmt(profile.ih_fov), _fmt(profile.iv_fov), geometry)
        )

    left = profile.left_crop
    right = profile.right_crop

    if left is None and right is None:
        # No explicit crop: split the dual fisheye source in the middle so the
        # exposure balance can still be applied to the right eye alone.
        left_expr = "crop=iw/2:ih:0:0"
        right_expr = "crop=iw/2:ih:iw/2:0"
    else:
        if left is None:
            left = right
        if right is None:
            right = left
        left_expr = "crop=%d:%d:%d:%d" % (left.w, left.h, left.x, left.y)
        right_expr = "crop=%d:%d:%d:%d" % (right.w, right.h, right.x, right.y)

    if profile.needs_exposure():
        right_expr += ",eq=brightness=%s" % _fmt(profile.exposure_balance)

    return (
        "[0:v]%s[left];[0:v]%s[right];[left][right]hstack,"
        "v360=input=dfisheye:output=equirect:ih_fov=%s:iv_fov=%s:%s"
        % (left_expr, right_expr, _fmt(profile.ih_fov), _fmt(profile.iv_fov), geometry)
    )


def run_ffmpeg(cmd, timeout=3600):
    """Run an FFmpeg command and return (ok, combined output)."""
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, **subprocess_kwargs()
        )
    except subprocess.TimeoutExpired:
        return False, "FFMPEG_TIMEOUT after %ss" % timeout
    except Exception as exc:  # pragma: no cover - environment dependent
        return False, "FFMPEG_FAILED: %s" % exc
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode == 0, output


def check_free_space(input_mp4, output_mp4):
    """Return (ok, message) for the 2.5x free space requirement."""
    input_size = Path(input_mp4).stat().st_size
    needed = int(input_size * FREE_SPACE_FACTOR)
    free = shutil.disk_usage(Path(output_mp4).parent).free
    if free < needed:
        return False, "INSUFFICIENT_SPACE: need %d bytes, have %d" % (needed, free)
    return True, "OK: %d bytes free" % free


def audio_args(profile):
    if profile.audio_mode == "stereo":
        return ["-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "192k"]
    return ["-c:a", "copy"]


def _is_complex_filtergraph(filter_text):
    return "[0:v]" in filter_text or ";" in filter_text


def _video_filter_args(vf, include_audio=False):
    if _is_complex_filtergraph(vf):
        args = ["-filter_complex", vf + "[vout]", "-map", "[vout]"]
        if include_audio:
            args += ["-map", "0:a?"]
        return args
    args = ["-map", "0:v:0"] if include_audio else []
    if include_audio:
        args += ["-map", "0:a?"]
    args += ["-vf", vf]
    return args


def stitch(
    input_mp4,
    output_mp4,
    profile,
    ffmpeg_bin="ffmpeg",
    encoder=None,
    prefer_hevc=False,
    timeout=7200,
    vram_lock_addr=None,
    gpu_device="gpu0",
):
    """Stitch a dual fisheye recording into an equirectangular 360 video."""
    input_mp4 = Path(input_mp4)
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    space_ok, space_msg = check_free_space(input_mp4, output_mp4)
    if not space_ok:
        return {"ok": False, "output": str(output_mp4), "error": space_msg}

    vf = build_v360_filter(profile)
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_mp4),
    ]
    cmd += _video_filter_args(vf, include_audio=True)
    if encoder is not None:
        cmd += ["-c:v", encoder.codec, "-pix_fmt", encoder.pix_fmt]
        cmd += list(encoder.extra_args)
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium"]
    cmd += audio_args(profile)
    cmd += ["-fps_mode", "passthrough", "-movflags", "+faststart", str(output_mp4)]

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


def render_preview(
    input_mp4,
    profile,
    preview_path,
    seam_zoom_path=None,
    timestamp_sec=None,
    ffmpeg_bin="ffmpeg",
    timeout=600,
):
    """Render one stitched frame plus a 200% zoom of the centre seam."""
    input_mp4 = Path(input_mp4)
    preview_path = Path(preview_path)
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    ts = profile.preview_timestamp_sec if timestamp_sec is None else timestamp_sec

    vf = build_v360_filter(profile)
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        "%f" % float(ts),
        "-i",
        str(input_mp4),
        "-frames:v",
        "1",
    ]
    cmd += _video_filter_args(vf, include_audio=False)
    cmd += [
        "-q:v",
        "2",
        str(preview_path),
    ]
    ok, output = run_ffmpeg(cmd, timeout=timeout)
    if not ok:
        return {"ok": False, "preview": str(preview_path), "error": output[-2000:]}

    result = {
        "ok": True,
        "preview": str(preview_path),
        "seam_zoom": "",
        "error": "",
    }

    if seam_zoom_path is not None:
        seam_zoom_path = Path(seam_zoom_path)
        zoom_cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(preview_path),
            "-vf",
            SEAM_CROP,
            "-q:v",
            "2",
            str(seam_zoom_path),
        ]
        zoom_ok, zoom_output = run_ffmpeg(zoom_cmd, timeout=timeout)
        if zoom_ok:
            result["seam_zoom"] = str(seam_zoom_path)
        else:
            result["ok"] = False
            result["error"] = zoom_output[-2000:]
    return result
