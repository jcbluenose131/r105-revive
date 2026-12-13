'''Tests for the stitcher, the preview renderer and the reframer.'''

import json
import shutil
import subprocess

import pytest

from r105_revive.media.calibration import CalibrationProfile, CropRect
from r105_revive.media.encoder import H264_CANDIDATES
from r105_revive.media.reframe import (
    ASPECT_SIZES,
    Keyframe,
    _fov_pair,
    build_reframe_filter,
    ease_in_out,
    interpolate_angle,
    reframe_video,
    shortest_arc_delta,
)
from r105_revive.media.stitcher import (
    build_v360_filter,
    check_free_space,
    render_preview,
    stitch,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc


def _make_dual_fisheye(path, with_audio=False):
    cmd = [
        FFMPEG,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=768x768:rate=30",
        "-t",
        "3",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "3"]
    cmd += ["-filter_complex", "[0:v]split=2[l][r];[l][r]hstack=inputs=2"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd += [str(path)]
    _run(cmd)
    return path


def _probe(path):
    proc = _run(
        [FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]
    )
    return json.loads(proc.stdout)


def _profile():
    return CalibrationProfile(output_width=960, output_height=480, interp="cube")


def test_shortest_arc_picks_the_near_side():
    assert shortest_arc_delta(0, 90) == pytest.approx(90)
    assert shortest_arc_delta(0, 270) == pytest.approx(-90)
    assert shortest_arc_delta(350, 10) == pytest.approx(20)


def test_ease_in_out_is_smooth_and_bounded():
    assert ease_in_out(0.0) == pytest.approx(0.0)
    assert ease_in_out(0.5) == pytest.approx(0.5)
    assert ease_in_out(1.0) == pytest.approx(1.0)
    assert ease_in_out(-1.0) == pytest.approx(0.0)


def test_interpolate_angle_follows_the_shortest_arc():
    assert interpolate_angle(350, 10, 0.5) % 360.0 == pytest.approx(0.0, abs=1e-6)
    assert interpolate_angle(0, 90, 1.0) == pytest.approx(90)


def test_filter_string_covers_every_layout():
    plain = CalibrationProfile(output_width=960, output_height=480)
    assert build_v360_filter(plain).startswith("v360=input=dfisheye:output=equirect")

    equi = CalibrationProfile(layout="equirectangular", output_width=960, output_height=480)
    assert build_v360_filter(equi).startswith("v360=input=equirect:output=equirect")

    cropped = CalibrationProfile(
        output_width=960,
        output_height=480,
        left_crop=CropRect(w=700, h=700, x=0, y=0),
        right_crop=CropRect(w=700, h=700, x=10, y=0),
    )
    chain = build_v360_filter(cropped)
    assert "hstack" in chain
    assert "crop=700:700" in chain

    exposed = CalibrationProfile(output_width=960, output_height=480, exposure_balance=0.05)
    assert "eq=brightness=0.05" in build_v360_filter(exposed)


def test_reframe_filter_switches_to_sendcmd_for_keyframe_paths():
    single = build_reframe_filter([Keyframe(yaw=10)], aspect="9:16")
    assert single.startswith("v360=input=equirect:output=flat")
    assert "sendcmd" not in single

    animated = build_reframe_filter(
        [Keyframe(t=0, yaw=0), Keyframe(t=2, yaw=90)], aspect="16:9"
    )
    assert animated.startswith("sendcmd=c=")
    assert "TI" in animated
    assert "w=1920:h=1080" in animated


def test_aspect_sizes_follow_the_social_spec():
    assert ASPECT_SIZES["16:9"] == (1920, 1080)
    assert ASPECT_SIZES["9:16"] == (1080, 1920)
    assert ASPECT_SIZES["1:1"] == (1080, 1080)


def test_free_space_guard(tmp_path):
    source = tmp_path / "a.bin"
    source.write_bytes(b"0" * 1024)
    ok, message = check_free_space(source, tmp_path)
    assert ok is True
    assert "OK" in message


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_stitch_creates_a_playable_equirectangular_video(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual.mp4")
    target = tmp_path / "stitched.mp4"
    result = stitch(source, target, _profile(), FFMPEG)
    assert result["ok"] is True, result["error"]
    assert target.exists()
    info = _probe(target)
    video = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert video["width"] == 960
    assert video["height"] == 480


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_stitch_keeps_the_camera_audio_track(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual_av.mp4", with_audio=True)
    target = tmp_path / "stitched_av.mp4"
    result = stitch(source, target, _profile(), FFMPEG)
    assert result["ok"] is True, result["error"]
    info = _probe(target)
    assert [s for s in info["streams"] if s["codec_type"] == "audio"]


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_preview_and_seam_zoom_are_rendered(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual.mp4")
    preview = tmp_path / "preview.jpg"
    zoom = tmp_path / "seam_zoom.jpg"
    result = render_preview(source, _profile(), preview, zoom, timestamp_sec=1.0, ffmpeg_bin=FFMPEG)
    assert result["ok"] is True, result["error"]
    assert preview.exists() and preview.stat().st_size > 0
    assert zoom.exists() and zoom.stat().st_size > 0
    assert zoom.stat().st_size != preview.stat().st_size


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_reframe_exports_vertical_stereo_audio(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual.mp4")
    stitched = tmp_path / "stitched.mp4"
    assert stitch(source, stitched, _profile(), FFMPEG)["ok"] is True

    target = tmp_path / "vertical.mp4"
    result = reframe_video(
        stitched,
        target,
        [Keyframe(t=0, yaw=0), Keyframe(t=2, yaw=60)],
        aspect="9:16",
        ffmpeg_bin=FFMPEG,
    )
    assert result["ok"] is True, result["error"]
    info = _probe(target)
    video = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (video["width"], video["height"]) == (1080, 1920)

    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert audio, "a social export must always carry an audio track"
    assert audio[0]["codec_name"] == "aac"
    assert int(audio[0]["channels"]) == 2
    assert int(audio[0]["sample_rate"]) == 48000


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_keyframe_path_actually_moves_the_camera(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual.mp4")
    stitched = tmp_path / "stitched.mp4"
    assert stitch(source, stitched, _profile(), FFMPEG)["ok"] is True

    target = tmp_path / "moving.mp4"
    result = reframe_video(
        stitched,
        target,
        [Keyframe(t=0, yaw=0), Keyframe(t=2, yaw=120)],
        aspect="16:9",
        ffmpeg_bin=FFMPEG,
    )
    assert result["ok"] is True, result["error"]

    first = tmp_path / "first.png"
    last = tmp_path / "last.png"
    _run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", "0.2", "-i", str(target),
          "-frames:v", "1", str(first)])
    _run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", "1.8", "-i", str(target),
          "-frames:v", "1", str(last)])
    assert first.read_bytes() != last.read_bytes()


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_stitch_and_preview_with_exposure_and_crop_executes_ffmpeg(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual_complex.mp4")
    complex_profile = CalibrationProfile(
        output_width=960,
        output_height=480,
        left_crop=CropRect(w=700, h=700, x=0, y=0),
        right_crop=CropRect(w=700, h=700, x=768, y=0),
        exposure_balance=0.08,
    )
    preview = tmp_path / "preview_complex.jpg"
    zoom = tmp_path / "zoom_complex.jpg"
    prev_res = render_preview(
        source, complex_profile, preview, zoom, timestamp_sec=0.5, ffmpeg_bin=FFMPEG
    )
    assert prev_res["ok"] is True, prev_res["error"]
    assert preview.exists() and preview.stat().st_size > 0

    stitched = tmp_path / "stitched_complex.mp4"
    st_res = stitch(source, stitched, complex_profile, FFMPEG)
    assert st_res["ok"] is True, st_res["error"]
    assert stitched.exists() and stitched.stat().st_size > 0


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_feathered_stitch_renders_cleanly_and_caches_luts(tmp_path):
    source = _make_dual_fisheye(tmp_path / "dual_feathered.mp4", with_audio=True)
    feathered_profile = CalibrationProfile(
        output_width=640, output_height=320, blend_deg=14.0, stitch_mode="feathered"
    )
    out = tmp_path / "stitched_feathered.mp4"
    res = stitch(source, out, feathered_profile, FFMPEG)
    assert res["ok"] is True, res["error"]
    assert "maskedmerge" in res["filter"]
    lut_dirs = list((tmp_path / ".luts").iterdir())
    assert len(lut_dirs) == 1
    assert len(list(lut_dirs[0].glob("*.pgm"))) == 5
    info = _probe(out)
    video = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (video["width"], video["height"]) == (640, 320)


def test_reframe_9x16_outputs_both_hfov_and_vfov_without_stretch():
    filt = build_reframe_filter([Keyframe(fov=90)], aspect="9:16")
    assert "h_fov=" in filt
    assert "v_fov=" in filt
    hfov, vfov = _fov_pair(90, 1080, 1920)
    assert vfov > hfov
    assert hfov == pytest.approx(62.6, abs=0.5)


def test_h264_candidates_include_quality_flags():
    by_codec = {p.codec: p for p in H264_CANDIDATES}
    assert "-global_quality" in by_codec["h264_qsv"].extra_args
    assert "-cq" in by_codec["h264_nvenc"].extra_args
    assert "-crf" in by_codec["libx264"].extra_args
