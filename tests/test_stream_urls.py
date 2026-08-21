"""RTSP URLs must always be a real IP, even when the web UI is reached
through a reverse proxy under a different hostname — RTSP isn't HTTP, so a
typical proxy doesn't forward it, and a client would try to connect to
whatever hostname the browser saw otherwise. See _local_ip() in
router_stream.py."""

from fastapi.testclient import TestClient

from pynvr.api import router_stream
from pynvr.config import get_config
from pynvr.main import app
from pynvr.models import CameraConfig


def _add_camera(**overrides) -> CameraConfig:
    defaults = dict(id="cam-1", name="Test cam", connection_type="rtsp",
                     host="192.0.2.10", rtsp_url="rtsp://192.0.2.10/stream1")
    defaults.update(overrides)
    cam = CameraConfig(**defaults)
    get_config().cameras.append(cam)
    return cam


def test_rtsp_url_uses_local_ip_not_proxied_host(monkeypatch, tmp_path):
    monkeypatch.setattr(router_stream, "_local_ip", lambda: "192.0.2.50")
    _add_camera()
    client = TestClient(app)

    resp = client.get("/api/stream/cam-1/urls", headers={"Host": "nvr.example.com"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["rtsp"] == "rtsp://192.0.2.50:8554/cam-1"


def test_webrtc_and_hls_still_follow_the_request_host(monkeypatch, tmp_path):
    """Unlike RTSP, these are plain HTTP — a reverse proxy forwards them fine,
    so they should keep reflecting whatever host the browser actually used."""
    monkeypatch.setattr(router_stream, "_local_ip", lambda: "192.0.2.50")
    _add_camera(id="cam-2")
    client = TestClient(app)

    resp = client.get("/api/stream/cam-2/urls", headers={"Host": "nvr.example.com"})

    data = resp.json()
    assert data["webrtc"] == "http://nvr.example.com:1984/stream.html?src=cam-2"
    assert data["hls"] == "http://nvr.example.com:1984/stream.m3u8?src=cam-2"


def test_has_sub_true_when_only_cached_rtsp_present_no_profile_token():
    """Regression: a camera can end up with sub_stream_rtsp set but
    sub_stream_profile blank (a dialog save before a fresh ONVIF profile probe
    loaded — see onvif_dialog.js) and the sub stream is still perfectly
    playable. has_sub used to check only the profile token and hid it."""
    _add_camera(id="cam-3", connection_type="onvif", sub_stream_profile="",
                sub_stream_rtsp="rtsp://192.0.2.10/ch1")
    client = TestClient(app)

    resp = client.get("/api/stream/cam-3/urls")

    assert resp.json()["has_sub"] is True


def test_has_sub_false_when_neither_profile_nor_cached_rtsp_present():
    _add_camera(id="cam-4", connection_type="onvif", sub_stream_profile="", sub_stream_rtsp="")
    client = TestClient(app)

    resp = client.get("/api/stream/cam-4/urls")

    assert resp.json()["has_sub"] is False


def test_local_ip_is_cached_across_calls(monkeypatch):
    monkeypatch.setattr(router_stream, "_local_ip_cache", None)  # auto-restored after the test
    calls = []

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def connect(self, addr):
            calls.append(addr)

        def getsockname(self):
            return ("10.0.0.5", 12345)

    monkeypatch.setattr(router_stream.socket, "socket", lambda *a, **kw: FakeSocket())

    assert router_stream._local_ip() == "10.0.0.5"
    assert router_stream._local_ip() == "10.0.0.5"
    assert len(calls) == 1  # second call used the cache, no new socket
