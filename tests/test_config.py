'''Tests for the settings object and the repository hygiene rules.'''

from pathlib import Path

from r105_revive.config import Settings

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_defaults_are_portable():
    settings = Settings(_env_file=None)
    assert settings.media_root == Path.home() / "R105_Media"
    assert settings.host == "127.0.0.1"
    assert settings.port == 18950
    # The binaries are resolved through paths.resolve_tool_bin(): either the
    # bare tool name (nothing found) or an absolute path that really exists.
    assert Path(settings.ffmpeg_bin).name.lower() in {"ffmpeg", "ffmpeg.exe"}
    assert Path(settings.ffprobe_bin).name.lower() in {"ffprobe", "ffprobe.exe"}
    assert settings.ffmpeg_bin == "ffmpeg" or Path(settings.ffmpeg_bin).is_file()
    assert settings.ffprobe_bin == "ffprobe" or Path(settings.ffprobe_bin).is_file()


def test_environment_variables_override(monkeypatch):
    monkeypatch.setenv("R105_PORT", "19999")
    monkeypatch.setenv("R105_HOST", "0.0.0.0")
    settings = Settings(_env_file=None)
    assert settings.port == 19999
    assert settings.host == "0.0.0.0"


def test_ensure_dirs_creates_every_bucket(tmp_path):
    settings = Settings(_env_file=None, media_root=tmp_path / "media")
    settings.ensure_dirs()
    assert settings.raw_dir.is_dir()
    assert settings.stitched_dir.is_dir()
    assert settings.reframe_dir.is_dir()
    assert settings.calibration_dir.is_dir()


def test_derived_paths_stay_under_media_root(tmp_path):
    root = tmp_path / "media"
    settings = Settings(_env_file=None, media_root=root)
    assert settings.raw_dir.parent == root
    assert settings.stitched_dir.parent == root
    assert settings.reframe_dir.parent == root
    assert settings.calibration_dir.parent == root


def test_gitignore_keeps_the_source_package_tracked():
    """The media/ rule must not swallow src/r105_revive/media."""
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "\n/media/\n" in "\n" + gitignore.replace("\r\n", "\n")
    assert "\nmedia/\n" not in "\n" + gitignore.replace("\r\n", "\n")


def test_gitignore_protects_local_secrets():
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in gitignore.splitlines()}
    assert ".env" in lines
    assert ".checkpoint.json" in lines
    assert ".venv/" in lines
