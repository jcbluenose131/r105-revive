'''Tests for the hardware encoder probe and the optional VRAM lock client.'''

import json
import shutil
import socket
import threading

import pytest

from r105_revive.hooks.vram_lock import OptionalVramLock
from r105_revive.media.encoder import (
    H264_CANDIDATES,
    detect_best_encoder,
    probe_all_encoders,
    probe_encoder,
)

FFMPEG = shutil.which("ffmpeg")
CPU_PROFILE = next(p for p in H264_CANDIDATES if p.codec == "libx264")


class MockLockServer:
    """A tiny TCP server that answers one lock request."""

    def __init__(self, response):
        self.response = response
        self.received = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            conn, _addr = self._sock.accept()
        except OSError:
            return
        with conn:
            data = conn.makefile("r", encoding="utf-8").readline()
            self.received.append(json.loads(data))
            conn.sendall((json.dumps(self.response) + "\n").encode("utf-8"))

    def close(self):
        try:
            self._sock.close()
        except OSError:
            pass


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not available")
def test_probe_encoder_accepts_a_working_codec():
    assert probe_encoder(FFMPEG, CPU_PROFILE) is True


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not available")
def test_probe_encoder_rejects_an_unknown_codec():
    from r105_revive.media.encoder import EncoderProfile

    broken = EncoderProfile("h264_not_a_real_codec", "yuv420p", "cpu", False, False, ())
    assert probe_encoder(FFMPEG, broken) is False


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not available")
def test_detect_best_encoder_returns_a_usable_profile():
    chosen = detect_best_encoder(FFMPEG)
    assert chosen.codec in [p.codec for p in H264_CANDIDATES]
    assert probe_encoder(FFMPEG, chosen) is True


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not available")
def test_probe_all_encoders_reports_every_candidate():
    availability = probe_all_encoders(FFMPEG)
    assert "h264_qsv" in availability
    assert "h264_nvenc" in availability
    assert availability["libx264"] is True


def test_vram_lock_acquires_when_the_server_grants_it():
    server = MockLockServer({"status": "acquired", "token": "abc"})
    try:
        with OptionalVramLock("127.0.0.1:%d" % server.port) as lock:
            assert lock.acquired is True
            assert server.received[0]["action"] == "acquire"
            assert server.received[0]["device"] == "gpu0"
    finally:
        server.close()


def test_vram_lock_fails_open_when_the_server_denies():
    server = MockLockServer({"status": "denied"})
    try:
        with OptionalVramLock("127.0.0.1:%d" % server.port) as lock:
            assert lock.acquired is False
    finally:
        server.close()


def test_vram_lock_fails_open_when_the_server_is_absent():
    with OptionalVramLock("127.0.0.1:1", acquire_timeout_s=1) as lock:
        assert lock.acquired is False


def test_vram_lock_is_disabled_without_an_address():
    lock = OptionalVramLock("")
    assert lock.enabled is False
    with lock:
        assert lock.acquired is False


def test_vram_lock_releases_the_socket():
    server = MockLockServer({"status": "acquired"})
    try:
        with OptionalVramLock("127.0.0.1:%d" % server.port) as lock:
            assert lock.acquired is True
        assert lock.acquired is False
        assert lock._sock is None
    finally:
        server.close()
