'''Generate the de-identified portfolio screenshots.

docs/studio_demo.png  : Web Studio console rendered against a synthetic sample
docs/remote_demo.png  : SD card web remote talking to the mocked OSC camera

Everything is synthetic: a temporary media root, an FFmpeg generated colour
sample and the mocked camera. No real footage, no real device, no personal path
is ever rendered into the images.
'''

from __future__ import annotations

import argparse
import functools
import http.server
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

SAMPLE_NAME = "sample_dual_fisheye.mp4"


def _wait_http(url: str, timeout: float = 90.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("server never answered: %s" % url)


def _serve(app, port: int):
    import uvicorn

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    return server


def _serve_static(directory: Path):
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(directory)
    )
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, int(httpd.server_address[1])


def _make_sample(path: Path, ffmpeg_bin: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=2560x1280:rate=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-ar",
            "48000",
            str(path),
        ],
        check=True,
        timeout=900,
    )


def _launch(playwright):
    args = [
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "--enable-unsafe-swiftshader",
        "--ignore-gpu-blocklist",
        "--autoplay-policy=no-user-gesture-required",
    ]
    try:
        return playwright.chromium.launch(channel="chrome", args=args)
    except Exception:
        return playwright.chromium.launch(args=args)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate the demo screenshots")
    parser.add_argument("--port", type=int, default=18970)
    parser.add_argument("--osc-port", type=int, default=18971)
    args = parser.parse_args()

    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"

    with tempfile.TemporaryDirectory(prefix="r105_demo_") as tmp:
        media_root = Path(tmp) / "media"
        media_root.mkdir(parents=True, exist_ok=True)
        os.environ["R105_MEDIA_ROOT"] = str(media_root)

        sys.path.insert(0, str(ROOT / "src"))
        from r105_revive.osc import mock_server as osc_mock  # noqa: E402
        from r105_revive.web import app as web_app  # noqa: E402

        try:  # never let a real camera show up in the screenshot
            from r105_revive.ingest import mtp_windows  # noqa: E402

            mtp_windows.list_mtp_items = lambda: {"ok": False, "items": []}
        except Exception:
            pass

        web_app.settings.media_root = media_root
        web_app.settings.ensure_dirs()
        _make_sample(web_app.settings.raw_dir / SAMPLE_NAME, ffmpeg_bin)

        studio = _serve(web_app.app, args.port)
        osc = _serve(osc_mock.app, args.osc_port)
        static_dir = ROOT / "sd_web_remote"
        httpd, static_port = _serve_static(static_dir)

        _wait_http("http://127.0.0.1:%d/api/system" % args.port)
        _wait_http("http://127.0.0.1:%d/osc/info" % args.osc_port)

        DOCS.mkdir(parents=True, exist_ok=True)
        studio_png = DOCS / "studio_demo.png"
        remote_png = DOCS / "remote_demo.png"

        from playwright.sync_api import sync_playwright

        console_errors = []
        with sync_playwright() as playwright:
            browser = _launch(playwright)

            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )
            page.goto("http://127.0.0.1:%d/" % args.port, wait_until="networkidle")
            page.wait_for_selector("#system-card dt")
            page.click("#file-list li:first-child")
            try:
                page.wait_for_function(
                    "document.getElementById('src-video').readyState >= 2",
                    timeout=15000,
                )
            except Exception:
                print("warning: the sample video never reached readyState 2")
            page.click("#btn-calibration-preview")
            page.wait_for_selector("#preview-pair:not([hidden]) img")
            page.wait_for_function(
                "Array.from(document.querySelectorAll('#preview-pair img'))"
                ".every(function (img) { return img.complete && img.naturalWidth > 0; })"
            )
            page.wait_for_function(
                "window.R105Studio && window.R105Studio.state && "
                "window.R105Studio.state.hasMedia === true",
                timeout=15000,
            )
            time.sleep(0.6)
            page.screenshot(path=str(studio_png), full_page=True)

            phone = browser.new_page(viewport={"width": 390, "height": 844})
            phone.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )
            phone.goto(
                "http://127.0.0.1:%d/index.html?base=http://127.0.0.1:%d"
                % (static_port, args.osc_port),
                wait_until="networkidle",
            )
            phone.wait_for_function(
                "document.getElementById('link-label').textContent === '已連線'"
            )
            time.sleep(0.8)
            phone.screenshot(path=str(remote_png), full_page=False)

            browser.close()

        httpd.shutdown()
        studio.should_exit = True
        osc.should_exit = True

    print("studio_demo:", studio_png)
    print("remote_demo:", remote_png)
    print("console errors: %d" % len(console_errors))
    for line in console_errors:
        print("  !", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
