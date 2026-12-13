"""Append-only JSON manifest describing what has been ingested."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Manifest:
    """Track ingested assets so re-runs can be diffed and de-duplicated."""

    path: Path
    entries: list = field(default_factory=list)

    @classmethod
    def load(cls, path):
        path = Path(path)
        if not path.exists():
            return cls(path=path, entries=[])
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return cls(path=path, entries=[])
        entries = payload.get("entries") if isinstance(payload, dict) else payload
        return cls(path=path, entries=list(entries or []))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "entries": self.entries,
        }
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def known_names(self):
        return {str(entry.get("name", "")) for entry in self.entries}

    def record(self, name, size, source, status="pulled"):
        self.entries.append(
            {
                "name": name,
                "size": size,
                "source": source,
                "status": status,
                "ingested_at": datetime.now(timezone.utc).isoformat(),
            }
        )


def load_manifest(path):
    return Manifest.load(path)
