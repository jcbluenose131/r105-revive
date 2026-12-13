# Changelog

All notable changes to R105-Revive Studio are documented in this file.

## [1.0.0] - 2026-12-13

### Added

* **Portable Windows build**: `packaging/r105_studio.spec` and
  `packaging/build_portable.ps1` produce `R105-Revive-Studio.exe` plus
  `R105-Revive-Studio-Portable-win64.zip`, with FFmpeg bundled into `ffmpeg/`
  when it is available on the build machine.
* `src/r105_revive/paths.py`: one place that resolves static assets, the SD web
  remote and the FFmpeg binaries in both development and frozen mode.
* `src/r105_revive/launcher.py`: desktop entry point that picks the first free
  port, opens the browser once `/api/system` answers and shuts down cleanly.
* `POST /api/system/shutdown` plus a **關閉工作台** button in the top bar.
* A clear banner in the Web Studio when FFmpeg cannot be found.
* `/api/system` now reports `ffmpeg_path`, `ffprobe_ok` and `portable_mode`.
* `packaging/generate_demo_screenshots.py` renders the de-identified
  `docs/studio_demo.png` and `docs/remote_demo.png` from synthetic footage.
* `tests/test_launcher_and_paths.py`, including a smoke test that boots the
  packaged executable, queries `/api/system` and shuts it down again.

### Changed

* The default FFmpeg and FFprobe binaries are resolved through
  `paths.resolve_tool_bin()` instead of assuming a bare name.
* `r105 deploy-sd` reads the SD web remote through `paths.sd_remote_dir()` so it
  also works inside the portable package.
* The documentation examples use neutral sample names
  (`sample_dual_fisheye.mp4`, `sample_photo.jpg`).

## [0.1.0] - 2026-12-13

### Added

* Dual fisheye to equirectangular stitching with per-eye crop, exposure balance
  and a 200% seam zoom preview.
* Pure Python Spatial Media V2 (`st3d` + `sv3d`) injection and JPEG `GPano` XMP
  injection.
* Reframing to 16:9, 9:16 and 1:1 with stereo AAC 48 kHz audio.
* FastAPI Web Studio with a native WebGL ray-casting 360 player.
* Zero dependency SD card web remote driven by the camera OSC interface.
* Windows MTP ingest, folder ingest, hardware encoder probing and an optional
  VRAM lock.
