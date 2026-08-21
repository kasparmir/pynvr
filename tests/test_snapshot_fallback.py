import pytest

from pynvr.api import router_cameras
from pynvr.models import CameraConfig


def _onvif_camera(**overrides) -> CameraConfig:
    defaults = dict(
        id="cam-1", name="Test cam", connection_type="onvif",
        host="192.0.2.10", onvif_port=8000, username="user", password="pass",
        main_stream_rtsp="rtsp://user:pass@192.0.2.10/ch0",
    )
    defaults.update(overrides)
    return CameraConfig(**defaults)


class FakeThinginoClient:
    result: bytes | None = None

    def __init__(self, *a, **kw):
        pass

    async def get_snapshot(self):
        return self.result


class FakeONVIFClient:
    snapshot_url: str | None = None
    raise_on_connect = False
    fetch_status_code = 200

    def __init__(self, *a, **kw):
        pass

    async def connect(self):
        if self.raise_on_connect:
            raise ConnectionError("camera unreachable")

    async def get_snapshot_url(self):
        return self.snapshot_url


class FakeHTTPResponse:
    def __init__(self, status_code, content=b""):
        self.status_code = status_code
        self.content = content


class FakeAsyncHTTPClient:
    """Stand-in for httpx.AsyncClient used to fetch the ONVIF snapshot URL."""

    status_code = 200

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **kw):
        return FakeHTTPResponse(self.status_code, b"onvif-jpeg-bytes")


@pytest.fixture(autouse=True)
def _patch_clients(monkeypatch):
    FakeThinginoClient.result = None
    FakeONVIFClient.snapshot_url = None
    FakeONVIFClient.raise_on_connect = False
    FakeAsyncHTTPClient.status_code = 200
    monkeypatch.setattr(router_cameras, "ThinginoClient", FakeThinginoClient)
    monkeypatch.setattr(router_cameras, "ONVIFClient", FakeONVIFClient)
    monkeypatch.setattr(router_cameras.httpx, "AsyncClient", FakeAsyncHTTPClient)


@pytest.fixture
def registered_camera(monkeypatch):
    online_calls = []

    def _register(cam):
        async def _fake_get(camera_id):
            return cam if camera_id == cam.id else None

        monkeypatch.setattr(router_cameras.registry, "get", _fake_get)
        monkeypatch.setattr(router_cameras.registry, "set_online",
                             lambda cid, online: online_calls.append((cid, online)))
        return online_calls

    return _register


async def test_thingino_fast_path_used_when_available(registered_camera):
    FakeThinginoClient.result = b"thingino-jpeg-bytes"
    calls = registered_camera(_onvif_camera())

    resp = await router_cameras.get_snapshot("cam-1")

    assert resp.body == b"thingino-jpeg-bytes"
    assert calls == [("cam-1", True)]


async def test_falls_back_to_onvif_snapshot_uri_when_thingino_unavailable(registered_camera):
    FakeThinginoClient.result = None
    FakeONVIFClient.snapshot_url = "http://192.0.2.10:8000/snapshot"
    calls = registered_camera(_onvif_camera())

    resp = await router_cameras.get_snapshot("cam-1")

    assert resp.body == b"onvif-jpeg-bytes"
    assert calls == [("cam-1", True)]


async def test_falls_back_to_rtsp_frame_grab_when_onvif_snapshot_broken(registered_camera, monkeypatch):
    """Reproduces the real-world bug: GetSnapshotUri succeeds but the URL it
    returns just drops the connection (buggy camera firmware). We already
    know the camera's RTSP URL (resolved once via ONVIF), so grab a frame
    from that instead of reporting the camera offline."""
    FakeThinginoClient.result = None
    FakeONVIFClient.snapshot_url = "http://192.0.2.10:8000/snapshot"
    FakeAsyncHTTPClient.status_code = 502  # camera's snapshot endpoint is broken
    calls = registered_camera(_onvif_camera())

    class FakeProcess:
        returncode = 0

        async def communicate(self):
            return b"rtsp-frame-bytes", b""

    async def _fake_exec(*cmd, **kwargs):
        assert "rtsp://user:pass@192.0.2.10/ch0" in cmd
        return FakeProcess()

    monkeypatch.setattr(router_cameras.asyncio, "create_subprocess_exec", _fake_exec)

    resp = await router_cameras.get_snapshot("cam-1")

    assert resp.body == b"rtsp-frame-bytes"
    assert calls == [("cam-1", True)]


async def test_reports_offline_when_every_fallback_fails(registered_camera, monkeypatch):
    FakeThinginoClient.result = None
    FakeONVIFClient.raise_on_connect = True
    calls = registered_camera(_onvif_camera(main_stream_rtsp=""))  # no cached RTSP URL either

    with pytest.raises(Exception) as exc_info:
        await router_cameras.get_snapshot("cam-1")

    assert "503" in str(exc_info.value) or getattr(exc_info.value, "status_code", None) == 503
    assert calls == [("cam-1", False)]
