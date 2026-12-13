"""Tests for v1.1 file management, thumbnail caching, MTP delete, and console-free helpers."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading

import pytest
from fastapi.testclient import TestClient

from r105_revive import launcher, paths
from r105_revive.ingest import mtp_windows
from r105_revive.web import app as web_app

FFMPEG = shutil.which("ffmpeg")


@pytest.fixture()
def client(tmp_path):
    original = web_app.settings.media_root
    web_app.settings.media_root = tmp_path
    web_app.settings.ensure_dirs()
    with TestClient(web_app.app) as test_client:
        yield test_client
    web_app.settings.media_root = original


def test_subprocess_kwargs_hides_windows_on_win32():
    kw = paths.subprocess_kwargs()
    if sys.platform == "win32":
        assert kw.get("creationflags") == subprocess.CREATE_NO_WINDOW
    else:
        assert kw == {}


def test_upload_delete_and_batch_delete_flow(client, tmp_path):
    r_bad = client.post("/api/files/upload?filename=bad.exe", content=b"123")
    assert r_bad.status_code == 400

    r_up1 = client.post("/api/files/upload?filename=clip_a.mp4", content=b"fake-mp4-data")
    assert r_up1.status_code == 200
    assert (tmp_path / "raw" / "clip_a.mp4").read_bytes() == b"fake-mp4-data"

    r_up2 = client.post("/api/files/upload?filename=pic_b.jpg", content=b"fake-jpg-data")
    assert r_up2.status_code == 200
    assert (tmp_path / "raw" / "pic_b.jpg").is_file()

    # Path traversal must be rejected cleanly
    assert client.delete("/api/files/raw/..%5Cevil.jpg").status_code in (400, 404)

    r_del = client.delete("/api/files/raw/clip_a.mp4")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] == "clip_a.mp4"
    assert not (tmp_path / "raw" / "clip_a.mp4").exists()

    r_batch = client.post(
        "/api/files/delete-batch",
        json={"bucket": "raw", "filenames": ["pic_b.jpg", "missing.mp4"]},
    )
    assert r_batch.status_code == 200
    data = r_batch.json()
    assert data["deleted"] == ["pic_b.jpg"]
    assert data["missing"] == ["missing.mp4"]
    assert not (tmp_path / "raw" / "pic_b.jpg").exists()


def test_thumbnail_generation_and_cleanup(client, tmp_path):
    if FFMPEG is None:
        pytest.skip("ffmpeg is not available")
    img_path = tmp_path / "raw" / "sample.jpg"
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
            "testsrc2=size=320x160:duration=1",
            "-frames:v",
            "1",
            str(img_path),
        ],
        capture_output=True,
        check=True,
    )
    thumb = client.get("/api/files/thumb/raw/sample.jpg")
    assert thumb.status_code == 200
    assert thumb.headers["content-type"].startswith("image/jpeg")
    assert len(thumb.content) > 200

    # Thumb dir is hidden (calibration/.thumbs) and must not leak into /api/media
    media_payload = client.get("/api/media").json()
    assert [x["name"] for x in media_payload["raw"]] == ["sample.jpg"]

    # Deleting original removes cached thumbnail too
    assert client.delete("/api/files/raw/sample.jpg").status_code == 200
    thumbs = list((tmp_path / "calibration" / ".thumbs").glob("*.jpg"))
    assert thumbs == []


def test_mtp_files_cross_reference_and_delete(client, tmp_path, monkeypatch):
    (tmp_path / "raw" / "already.jpg").write_bytes(b"123456")

    monkeypatch.setattr(
        mtp_windows,
        "list_mtp_items",
        lambda device_hint="360 CAM": {
            "ok": True,
            "device": "LGE 360 CAM MTP Device",
            "items": [
                {"name": "already.jpg", "rel_path": "DCIM/already.jpg", "size": 6, "ext": ".jpg"},
                {
                    "name": "only_cam.mp4",
                    "rel_path": "DCIM/only_cam.mp4",
                    "size": 999,
                    "ext": ".mp4",
                },
            ],
        },
    )
    res = client.get("/api/ingest/mtp/files").json()
    assert res["ok"] is True
    by_name = {i["name"]: i for i in res["items"]}
    assert by_name["already.jpg"]["already_pulled"] is True
    assert by_name["only_cam.mp4"]["already_pulled"] is False

    deleted_calls = []

    def fake_delete(names, device_hint="360 CAM"):
        deleted_calls.append(list(names))
        return {
            "ok": True,
            "device": "LGE 360 CAM MTP Device",
            "items": [{"name": n, "status": "deleted"} for n in names],
        }

    monkeypatch.setattr(mtp_windows, "delete_mtp_items", fake_delete)
    del_res = client.post("/api/ingest/mtp/delete", json={"names": ["already.jpg"]}).json()
    assert del_res["ok"] is True
    assert del_res["deleted"] == 1
    assert deleted_calls == [["already.jpg"]]


def test_drives_and_redirect_stdio(client, monkeypatch, tmp_path):
    res = client.get("/api/ingest/drives")
    assert res.status_code == 200
    assert isinstance(res.json()["drives"], list)

    monkeypatch.setattr(launcher.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    launcher._redirect_stdio_when_windowless()
    assert sys.stdout is not None and sys.stderr is not None
    sys.stdout.write("windowless-ok\n")
    sys.stdout.flush()
    assert "windowless-ok" in (tmp_path / ".r105_revive" / "studio.log").read_text(encoding="utf-8")


def test_shutdown_sets_connection_close_header(client):
    called = threading.Event()
    web_app.set_shutdown_hook(called.set)
    try:
        resp = client.post("/api/system/shutdown")
    finally:
        web_app.set_shutdown_hook(None)
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert resp.headers.get("connection", "").lower() == "close"
    assert called.wait(timeout=3)
