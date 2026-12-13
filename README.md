# R105-Revive Studio

**Cross-platform desktop stitching studio, spatial metadata injector, and zero-install SD web remote for the LG 360 CAM (LG-R105).**

R105-Revive Studio turns an orphaned LG 360 CAM into a modern 360 video production
pipeline: pull the original dual-fisheye footage off the camera, stitch it to
equirectangular 360 video, inject Google Spatial Media V2 metadata so phones and
YouTube treat it as real 360, then reframe it into vertical shorts with a native
WebGL ray-casting preview. A companion zero-dependency web remote lives on the
camera's microSD card so the camera can be driven from a phone browser.

> MIT licensed. Every algorithm in this repository is original work.

![Web Studio console](docs/studio_demo.png)

---

## Features

| Area | What it does |
| --- | --- |
| **Ingest & File Manager** | Zero-terminal Windows MTP pull & delete through Shell COM namespace (the R105 has no drive letter), native Windows `FolderBrowserDialog` picker, removable microSD drive auto-detection, drag-and-drop upload, 320px FFmpeg thumbnails, batch/single delete, and Explorer reveal. |
| **Probe** | `ffprobe` structure report with mtime+size caching written to the calibration folder for real-hardware ground truth. |
| **Encoder** | One-frame real hardware probe across `h264_nvenc / h264_qsv / h264_amf / h264_videotoolbox / libx264` with high-quality rate control (`-global_quality 18` / `-cq 18` / `-crf 17`) preserving the camera's 16.9 Mbps detail. |
| **VRAM lock** | Optional TCP JSON-Lines lock on `127.0.0.1:18899`, engaged only when an NVIDIA encoder is selected. Fail-open by design. |
| **Stitch (`v1.2.0`)** | 16-bit LUT `remap` + 14° cosine `maskedmerge` feather blending in planar `gbrp` color space (plus optional per-eye crop / exposure balance & seam 200% zoom preview), eliminating hard ±90° stitch lines. |
| **Metadata** | Pure Python MP4 Spatial Media V2 (`st3d` + `sv3d`) injection with `stco`/`co64` chunk offset re-computation, plus JPEG `GPano` XMP injection. |
| **Reframe** | Aspect-true (`h_fov` + `v_fov`) multi-keyframe smoothstep path interpolation to flat `16:9 / 9:16 / 1:1` clips with guaranteed stereo AAC 48 kHz audio (zero portrait stretching). |
| **Web Studio (`v1.2.0`)** | Zero-console 3-pane Darkroom NLE FastAPI workspace on `127.0.0.1:18950` with a 3-mode viewer (live feathered dual-fisheye 360° + equirectangular 360°/Little Planet + native flat `<video>` player for clipped exports). |
| **SD web remote** | Zero-dependency OLED-friendly page for the camera microSD card, driven by the camera's OSC interface. |

Companion Android 64-bit mobile app (`GPL-3.0`): [`jcbluenose131/r105-opencompanion-android`](https://github.com/jcbluenose131/r105-opencompanion-android).

---

## Architecture

```mermaid
flowchart LR
    subgraph Camera[LG 360 CAM on microSD]
        OSC[OSC control API]
        MTP[MTP / WPD device]
    end

    subgraph Desktop[Desktop workstation]
        CLI[r105 CLI]
        Studio[FastAPI Web Studio :18950]
        Ingest[ingest mtp_windows / folder]
        Media[media encoder / stitcher / metadata / reframe]
        Lock[hooks vram_lock :18899]
        Player[WebGL ray-casting player]
    end

    subgraph Device[Handheld]
        Remote[sd_web_remote page]
    end

    MTP --> Ingest
    Ingest --> Media
    CLI --> Media
    Studio --> Media
    Media --> Player
    Media -.->|only for *_nvenc| Lock
    OSC <--> Remote
    Remote -.->|wireless LAN| OSC
    Studio --> Player
```

---

## Install

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # Windows
.venv/bin/python -m pip install -e ".[dev]"        # macOS / Linux
cp .env.example .env
```

Edit `.env` so `R105_MEDIA_ROOT` points at a writable media folder.
The repository never hard-codes a machine specific path.

## Use

```bash
.venv/Scripts/r105 doctor                 # check ffmpeg, encoder and media root
.venv/Scripts/r105 pull --source mtp      # pull straight off the camera
.venv/Scripts/r105 pull --source folder --path ~/Footage
.venv/Scripts/r105 probe ~/R105_Media/raw --json
.venv/Scripts/r105 stitch sample_dual_fisheye.mp4 --audio-mode copy
.venv/Scripts/r105 reframe sample_dual_fisheye_360.mp4 --aspect 9:16
.venv/Scripts/r105 tag-photo sample_photo.jpg     # inject GPano XMP into a 360 still
.venv/Scripts/r105 studio                 # open http://127.0.0.1:18950
```

### One-click launch

* Windows: `start_studio.bat`
* macOS / Linux: `./start_studio.sh`

### Portable Windows build (no Python, no install — `v1.2.0`)

`R105-Revive-Studio-Portable-win64.zip` is a self-contained, **zero-console-window** (`console=False` + `CREATE_NO_WINDOW`) desktop package.

1. Unzip it anywhere (download from [Releases](../../releases)).
2. Double-click `R105-Revive-Studio.exe`: no terminal window pops up, single-instance shortcut reuse opens your default browser automatically on the first free port (`18950`).
3. When finished, click **關閉工作台** (Shutdown) in the top-right corner: active video streams close, the backend server terminates cleanly (`Connection: close`), and an explicit overlay confirms it is safe to unplug the camera USB cable (Windows MTP/WPD requires no "Safely Remove Hardware" eject when idle).

When the package ships an `ffmpeg/` sub folder it runs out of the box. When it
does not, drop `ffmpeg.exe` and `ffprobe.exe` into `ffmpeg/` next to the
executable (or add them to the system `PATH`) and start it again. The Web
Studio shows a clear banner while FFmpeg is missing.

Rebuild the package with:

```bash
.venv/Scripts/python -m pip install -e ".[dev]"
powershell -File packaging/build_portable.ps1
```

![Web Studio console](docs/studio_demo.png)

![SD card web remote](docs/remote_demo.png)

### Deploy the SD web remote

```bash
.venv/Scripts/r105 deploy-sd --dest /media/e/app
```

The remote page is fully offline: no CDN, no web font, no analytics.

---

## Web Studio API

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/api/system` | GET | Encoder, ffmpeg health, media root, free space, MTP devices, portable mode |
| `/api/system/pick-folder` | POST | Native topmost Windows `FolderBrowserDialog` picker |
| `/api/system/shutdown` | POST | Guaranteed backend exit with `Connection: close` |
| `/api/ingest/mtp` | POST | Pull from the connected camera |
| `/api/ingest/mtp/files` | GET | Inspect camera MTP files with local sync status (`already_pulled`) |
| `/api/ingest/mtp/delete` | POST | Permanently delete selected originals from the connected camera |
| `/api/ingest/drives` | GET | Auto-detect removable microSD drives and `DCIM` counts |
| `/api/ingest/folder` | POST | Import a folder |
| `/api/media` | GET | List raw, stitched and reframe assets (cached `ffprobe` metadata) |
| `/api/files/upload` | POST | Raw-body `.mp4`/`.jpg` upload for browser drag-and-drop |
| `/api/files/thumb/{bucket}/{filename}` | GET | 320px JPEG thumbnail cached via FFmpeg |
| `/api/files/reveal` | POST | Reveal asset in Windows Explorer (`/select`) |
| `/api/files/delete-batch` | POST | Batch delete local media assets + cached thumbs |
| `/api/files/{bucket}/{filename}` | GET / DELETE | Range-capable streaming or single-file delete |
| `/api/probe` | POST | Probe one file |
| `/api/calibration` | GET / POST | Read or write the calibration profile |
| `/api/calibration/preview` | POST | Stitch a single frame and render a seam zoom |
| `/api/jobs/stitch` | POST | Queue a stitch job |
| `/api/jobs/reframe` | POST | Queue a reframe job |
| `/api/jobs/{job_id}` | GET | Job status |
| `/api/files/{bucket}/{filename}` | GET | Range-capable media streaming |

---

## Spatial metadata

`inject_video_360_metadata()` rewrites the `moov` atom in place:

* builds `st3d` (stereo mode) and `sv3d` (`svhd` + `prhd` + `equi`) boxes,
* injects them into the video sample entry of the video track,
* re-computes every parent container length,
* shifts `stco`/`co64` chunk offsets when the `moov` atom sits before `mdat`.

`inject_photo_gpano_metadata()` writes an XMP `APP1` segment with `GPano`
projection metadata so stills open in panorama viewers.

---

## SD web remote

`sd_web_remote/` is served by the camera's own OSC HTTP interface:

* `GET /osc/info` to discover the available API list,
* `POST /osc/commands/execute` for `camera.startSession`, `camera.setOptions`, `camera.takePicture`, `camera.startCapture`, `camera.stopCapture`,
* `POST /osc/state` polled every two seconds for battery and recording state.

The UI is OLED first: pure black background, a breathing red frame while recording,
large controls in the lower 40% of the screen, a 19 minute 15 second recording
warning, a physical-button / LED cheat sheet drawer, and a one-tap OSC JSON
diagnostics export. Append `?mock=1` to run it fully offline.

---

## Development

```bash
.venv/Scripts/ruff check src tests
.venv/Scripts/pytest -v
```

## License

MIT. See [LICENSE](LICENSE).

繁體中文說明請見 [README.zh-TW.md](README.zh-TW.md)。
