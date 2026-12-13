from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .paths import app_dir, is_frozen, resolve_tool_bin

PACKAGE_ROOT = Path(__file__).resolve().parent
# The .env of the checkout is used even when the CLI is started from another
# directory; a .env in the current working directory still wins. In the frozen
# portable build the .env sits next to the executable instead.
PROJECT_ENV_FILE = (
    app_dir() / ".env" if is_frozen() else PACKAGE_ROOT.parent.parent / ".env"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="R105_",
        env_file=(str(PROJECT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    media_root: Path = Path.home() / "R105_Media"
    host: str = "127.0.0.1"
    port: int = 18950
    ffmpeg_bin: str = Field(default_factory=lambda: resolve_tool_bin("ffmpeg"))
    ffprobe_bin: str = Field(default_factory=lambda: resolve_tool_bin("ffprobe"))
    vram_lock_addr: str | None = None
    gpu_device: str = "gpu0"
    encoder_override: str | None = None

    @property
    def raw_dir(self) -> Path:
        return self.media_root / "raw"

    @property
    def stitched_dir(self) -> Path:
        return self.media_root / "stitched_360"

    @property
    def reframe_dir(self) -> Path:
        return self.media_root / "reframe"

    @property
    def calibration_dir(self) -> Path:
        return self.media_root / "calibration"

    def ensure_dirs(self) -> None:
        for d in (
            self.media_root,
            self.raw_dir,
            self.stitched_dir,
            self.reframe_dir,
            self.calibration_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
