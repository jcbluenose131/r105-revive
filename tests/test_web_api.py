'''Tests for the FastAPI contract of the R105-Revive Web Studio.'''

import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from r105_revive.media.metadata import jpeg_has_gpano, verify_video_360_metadata
from r105_revive.web import app as web_app

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


@pytest.fixture()
def client(tmp_path):
    original = web_app.settings.media_root
    web_app.settings.media_root = tmp_path
    web_app.settings.ensure_dirs()
    with TestClient(web_app.app) as test_client:
        yield test_client
    web_app.settings.media_root = original


def _make_video(path):
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=512x512:rate=15",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )
    return path


def test_system_endpoint_shape(client):
    payload = client.get("/api/system").json()
    assert set(["encoder", "ffmpeg_ok", "media_root", "free_gb", "mtp_devices"]).issubset(
        payload.keys()
    )
    assert isinstance(payload["encoder"], dict)
    assert isinstance(payload["mtp_devices"], list)


def test_ingest_folder_counts_pulled_and_skipped(client, tmp_path):
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "a.jpg").write_bytes(b"12345")
    (source / "b.mp4").write_bytes(b"6789")

    first = client.post(
        "/api/ingest/folder", json={"source_dir": str(source), "copy_files": True}
    ).json()
    assert first["ok"] is True
    assert first["pulled"] == 2
    assert first["skipped"] == 0

    second = client.post(
        "/api/ingest/folder", json={"source_dir": str(source), "copy_files": True}
    ).json()
    assert second["pulled"] == 0
    assert second["skipped"] == 2


def test_ingest_folder_rejects_a_missing_directory(client, tmp_path):
    response = client.post(
        "/api/ingest/folder", json={"source_dir": str(tmp_path / "nope")}
    )
    assert response.status_code == 404


def test_media_endpoint_lists_every_bucket(client):
    payload = client.get("/api/media").json()
    assert set(["raw", "stitched_360", "reframe"]).issubset(payload.keys())
    assert isinstance(payload["raw"], list)


def test_probe_endpoint_reports_the_structure(client, tmp_path):
    if FFMPEG is None:
        pytest.skip("ffmpeg is not available")
    video = _make_video(tmp_path / "raw" / "clip.mp4")
    payload = client.post("/api/probe", json={"path": str(video)}).json()
    assert payload["error"] == ""
    assert payload["streams"][0]["codec_type"] == "video"
    assert "detected_layout" in payload
    assert "has_gpano" in payload


def test_probe_endpoint_returns_404_for_a_missing_file(client, tmp_path):
    response = client.post("/api/probe", json={"path": str(tmp_path / "ghost.mp4")})
    assert response.status_code == 404


def test_calibration_round_trip(client):
    saved = client.post(
        "/api/calibration",
        json={"yaw": 12.5, "pitch": -3.0, "roll": 0.0, "fov": 95.0},
    ).json()
    assert saved["yaw"] == 12.5
    loaded = client.get("/api/calibration").json()
    assert loaded["yaw"] == 12.5
    assert loaded["pitch"] == -3.0


def test_stitch_job_runs_end_to_end(client, tmp_path):
    if FFMPEG is None:
        pytest.skip("ffmpeg is not available")
    _make_video(tmp_path / "raw" / "clip.mp4")
    created = client.post(
        "/api/jobs/stitch", json={"filename": "clip.mp4", "audio_mode": "copy"}
    ).json()
    assert created["status"] == "queued"
    assert created["job_id"]

    status = {}
    for _ in range(120):
        status = client.get("/api/jobs/%s" % created["job_id"]).json()
        if status["status"] in {"done", "failed"}:
            break
        time.sleep(0.5)
    assert status["status"] == "done", status
    assert status["output_file"]
    stitched_out = tmp_path / "stitched_360" / "clip_360.mp4"
    assert stitched_out.exists()
    if FFPROBE is not None:
        assert verify_video_360_metadata(stitched_out, ffprobe_bin=FFPROBE) is True


def test_tag_photo_endpoint_injects_gpano(client, tmp_path):
    if FFMPEG is None:
        pytest.skip("ffmpeg is not available")
    jpg = tmp_path / "raw" / "pano.jpg"
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=navy:s=512x256",
            "-frames:v",
            "1",
            str(jpg),
        ],
        check=True,
    )
    res = client.post("/api/jobs/tag-photo", json={"filename": "pano.jpg"})
    assert res.status_code == 200, res.text
    out_jpg = tmp_path / "stitched_360" / "pano_gpano.jpg"
    assert out_jpg.exists()
    assert jpeg_has_gpano(out_jpg) is True


def test_stitch_job_rejects_an_unknown_file(client):
    response = client.post("/api/jobs/stitch", json={"filename": "ghost.mp4"})
    assert response.status_code == 404


def test_job_status_of_an_unknown_id_is_404(client):
    assert client.get("/api/jobs/does-not-exist").status_code == 404


def test_files_endpoint_supports_range_requests(client, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    payload = bytes(range(256)) * 4
    (raw / "blob.bin").write_bytes(payload)

    full = client.get("/api/files/raw/blob.bin")
    assert full.status_code == 200
    assert full.content == payload

    partial = client.get("/api/files/raw/blob.bin", headers={"Range": "bytes=0-9"})
    assert partial.status_code == 206
    assert partial.content == payload[:10]
    assert partial.headers["content-range"] == "bytes 0-9/%d" % len(payload)


def test_files_endpoint_rejects_unknown_buckets(client):
    assert client.get("/api/files/nope/file.bin").status_code == 404


def test_files_endpoint_rejects_path_escape(client, tmp_path):
    (tmp_path / "outside.txt").write_bytes(b"nope")
    response = client.get("/api/files/raw/..%2Foutside.txt")
    assert response.status_code in {400, 404}


def test_index_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "R105-Revive" in response.text
