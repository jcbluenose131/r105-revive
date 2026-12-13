'''Tests for the portable launcher, path resolution and the shutdown endpoint.

The last test boots the real packaged executable (when dist/ exists), checks
GET /api/system and then shuts it down through POST /api/system/shutdown.
'''

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from r105_revive import paths
from r105_revive.launcher import find_free_port
from r105_revive.web import app as web_app

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dist" / "R105-Revive-Studio-Portable"
PORTABLE_EXE = DIST_DIR / "R105-Revive-Studio.exe"
PORTABLE_ZIP = REPO_ROOT / "dist" / "R105-Revive-Studio-Portable-win64.zip"
SMOKE_PORT = 18959


@pytest.fixture()
def client(tmp_path):
    original = web_app.settings.media_root
    web_app.settings.media_root = tmp_path
    web_app.settings.ensure_dirs()
    with TestClient(web_app.app) as test_client:
        yield test_client
    web_app.settings.media_root = original


def test_development_paths_point_at_the_checkout():
    assert paths.is_frozen() is False
    assert (paths.web_static_dir() / "index.html").is_file()
    assert (paths.sd_remote_dir() / "index.html").is_file()
    assert paths.app_dir() == REPO_ROOT


def test_resolve_tool_bin_falls_back_to_the_bare_name():
    assert paths.resolve_tool_bin("r105-tool-that-does-not-exist") == (
        "r105-tool-that-does-not-exist"
    )


def test_resolve_tool_bin_finds_a_sibling_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    exe_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    tool = tmp_path / "ffmpeg" / exe_name
    tool.parent.mkdir(parents=True)
    tool.write_bytes(b"stub")
    resolved = paths.resolve_tool_bin("ffmpeg")
    assert Path(resolved).resolve() == tool.resolve()


def test_find_free_port_skips_a_busy_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        taken = busy.getsockname()[1]
        chosen = find_free_port("127.0.0.1", taken)
    assert chosen != taken
    assert 1 <= chosen <= 65535


def test_system_endpoint_reports_the_portable_fields(client):
    payload = client.get("/api/system").json()
    assert payload["portable_mode"] is False
    assert isinstance(payload["ffmpeg_path"], str) and payload["ffmpeg_path"]
    assert isinstance(payload["ffprobe_ok"], bool)


def test_shutdown_without_a_hook_is_reported_as_not_ok(client):
    web_app.set_shutdown_hook(None)
    payload = client.post("/api/system/shutdown").json()
    assert payload["ok"] is False


def test_shutdown_calls_the_registered_hook(client):
    called = threading.Event()
    web_app.set_shutdown_hook(called.set)
    try:
        payload = client.post("/api/system/shutdown").json()
    finally:
        web_app.set_shutdown_hook(None)
    assert payload["ok"] is True
    assert called.wait(timeout=5)


def test_portable_zip_never_ships_a_real_env():
    if not PORTABLE_ZIP.is_file():
        pytest.skip("portable zip has not been built")
    with zipfile.ZipFile(PORTABLE_ZIP) as archive:
        names = archive.namelist()
    leaked = [n for n in names if Path(n.replace("\\", "/")).name == ".env"]
    assert leaked == []
    assert any(Path(n.replace("\\", "/")).name == ".env.example" for n in names)


def _http_json(url, timeout=2.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def test_portable_exe_boots_serves_and_shuts_down(tmp_path):
    if not PORTABLE_EXE.is_file():
        pytest.skip("portable executable has not been built")

    proc = subprocess.Popen(
        [
            str(PORTABLE_EXE),
            "--no-browser",
            "--port",
            str(SMOKE_PORT),
            "--media-root",
            str(tmp_path / "media"),
        ],
        cwd=str(tmp_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = None
    try:
        deadline = time.time() + 120
        while time.time() < deadline and proc.poll() is None:
            for port in range(SMOKE_PORT, SMOKE_PORT + 20):
                try:
                    status, payload = _http_json(
                        "http://127.0.0.1:%d/api/system" % port, timeout=2.0
                    )
                except (urllib.error.URLError, OSError, ValueError):
                    continue
                if status == 200:
                    base = "http://127.0.0.1:%d" % port
                    break
            if base:
                break
            time.sleep(0.5)

        assert base, "the portable executable never answered /api/system"
        assert payload["portable_mode"] is True
        assert payload["ffmpeg_ok"] is True
        assert Path(payload["media_root"]) == (tmp_path / "media")

        status, index_html = _http_json(base + "/api/system")
        assert status == 200

        request = urllib.request.Request(base + "/api/system/shutdown", method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
            body = json.loads(response.read().decode("utf-8"))
        assert body["ok"] is True

        assert proc.wait(timeout=60) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)
