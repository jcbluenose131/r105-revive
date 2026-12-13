'''Dual fisheye to equirectangular stitching with FFmpeg v360.

The filter graph follows the fixed recipe from the engineering spec:

* plain dual fisheye -> a single v360 filter;
* per-eye crop or exposure balance -> crop both eyes, hstack them back, then v360;
* already equirectangular source -> v360 with input=equirect.

Long recordings keep their original timestamps (-fps_mode passthrough) so the
5.1 audio of the camera never drifts away from the picture.
'''

from __future__ import annotations

import hashlib
import json
import math
import shutil
import struct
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


def _probe_video_dims(input_path: Path, ffmpeg_bin: str = "ffmpeg") -> tuple[int, int]:
    """Read (width, height) of the first video stream, defaulting to 2560x1280."""
    ffprobe_bin = str(ffmpeg_bin).replace("ffmpeg", "ffprobe")
    if not Path(ffprobe_bin).is_file() and not shutil.which(ffprobe_bin):
        ffprobe_bin = shutil.which("ffprobe") or "ffprobe"
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "json",
                str(input_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            **subprocess_kwargs(),
        )
        if proc.returncode == 0:
            streams = json.loads(proc.stdout or "{}").get("streams") or []
            if streams:
                w = int(streams[0].get("width") or 0)
                h = int(streams[0].get("height") or 0)
                if w > 0 and h > 0:
                    return w, h
    except Exception:
        pass
    return 2560, 1280


def ensure_feather_luts(cache_root: Path, src_w: int, src_h: int, profile) -> dict[str, Path]:
    """Generate and cache 16-bit remap PGM LUTs + 8-bit cosine feather mask."""
    out_w = int(profile.output_width)
    out_h = int(profile.output_height)
    fov_deg = max(170.0, min(220.0, float(getattr(profile, "ih_fov", 194.0))))
    blend_deg = max(2.0, min(36.0, float(getattr(profile, "blend_deg", 14.0))))
    yaw = float(getattr(profile, "yaw", 0.0))
    pitch = float(getattr(profile, "pitch", 0.0))
    roll = float(getattr(profile, "roll", 0.0))

    sig_text = (
        f"v1|{src_w}x{src_h}->{out_w}x{out_h}|fov={fov_deg:.2f}|blend={blend_deg:.2f}"
        f"|y={yaw:.2f}|p={pitch:.2f}|r={roll:.2f}"
    )
    key = hashlib.sha1(sig_text.encode("utf-8")).hexdigest()[:16]
    lut_dir = Path(cache_root) / ".luts" / key
    names = ("lx.pgm", "ly.pgm", "rx.pgm", "ry.pgm", "mask.pgm")
    paths = {n.split(".")[0]: lut_dir / n for n in names}
    if all(p.is_file() and p.stat().st_size > 16 for p in paths.values()):
        return paths

    lut_dir.mkdir(parents=True, exist_ok=True)
    half_fov = math.radians(fov_deg * 0.5)
    half_blend = math.radians(blend_deg * 0.5)
    rad = (src_h * 0.5) * 0.985
    cx_l, cy_l = src_w * 0.25, src_h * 0.5
    cx_r, cy_r = src_w * 0.75, src_h * 0.5
    max_lx = int(src_w * 0.5) - 1
    min_rx = int(src_w * 0.5)
    max_x = src_w - 1
    max_y = src_h - 1

    cy_a, sy_a = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp_a, sp_a = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    cr_a, sr_a = math.cos(math.radians(roll)), math.sin(math.radians(roll))
    has_rot = abs(yaw) > 1e-4 or abs(pitch) > 1e-4 or abs(roll) > 1e-4

    lx_buf = bytearray(out_w * out_h * 2)
    ly_buf = bytearray(out_w * out_h * 2)
    rx_buf = bytearray(out_w * out_h * 2)
    ry_buf = bytearray(out_w * out_h * 2)
    m_buf = bytearray(out_w * out_h)

    pi = math.pi
    half_pi = pi * 0.5
    denom_blend = 2.0 * half_blend
    cos = math.cos
    sin = math.sin
    acos = math.acos
    hypot = math.hypot
    pack_into = struct.pack_into
    two_pi_inv = 2.0 * pi

    lon_cos = [cos(((i + 0.5) / out_w - 0.5) * two_pi_inv) for i in range(out_w)]
    lon_sin = [sin(((i + 0.5) / out_w - 0.5) * two_pi_inv) for i in range(out_w)]

    idx = 0
    for j in range(out_h):
        lat = (0.5 - (j + 0.5) / out_h) * pi
        clat = cos(lat)
        slat = sin(lat)
        for i in range(out_w):
            vx = clat * lon_sin[i]
            vy = slat
            vz = clat * lon_cos[i]
            if has_rot:
                rx1 = vx * cr_a - vy * sr_a
                ry1 = vx * sr_a + vy * cr_a
                vx, vy = rx1, ry1
                py1 = vy * cp_a - vz * sp_a
                pz1 = vy * sp_a + vz * cp_a
                vy, vz = py1, pz1
                yx1 = vx * cy_a + vz * sy_a
                yz1 = -vx * sy_a + vz * cy_a
                vx, vz = yx1, yz1

            plen = hypot(vx, vy)
            if vz >= 1.0:
                tf = 0.0
            elif vz <= -1.0:
                tf = pi
            else:
                tf = acos(vz)
            tb = pi - tf

            rf = (tf / half_fov) * rad
            rb = (tb / half_fov) * rad
            if plen > 1e-8:
                ux = vx / plen
                uy = -vy / plen
                dx_f = ux * rf
                dy_f = uy * rf
                dx_b = -ux * rb
                dy_b = uy * rb
            else:
                dx_f = dy_f = dx_b = dy_b = 0.0

            px_r = int(round(cx_r + dx_f))
            if px_r < min_rx:
                px_r = min_rx
            elif px_r > max_x:
                px_r = max_x
            py_r = int(round(cy_r + dy_f))
            if py_r < 0:
                py_r = 0
            elif py_r > max_y:
                py_r = max_y

            px_l = int(round(cx_l + dx_b))
            if px_l < 0:
                px_l = 0
            elif px_l > max_lx:
                px_l = max_lx
            py_l = int(round(cy_l + dy_b))
            if py_l < 0:
                py_l = 0
            elif py_l > max_y:
                py_l = max_y

            off = idx * 2
            pack_into(">H", lx_buf, off, px_l)
            pack_into(">H", ly_buf, off, py_l)
            pack_into(">H", rx_buf, off, px_r)
            pack_into(">H", ry_buf, off, py_r)

            t = (half_pi + half_blend - tf) / denom_blend
            if t <= 0.0:
                m_buf[idx] = 0
            elif t >= 1.0:
                m_buf[idx] = 255
            else:
                m_buf[idx] = int(round((0.5 - 0.5 * cos(pi * t)) * 255.0))
            idx += 1

    hdr16 = f"P5\n{out_w} {out_h}\n65535\n".encode("ascii")
    hdr8 = f"P5\n{out_w} {out_h}\n255\n".encode("ascii")
    paths["lx"].write_bytes(hdr16 + lx_buf)
    paths["ly"].write_bytes(hdr16 + ly_buf)
    paths["rx"].write_bytes(hdr16 + rx_buf)
    paths["ry"].write_bytes(hdr16 + ry_buf)
    paths["mask"].write_bytes(hdr8 + m_buf)
    return paths


def _should_use_feathered(profile) -> bool:
    return (
        getattr(profile, "layout", "dual_fisheye") == "dual_fisheye"
        and getattr(profile, "stitch_mode", "feathered") != "v360"
        and float(getattr(profile, "blend_deg", 0.0)) > 0.0
        and not profile.has_crop()
    )


def _feathered_filter_complex(profile, out_pix_fmt: str) -> str:
    front_node = "[front]"
    front_eq = ""
    if profile.needs_exposure():
        front_node = "[front0]"
        front_eq = (
            f"[front0]format=yuv420p,eq=brightness={_fmt(profile.exposure_balance)},"
            f"format=gbrp[front];"
        )
    return (
        "[0:v]format=gbrp[src];"
        "[5:v]format=gbrp[m];"
        "[src][1:v][2:v]remap=fill=black[rear];"
        f"[src][3:v][4:v]remap=fill=black{front_node};"
        f"{front_eq}"
        f"[rear][front][m]maskedmerge,format={out_pix_fmt}[vout]"
    )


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

    use_feather = _should_use_feathered(profile)
    out_pix_fmt = getattr(encoder, "pix_fmt", "yuv420p") if encoder is not None else "yuv420p"

    if use_feather:
        src_w, src_h = _probe_video_dims(input_mp4, ffmpeg_bin=ffmpeg_bin)
        luts = ensure_feather_luts(output_mp4.parent, src_w, src_h, profile)
        vf = _feathered_filter_complex(profile, out_pix_fmt)
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(input_mp4),
            "-i",
            str(luts["lx"]),
            "-i",
            str(luts["ly"]),
            "-i",
            str(luts["rx"]),
            "-i",
            str(luts["ry"]),
            "-i",
            str(luts["mask"]),
            "-filter_complex",
            vf,
            "-map",
            "[vout]",
            "-map",
            "0:a?",
        ]
    else:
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
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "17"]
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

    if _should_use_feathered(profile):
        src_w, src_h = _probe_video_dims(input_mp4, ffmpeg_bin=ffmpeg_bin)
        luts = ensure_feather_luts(preview_path.parent, src_w, src_h, profile)
        vf = _feathered_filter_complex(profile, "yuvj420p")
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
            "-i",
            str(luts["lx"]),
            "-i",
            str(luts["ly"]),
            "-i",
            str(luts["rx"]),
            "-i",
            str(luts["ry"]),
            "-i",
            str(luts["mask"]),
            "-filter_complex",
            vf,
            "-map",
            "[vout]",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(preview_path),
        ]
    else:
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
