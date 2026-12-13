"""Calibration profile: the geometry used for stitching and reframing."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_PROFILE_NAME = "default.json"


class CropRect(BaseModel):
    """A crop rectangle in pixels applied to one eye before stitching."""

    w: int = Field(gt=0)
    h: int = Field(gt=0)
    x: int = Field(default=0, ge=0)
    y: int = Field(default=0, ge=0)


class CalibrationProfile(BaseModel):
    """Everything the stitcher and the reframe filter need to know."""

    layout: str = "dual_fisheye"
    ih_fov: float = 194.0
    iv_fov: float = 194.0
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    interp: str = "cube"
    stitch_mode: str = "feathered"
    blend_deg: float = 14.0
    output_width: int = 2560
    output_height: int = 1280
    left_crop: CropRect | None = None
    right_crop: CropRect | None = None
    exposure_balance: float = 0.0
    audio_mode: str = "copy"
    preview_timestamp_sec: float = 0.0
    prefer_hevc: bool = False

    def has_crop(self):
        return self.left_crop is not None or self.right_crop is not None

    def needs_exposure(self):
        return abs(self.exposure_balance) > 1e-4


def default_profile():
    return CalibrationProfile()


def profile_path(calibration_dir):
    return Path(calibration_dir) / DEFAULT_PROFILE_NAME


def load_profile(calibration_dir):
    """Load the stored profile, falling back to the default one."""
    path = profile_path(calibration_dir)
    if not path.exists():
        return default_profile()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_profile()
    try:
        return CalibrationProfile.model_validate(payload)
    except Exception:
        return default_profile()


def save_profile(calibration_dir, profile):
    """Persist a profile as JSON inside the calibration folder."""
    path = profile_path(calibration_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = profile.model_dump() if hasattr(profile, "model_dump") else dict(profile)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
