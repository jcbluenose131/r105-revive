'''Tests for the mocked OSC interface of the LG 360 CAM.'''

from fastapi.testclient import TestClient

from r105_revive.osc.mock_server import app


def make_client():
    return TestClient(app)


def test_osc_info_advertises_the_camera_api():
    client = make_client()
    response = client.get("/osc/info")
    assert response.status_code == 200
    payload = response.json()
    assert "camera.startSession" in payload["api"]
    assert "camera.setOptions" in payload["api"]
    assert "camera.takePicture" in payload["api"]
    assert "camera.startCapture" in payload["api"]
    assert "camera.stopCapture" in payload["api"]


def test_start_session_returns_a_session_id():
    client = make_client()
    response = client.post(
        "/osc/commands/execute", json={"name": "camera.startSession", "parameters": {}}
    )
    assert response.status_code == 200
    results = response.json()["results"]
    assert results["sessionId"]


def test_set_options_stores_the_clock_and_capture_mode():
    client = make_client()
    client.post(
        "/osc/commands/execute",
        json={
            "name": "camera.setOptions",
            "parameters": {"options": {"dateTimeZone": "2026:12:13 10:00:00+08:00"}},
        },
    )
    client.post(
        "/osc/commands/execute",
        json={"name": "camera.setOptions", "parameters": {"options": {"captureMode": "video"}}},
    )
    state = client.post("/osc/state", json={}).json()["state"]
    assert state["options"]["dateTimeZone"] == "2026:12:13 10:00:00+08:00"
    assert state["options"]["captureMode"] == "video"


def test_take_picture_returns_a_file():
    client = make_client()
    response = client.post(
        "/osc/commands/execute", json={"name": "camera.takePicture", "parameters": {}}
    )
    results = response.json()["results"]
    assert results["ok"] is True
    assert results["file"]["name"].endswith(".jpg")


def test_capture_toggles_the_recording_state():
    client = make_client()
    client.post(
        "/osc/commands/execute", json={"name": "camera.startCapture", "parameters": {}}
    )
    state = client.post("/osc/state", json={}).json()["state"]
    assert state["recording"] is True

    client.post(
        "/osc/commands/execute", json={"name": "camera.stopCapture", "parameters": {}}
    )
    state = client.post("/osc/state", json={}).json()["state"]
    assert state["recording"] is False


def test_state_exposes_battery_and_fingerprint():
    client = make_client()
    payload = client.post("/osc/state", json={}).json()
    state = payload["state"]
    assert 0.0 <= state["batteryLevel"] <= 1.0
    assert state["fingerprint"]


def test_list_files_and_list_images_differ():
    client = make_client()
    files = client.post(
        "/osc/commands/execute", json={"name": "camera.listFiles", "parameters": {}}
    ).json()["results"]["files"]
    images = client.post(
        "/osc/commands/execute", json={"name": "camera.listImages", "parameters": {}}
    ).json()["results"]["files"]
    assert len(files) > len(images)
    assert all(item["type"] == "image" for item in images)


def test_unknown_command_is_reported():
    client = make_client()
    results = client.post(
        "/osc/commands/execute", json={"name": "camera.nope", "parameters": {}}
    ).json()["results"]
    assert results["ok"] is False
    assert results["error"] == "UNKNOWN_COMMAND"


def test_storage_information_is_available():
    client = make_client()
    results = client.post(
        "/osc/commands/execute",
        json={"name": "camera.getStorageInformation", "parameters": {}},
    ).json()["results"]
    assert results["total"] > results["free"]
