from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

try:  # package import (development / r105-studio-launcher entry point)
    from .web import app as web_app
except ImportError:  # pragma: no cover - PyInstaller runs this file as a script
    from r105_revive.web import app as web_app


def _redirect_stdio_when_windowless() -> None:
    """In PyInstaller console=False builds, sys.stdout/stderr are None.

    Uvicorn crashes when calling sys.stderr.isatty() unless streams exist.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = Path.home() / ".r105_revive"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "studio.log"
    stream = log_path.open("a", encoding="utf-8", errors="replace", buffering=1)
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _probe_running_studio(host: str, port: int) -> bool:
    """Return True if an R105-Revive Studio instance is already serving on host:port."""
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/system", timeout=0.6) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", "replace"))
            return "ffmpeg_ok" in data and "encoder" in data
    except Exception:
        return False


def find_free_port(host: str, preferred: int) -> int:
    for port in (preferred, *range(preferred + 1, preferred + 20)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _wait_and_open(url: str) -> None:
    health = url.rstrip("/") + "/api/system"
    for _ in range(50):
        try:
            with urllib.request.urlopen(health, timeout=1.0) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.15)


def main(argv: list[str] | None = None) -> int:
    _redirect_stdio_when_windowless()
    parser = argparse.ArgumentParser(description="R105-Revive Studio Desktop Launcher")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18950)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--media-root", default="")
    args = parser.parse_args(argv)

    if args.media_root:
        os.environ["R105_MEDIA_ROOT"] = args.media_root
        web_app.settings.media_root = Path(args.media_root)
        web_app.settings.ensure_dirs()

    # Reuse existing instance when Eric double-clicks the desktop shortcut again
    if not args.media_root and _probe_running_studio(args.host, args.port):
        if not args.no_browser:
            webbrowser.open(f"http://{args.host}:{args.port}/")
        return 0

    port = find_free_port(args.host, args.port)
    url = f"http://{args.host}:{port}/"
    config = uvicorn.Config(
        web_app.app,
        host=args.host,
        port=port,
        log_level="warning",
        log_config=None,
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(config)

    def _force_exit() -> None:
        os._exit(0)

    def _request_shutdown() -> None:
        server.should_exit = True
        # Ensure open browser Keep-Alive / <video> Range connections never hang exit.
        timer = threading.Timer(0.9, _force_exit)
        timer.daemon = True
        timer.start()

    web_app.set_shutdown_hook(_request_shutdown)

    if not args.no_browser:
        threading.Thread(target=_wait_and_open, args=(url,), daemon=True).start()

    print(f"R105-Revive Studio running at {url}")
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
