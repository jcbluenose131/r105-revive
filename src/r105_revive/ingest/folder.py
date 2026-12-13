"""Plain-folder ingest with content-size based idempotent de-duplication."""

from __future__ import annotations

import shutil
from pathlib import Path

MEDIA_SUFFIXES = {".mp4", ".jpg", ".jpeg"}


def _iter_media(source_dir):
    for path in sorted(source_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES:
            yield path


def pull_from_folder(source_dir, dest_dir, copy_files=True):
    """Copy media files from source_dir into dest_dir.

    Files whose destination already exists with an identical byte size are skipped,
    which keeps repeated pulls idempotent and cheap.
    """
    source_dir = Path(source_dir)
    dest_dir = Path(dest_dir)
    if not source_dir.exists():
        raise FileNotFoundError("Source directory not found: %s" % source_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    pulled = 0
    skipped = 0
    items = []
    for src in _iter_media(source_dir):
        target = dest_dir / src.name
        src_size = src.stat().st_size
        if target.exists():
            if target.stat().st_size == src_size:
                skipped += 1
                items.append({"name": src.name, "status": "skipped", "size": src_size})
                continue
            target.unlink()
        if copy_files:
            shutil.copy2(src, target)
        else:
            shutil.move(str(src), str(target))
        pulled += 1
        items.append({"name": src.name, "status": "pulled", "size": src_size})

    return {
        "ok": True,
        "device": str(source_dir),
        "pulled": pulled,
        "skipped": skipped,
        "items": items,
    }
