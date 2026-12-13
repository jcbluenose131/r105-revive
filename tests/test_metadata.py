'''Tests for the MP4 Spatial Media V2 and the JPEG GPano metadata injection.'''

import shutil
import subprocess

import pytest

from r105_revive.media.metadata import (
    build_spatial_v2_boxes,
    inject_photo_gpano_metadata,
    inject_video_360_metadata,
    jpeg_has_gpano,
    verify_video_360_metadata,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc


def _make_video(path, with_audio=False, faststart=False):
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
    cmd += ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-t", "2"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "2"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if faststart:
        cmd += ["-movflags", "+faststart"]
    cmd += [str(path)]
    _run(cmd)
    return path


def _make_jpeg(path):
    _run(
        [
            FFMPEG,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1024x512:rate=1",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(path),
        ]
    )
    return path


def _probe(path):
    proc = _run(
        [FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]
    )
    import json

    return json.loads(proc.stdout)


def _frame_md5(path):
    """MD5 of the first decoded frame, used to prove the payload still decodes."""
    proc = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "md5", "-"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc.stdout.strip()


def _decodes_cleanly(path):
    proc = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    return proc.returncode == 0, (proc.stderr or "").strip()


def test_spatial_boxes_have_the_expected_types():
    st3d, sv3d = build_spatial_v2_boxes("r105-revive")
    assert st3d[4:8] == b"st3d"
    assert sv3d[4:8] == b"sv3d"
    assert b"svhd" in sv3d
    assert b"proj" in sv3d
    assert b"equi" in sv3d


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_inject_video_360_metadata_is_verified_by_ffprobe(tmp_path):
    source = _make_video(tmp_path / "source.mp4")
    target = tmp_path / "out.mp4"
    result = inject_video_360_metadata(source, target)
    assert result.ok is True
    assert target.exists()
    assert verify_video_360_metadata(target) is True

    # The injected file must still decode to exactly the same picture.
    ok, errors = _decodes_cleanly(target)
    assert ok is True, errors[-2000:]
    assert _frame_md5(target) == _frame_md5(source)


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_audio_track_survives_the_injection(tmp_path):
    source = _make_video(tmp_path / "av.mp4", with_audio=True)
    before = _probe(source)
    target = tmp_path / "av_360.mp4"
    inject_video_360_metadata(source, target)
    after = _probe(target)

    audio_before = [s for s in before["streams"] if s["codec_type"] == "audio"]
    audio_after = [s for s in after["streams"] if s["codec_type"] == "audio"]
    assert len(audio_before) == len(audio_after) == 1
    assert float(after["format"]["duration"]) == pytest.approx(
        float(before["format"]["duration"]), abs=0.4
    )


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_faststart_layout_shifts_the_chunk_offsets(tmp_path):
    source = _make_video(tmp_path / "fast.mp4", with_audio=True, faststart=True)
    target = tmp_path / "fast_360.mp4"
    result = inject_video_360_metadata(source, target)
    assert result.ok is True
    assert "shift=0" in result.details or "shift=" in result.details
    assert verify_video_360_metadata(target) is True

    # A faststart file has the moov atom in front of the mdat atom, so the
    # chunk offsets have to be shifted exactly once, not twice.
    ok, errors = _decodes_cleanly(target)
    assert ok is True, errors[-2000:]
    assert _frame_md5(target) == _frame_md5(source)
    after = _probe(target)
    assert [s for s in after["streams"] if s["codec_type"] == "audio"]
    assert float(after["format"]["duration"]) == pytest.approx(2.0, abs=0.4)


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_inject_photo_gpano_metadata(tmp_path):
    source = _make_jpeg(tmp_path / "photo.jpg")
    target = tmp_path / "photo_gpano.jpg"
    result = inject_photo_gpano_metadata(source, target)
    assert result.ok is True
    assert target.exists()
    assert jpeg_has_gpano(target) is True
    payload = target.read_bytes()
    assert b"GPano:ProjectionType" in payload
    assert b"equirectangular" in payload
    info = _probe(target)
    video = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert video["width"] == 1024
    assert video["height"] == 512


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is not available")
def test_photo_injection_replaces_a_previous_xmp_block(tmp_path):
    source = _make_jpeg(tmp_path / "photo.jpg")
    once = tmp_path / "once.jpg"
    twice = tmp_path / "twice.jpg"
    inject_photo_gpano_metadata(source, once)
    inject_photo_gpano_metadata(once, twice)
    assert twice.read_bytes().count(b"xpacket begin") == 1
    assert jpeg_has_gpano(twice) is True
