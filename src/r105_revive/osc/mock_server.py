'''Mock implementation of the OSC HTTP interface exposed by the LG 360 CAM.

The camera answers a small set of HTTP endpoints that the SD card web remote
talks to. This module reproduces that contract locally so the remote can be
developed and regression tested without the camera being present.

Run it with:

    python -m r105_revive.osc.mock_server --port 18951
'''

from __future__ import annotations

import time
import uuid

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

OSC_API = [
    "camera.startSession",
    "camera.setOptions",
    "camera.takePicture",
    "camera.startCapture",
    "camera.stopCapture",
    "camera.listFiles",
    "camera.listImages",
    "camera.getStorageInformation",
    "camera.getDeviceInformation",
]

MAX_RECORDING_SECONDS = 19 * 60 + 15


class Command(BaseModel):
    """One OSC command request."""

    name: str
    parameters: dict = Field(default_factory=dict)


class MockCameraState:
    """Mutable state of the emulated camera."""

    def __init__(self):
        self.session_id = ""
        self.recording = False
        self.battery_level = 0.87
        self.options = {}
        self.shots = []
        self.files = [
            {"name": "sample_photo.jpg", "size": 2972597, "type": "image"},
            {"name": "sample_dual_fisheye.mp4", "size": 148237184, "type": "video"},
        ]
        self.fingerprint = "mock-fingerprint-0001"
        self.started_at = 0.0

    def reset(self):
        self.__init__()


app = FastAPI(title="LG 360 CAM OSC mock server", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
STATE = MockCameraState()


@app.get("/osc/info")
def osc_info():
    """Advertise the available API list, exactly like the camera does."""
    return {
        "api": list(OSC_API),
        "model": "LG-R105",
        "firmware": "mock-1.0.0",
        "mock": True,
    }


@app.post("/osc/commands/execute")
def osc_execute(command: Command):
    """Execute one OSC command and return the results envelope."""
    name = command.name
    params = command.parameters or {}

    if name == "camera.startSession":
        STATE.session_id = uuid.uuid4().hex[:16]
        return {"results": {"sessionId": STATE.session_id}, "state": _state_payload()}

    if name == "camera.setOptions":
        # The camera wraps the settings in an "options" envelope.
        options = params.get("options")
        if not isinstance(options, dict):
            options = params
        STATE.options.update(options)
        return {"results": {"ok": True}, "state": _state_payload()}

    if name == "camera.takePicture":
        shot = {
            "name": "mock_%d.jpg" % int(time.time() * 1000),
            "size": 1024,
            "type": "image",
        }
        STATE.shots.append(shot)
        return {"results": {"ok": True, "file": shot}, "state": _state_payload()}

    if name == "camera.startCapture":
        STATE.recording = True
        STATE.started_at = time.time()
        return {"results": {"ok": True}, "state": _state_payload()}

    if name == "camera.stopCapture":
        STATE.recording = False
        STATE.started_at = 0.0
        return {"results": {"ok": True}, "state": _state_payload()}

    if name == "camera.listFiles":
        return {"results": {"files": STATE.files}, "state": _state_payload()}

    if name == "camera.listImages":
        images = [f for f in STATE.files if f["type"] == "image"]
        return {"results": {"files": images}, "state": _state_payload()}

    if name == "camera.getStorageInformation":
        return {
            "results": {"free": 29012345678, "total": 32212254720, "used": 31999090542},
            "state": _state_payload(),
        }

    if name == "camera.getDeviceInformation":
        return {
            "results": {"model": "LG-R105", "serial": "mock", "firmware": "mock-1.0.0"},
            "state": _state_payload(),
        }

    return {"results": {"ok": False, "error": "UNKNOWN_COMMAND"}, "state": _state_payload()}


@app.post("/osc/state")
def osc_state():
    """Return the current camera state (battery, recording, fingerprint)."""
    return {"state": _state_payload()}


@app.get("/osc/state")
def osc_state_get():
    return {"state": _state_payload()}


def _state_payload():
    elapsed = 0.0
    if STATE.recording and STATE.started_at:
        elapsed = time.time() - STATE.started_at
    return {
        "batteryLevel": STATE.battery_level,
        "recording": STATE.recording,
        "recordingElapsedSec": round(elapsed, 2),
        "sessionId": STATE.session_id,
        "options": STATE.options,
        "fingerprint": STATE.fingerprint,
        "storage": {"free": 29012345678, "total": 32212254720},
    }


def main():
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="LG 360 CAM OSC mock server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18951)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":  # pragma: no cover
    main()
