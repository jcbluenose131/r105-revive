"""Zero-dependency optional TCP JSON-Lines VRAM lock client (Fail-Open)."""

from __future__ import annotations

import json
import logging
import socket

logger = logging.getLogger(__name__)


class OptionalVramLock:
    """Acquire an external VRAM arbitration lock when one is configured.

    The lock only matters when the selected encoder consumes NVIDIA VRAM
    (an nvenc codec). Every failure path degrades to Fail-Open so a missing
    or busy lock server never blocks a render.
    """

    def __init__(
        self,
        addr,
        device="gpu0",
        client_name="r105-revive",
        enabled=True,
        acquire_timeout_s=120,
    ):
        self.addr = (addr or "").strip()
        self.device = device
        self.client_name = client_name
        self.enabled = enabled and bool(self.addr)
        self.acquire_timeout_s = acquire_timeout_s
        self._sock = None
        self.acquired = False

    def __enter__(self):
        if not self.enabled:
            return self
        try:
            host, port_str = self.addr.rsplit(":", 1)
            port = int(port_str)
            sock = socket.create_connection((host, port), timeout=1.5)
            sock.settimeout(float(self.acquire_timeout_s + 5))
            req = {
                "action": "acquire",
                "client": self.client_name,
                "device": self.device,
                "timeout": self.acquire_timeout_s,
                "priority": "foreground",
            }
            sock.sendall((json.dumps(req) + "\n").encode("utf-8"))
            line = sock.makefile("r", encoding="utf-8").readline()
            resp = json.loads(line) if line else {}
            if resp.get("status") in {"acquired", "ok"} or resp.get("token") is not None:
                self._sock = sock
                self.acquired = True
            else:
                logger.warning("VRAM lock denied or unexpected response: %s (Fail-Open)", resp)
                sock.close()
        except Exception as exc:
            logger.warning(
                "VRAM lock unavailable at %s (%s); continuing Fail-Open.", self.addr, exc
            )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
            self.acquired = False
