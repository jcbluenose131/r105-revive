from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


def subprocess_kwargs() -> dict:
    """Return platform-specific subprocess kwargs that suppress console windows on Windows."""
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def bundle_root() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent.parent


def app_dir() -> Path:
    """Return directory containing the executable (when frozen) or project root."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def web_static_dir() -> Path:
    if is_frozen():
        return bundle_root() / "r105_revive" / "web" / "static"
    return Path(__file__).resolve().parent / "web" / "static"


def sd_remote_dir() -> Path:
    if is_frozen():
        return bundle_root() / "sd_web_remote"
    return Path(__file__).resolve().parent.parent.parent / "sd_web_remote"


def resolve_tool_bin(tool_name: str) -> str:
    """Prefer sibling ./ffmpeg/bin or ./ffmpeg executable in portable package, then PATH."""
    exe_names = [f"{tool_name}.exe", tool_name] if sys.platform == "win32" else [tool_name]
    base = app_dir()
    for sub in (base, base / "ffmpeg", base / "ffmpeg" / "bin", base / "bin"):
        for name in exe_names:
            candidate = sub / name
            if candidate.is_file():
                return str(candidate)
    found = shutil.which(tool_name)
    return found or tool_name
