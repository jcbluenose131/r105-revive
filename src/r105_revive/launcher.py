from __future__ import annotations

import argparse
import os
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn

try:  # package import (development / r105-studio-launcher entry point)
    from .web import app as web_app
except ImportError:  # pragma: no cover - PyInstaller runs this file as a script
    from r105_revive.web import app as web_app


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
    parser = argparse.ArgumentParser(description="R105-Revive Studio Desktop Launcher")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18950)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--media-root", default="")
    args = parser.parse_args(argv)

    if args.media_root:
        os.environ["R105_MEDIA_ROOT"] = args.media_root
        from pathlib import Path

        web_app.settings.media_root = Path(args.media_root)
        web_app.settings.ensure_dirs()

    port = find_free_port(args.host, args.port)
    url = f"http://{args.host}:{port}/"
    config = uvicorn.Config(web_app.app, host=args.host, port=port, log_level="warning")
    server = uvicorn.Server(config)

    def _request_shutdown() -> None:
        server.should_exit = True

    web_app.set_shutdown_hook(_request_shutdown)

    if not args.no_browser:
        threading.Thread(target=_wait_and_open, args=(url,), daemon=True).start()

    print(f"R105-Revive Studio running at {url} (press Ctrl+C or click Shutdown in UI)")
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
