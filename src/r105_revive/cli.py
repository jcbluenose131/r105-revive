'''Command line interface for the R105-Revive Studio.

Every command resolves its paths from the settings, which read the local .env
file. No machine specific path is ever hard coded inside the package.
'''

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import typer
from rich.console import Console

from .config import Settings
from .media.encoder import detect_best_encoder, probe_all_encoders
from .media.probe import probe_directory

app = typer.Typer(
    add_completion=False,
    help="R105-Revive Studio: LG 360 CAM stitching workbench and SD web remote deployer.",
)
console = Console()


def get_settings():
    return Settings()


@app.command()
def doctor():
    """Check ffmpeg, the usable encoder, the media root and the VRAM lock."""
    settings = get_settings()
    settings.ensure_dirs()
    console.print("[bold]R105-Revive Studio doctor[/bold]")
    console.print("media root : %s" % settings.media_root)

    ffmpeg_ok = shutil.which(settings.ffmpeg_bin) is not None
    ffprobe_ok = shutil.which(settings.ffprobe_bin) is not None
    console.print("ffmpeg     : %s" % ("found" if ffmpeg_ok else "MISSING"))
    console.print("ffprobe    : %s" % ("found" if ffprobe_ok else "MISSING"))

    encoder = detect_best_encoder(
        settings.ffmpeg_bin, override=settings.encoder_override
    )
    console.print("encoder    : %s (%s)" % (encoder.codec, encoder.backend))
    console.print(
        "nvidia vram: %s" % ("yes" if encoder.uses_nvidia_vram else "no")
    )
    if settings.vram_lock_addr:
        console.print("vram lock  : %s" % settings.vram_lock_addr)
    else:
        console.print("vram lock  : disabled")

    availability = probe_all_encoders(settings.ffmpeg_bin)
    for codec, usable in availability.items():
        console.print("  %-22s %s" % (codec, "usable" if usable else "unavailable"))
    return {"ffmpeg_ok": ffmpeg_ok, "encoder": encoder.to_dict()}


@app.command()
def pull(
    source: str = typer.Option("mtp", help="mtp or folder"),
    path: str = typer.Option("", help="Source folder when --source folder"),
    overwrite: bool = typer.Option(False, help="Overwrite existing files"),
):
    """Pull media from the camera (MTP) or from a plain folder."""
    from .ingest.folder import pull_from_folder
    from .ingest.mtp_windows import MtpError, pull_from_mtp

    settings = get_settings()
    settings.ensure_dirs()
    dest = settings.raw_dir

    if source.lower() == "mtp":
        try:
            result = pull_from_mtp(dest, overwrite=overwrite)
        except MtpError as exc:
            console.print("[red]MTP error:[/red] %s" % exc)
            raise typer.Exit(code=2)
        if not result.get("ok"):
            console.print(
                "[yellow]MTP device not found.[/yellow] Short press the power button "
                "for one second to switch the camera on, then retry."
            )
            console.print(json.dumps(result, ensure_ascii=False))
            raise typer.Exit(code=3)
    elif source.lower() == "folder":
        if not path:
            console.print("[red]--path is required with --source folder[/red]")
            raise typer.Exit(code=2)
        result = pull_from_folder(Path(path), dest)
    else:
        console.print("[red]Unknown source:[/red] %s" % source)
        raise typer.Exit(code=2)

    items = result.get("items") or []
    pulled = result.get("pulled")
    skipped = result.get("skipped")
    if pulled is None:
        pulled = sum(1 for i in items if i.get("status") == "pulled")
    if skipped is None:
        skipped = sum(1 for i in items if i.get("status") == "skipped")
    console.print(
        "pulled %s file(s), skipped %s file(s) into %s"
        % (pulled, skipped, dest)
    )
    result["pulled"] = pulled
    result["skipped"] = skipped
    return result


@app.command()
def probe(
    target: str = typer.Argument(..., help="Media file or directory"),
    as_json: bool = typer.Option(False, "--json", help="Write the report as JSON"),
):
    """Probe a media file or a whole directory and store the structure report."""
    settings = get_settings()
    settings.ensure_dirs()
    report = probe_directory(Path(target), ffprobe_bin=settings.ffprobe_bin)

    if as_json:
        out_path = settings.calibration_dir / "real_hardware_probe.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        console.print("report written to %s" % out_path)
        console.print(
            "%s file(s), %s byte(s), %s second(s)"
            % (
                report.get("file_count", 0),
                report.get("total_size_bytes", 0),
                report.get("total_duration_sec", 0),
            )
        )
    else:
        console.print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


@app.command()
def stitch(
    filename: str = typer.Argument(..., help="File name inside the raw folder"),
    audio_mode: str = typer.Option("copy", help="copy or stereo"),
    prefer_hevc: bool = typer.Option(False, help="Prefer HEVC when available"),
):
    """Stitch a dual fisheye recording into an equirectangular 360 video."""
    from .media.calibration import load_profile
    from .media.metadata import inject_video_360_metadata
    from .media.stitcher import stitch as run_stitch

    settings = get_settings()
    settings.ensure_dirs()
    source = settings.raw_dir / filename
    if not source.exists():
        console.print("[red]Source not found:[/red] %s" % source)
        raise typer.Exit(code=2)

    profile = load_profile(settings.calibration_dir)
    profile.audio_mode = audio_mode
    encoder = detect_best_encoder(
        settings.ffmpeg_bin,
        prefer_hevc=prefer_hevc or profile.prefer_hevc,
        override=settings.encoder_override,
    )
    out_path = settings.stitched_dir / (source.stem + "_360.mp4")
    result = run_stitch(
        source,
        out_path,
        profile,
        settings.ffmpeg_bin,
        encoder=encoder,
        vram_lock_addr=settings.vram_lock_addr,
        gpu_device=settings.gpu_device,
    )
    if not result["ok"]:
        console.print("[red]stitch failed:[/red] %s" % result["error"])
        raise typer.Exit(code=1)

    meta = inject_video_360_metadata(out_path, out_path, source_tag="r105-revive")
    if not meta.ok:
        console.print("[yellow]spatial metadata injection failed:[/yellow] %s" % meta.details)
    else:
        console.print("[green]spatial metadata:[/green] %s" % meta.details)
    console.print("[green]stitched:[/green] %s" % out_path)
    return result


@app.command()
def reframe(
    filename: str = typer.Argument(..., help="File name inside the stitched folder"),
    aspect: str = typer.Option("16:9", help="16:9, 9:16 or 1:1"),
):
    """Reframe a stitched 360 video into a flat social clip."""
    from .media.reframe import Keyframe, reframe_video

    settings = get_settings()
    settings.ensure_dirs()
    source = settings.stitched_dir / filename
    if not source.exists():
        console.print("[red]Source not found:[/red] %s" % source)
        raise typer.Exit(code=2)

    encoder = detect_best_encoder(settings.ffmpeg_bin, override=settings.encoder_override)
    out_path = settings.reframe_dir / (source.stem + "_%s.mp4" % aspect.replace(":", "x"))
    result = reframe_video(
        source,
        out_path,
        [Keyframe()],
        aspect=aspect,
        ffmpeg_bin=settings.ffmpeg_bin,
        ffprobe_bin=settings.ffprobe_bin,
        encoder=encoder,
        vram_lock_addr=settings.vram_lock_addr,
        gpu_device=settings.gpu_device,
    )
    if not result["ok"]:
        console.print("[red]reframe failed:[/red] %s" % result["error"])
        raise typer.Exit(code=1)
    console.print("[green]reframed:[/green] %s" % out_path)
    return result


@app.command("tag-photo")
def tag_photo(
    filename: str = typer.Argument(..., help="JPEG file name inside the raw folder"),
):
    """Inject Google GPano XMP metadata into a 360 JPEG for Samsung Gallery & Google Photos."""
    from .media.metadata import inject_photo_gpano_metadata

    settings = get_settings()
    settings.ensure_dirs()
    source = settings.raw_dir / filename
    if not source.exists():
        console.print("[red]Source not found:[/red] %s" % source)
        raise typer.Exit(code=2)
    out_path = settings.stitched_dir / ("%s_gpano.jpg" % source.stem)
    res = inject_photo_gpano_metadata(source, out_path)
    if not res.ok:
        console.print("[red]tag-photo failed:[/red] %s" % res.details)
        raise typer.Exit(code=1)
    console.print("[green]tagged 360 photo:[/green] %s (%s)" % (out_path, res.details))
    return {"ok": True, "output": str(out_path), "details": res.details}


@app.command("deploy-sd")
def deploy_sd(
    dest: str = typer.Argument(..., help="Target folder on the camera microSD card"),
):
    """Copy the zero dependency web remote onto the camera microSD card."""
    package_root = Path(__file__).resolve().parent
    source_dir = package_root.parent.parent / "sd_web_remote"
    if not source_dir.exists():
        console.print("[red]sd_web_remote not found next to the package[/red]")
        raise typer.Exit(code=2)
    target = Path(dest)
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for item in sorted(source_dir.iterdir()):
        if item.is_file():
            shutil.copy2(item, target / item.name)
            copied.append(item.name)
    console.print("[green]deployed %s file(s) to[/green] %s" % (len(copied), target))
    return {"copied": copied, "dest": str(target)}


@app.command()
def studio(
    host: str = typer.Option("", help="Override the bind host"),
    port: int = typer.Option(0, help="Override the bind port"),
):
    """Start the Web Studio control plane."""
    import uvicorn

    settings = get_settings()
    settings.ensure_dirs()
    bind_host = host or settings.host
    bind_port = port or settings.port
    console.print("[green]Web Studio:[/green] http://%s:%s" % (bind_host, bind_port))
    uvicorn.run(
        "r105_revive.web.app:app",
        host=bind_host,
        port=bind_port,
        log_level="info",
    )


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
