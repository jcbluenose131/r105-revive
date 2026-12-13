"""Ingest adapters: Windows MTP (Shell COM) and plain folder copies."""

from .folder import pull_from_folder
from .manifest import Manifest, load_manifest
from .mtp_windows import MtpError, list_mtp_items, pull_from_mtp

__all__ = [
    "Manifest",
    "MtpError",
    "list_mtp_items",
    "load_manifest",
    "pull_from_folder",
    "pull_from_mtp",
]
