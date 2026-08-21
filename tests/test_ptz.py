"""Regression coverage for the PTZ connection-caching fix.

Previously every move/stop/preset/home call rebuilt an ONVIFClient from
scratch — measured live at >20s for a single move and ~16s for a stop,
because a joystick press/release is two separate HTTP requests each paying
the full reconnect cost. router_ptz.py now caches the connected client per
camera across requests; these tests pin that behavior down."""

import pytest
from fastapi import HTTPException

from pynvr.api import router_ptz
from pynvr.api.router_ptz import _clients, _get_ptz_client, invalidate_ptz_client
from pynvr.config import get_config
from pynvr.models import CameraConfig


def _onvif_camera(**overrides) -> CameraConfig:
    defaults = dict(
        id="cam-1", name="Test cam", connection_type="onvif", ptz_control="onvif",
        host="192.0.2.10", username="user", password="pass",
    )
    defaults.update(overrides)
    cam = CameraConfig(**defaults)
    get_config().cameras.append(cam)
    return cam


class FakeONVIFClient:
    """Stand-in for ONVIFClient; records how many times a real connection
    (the expensive part) would have been made."""

    connect_calls = 0

    def __init__(self, host, port, username, password):
        self.host, self.port, self.username, self.password = host, port, username, password

    async def connect(self):
        FakeONVIFClient.connect_calls += 1


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    _clients.clear()
    FakeONVIFClient.connect_calls = 0
    monkeypatch.setattr(router_ptz, "ONVIFClient", FakeONVIFClient)
    yield
    _clients.clear()


async def test_ptz_client_reused_across_calls():
    cam = _onvif_camera()
    await _get_ptz_client(cam.id)
    await _get_ptz_client(cam.id)
    await _get_ptz_client(cam.id)

    assert FakeONVIFClient.connect_calls == 1


async def test_invalidate_forces_reconnect():
    """update_camera/delete_camera call this after host/credentials/
    ptz_control change — a stale cached client must not survive it."""
    cam = _onvif_camera(id="cam-2")
    await _get_ptz_client(cam.id)
    invalidate_ptz_client(cam.id)
    await _get_ptz_client(cam.id)

    assert FakeONVIFClient.connect_calls == 2


async def test_different_cameras_get_independent_clients():
    cam1 = _onvif_camera(id="cam-3")
    cam2 = _onvif_camera(id="cam-4")
    await _get_ptz_client(cam1.id)
    await _get_ptz_client(cam2.id)

    assert FakeONVIFClient.connect_calls == 2
    assert _clients["cam-3"] is not _clients["cam-4"]


async def test_rejects_camera_not_set_to_onvif_ptz():
    cam = _onvif_camera(id="cam-5", ptz_control="off")

    with pytest.raises(HTTPException):
        await _get_ptz_client(cam.id)


async def test_ptz_call_reconnects_once_after_a_stale_client_fails(monkeypatch):
    """A cached client can go stale (camera dropped the connection after
    being idle) — the first failure should trigger exactly one reconnect
    and retry, not surface an error for something recoverable."""
    cam = _onvif_camera(id="cam-6")

    calls = {"n": 0}

    class FlakyClient(FakeONVIFClient):
        async def ptz_stop(self):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ConnectionError("stale")

    monkeypatch.setattr(router_ptz, "ONVIFClient", FlakyClient)
    await router_ptz._ptz_call(cam.id, "ptz_stop")

    assert calls["n"] == 2  # first call failed, retry on a fresh client succeeded
    assert FlakyClient.connect_calls == 2  # original connect + the reconnect
