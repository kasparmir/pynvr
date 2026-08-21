import pytest

from pynvr.models import CameraConfig
from pynvr.streaming import go2rtc as go2rtc_module
from pynvr.streaming.go2rtc import Go2RTCManager


def _onvif_camera(**overrides) -> CameraConfig:
    defaults = dict(
        id="cam-1", name="Test cam", connection_type="onvif",
        host="192.0.2.10", username="user", password="pass",
    )
    defaults.update(overrides)
    return CameraConfig(**defaults)


class FakeONVIFClient:
    """Stand-in for ONVIFClient; instantiated the same way, records init args."""

    profiles: list[dict] = []
    raise_on_connect = False

    def __init__(self, host, port, username, password):
        self.host, self.port, self.username, self.password = host, port, username, password

    async def connect(self):
        if self.raise_on_connect:
            raise ConnectionError("camera unreachable")

    async def get_profiles(self):
        return self.profiles


@pytest.fixture
def manager():
    return Go2RTCManager()


async def test_rtsp_camera_uses_configured_url_directly(manager):
    cam = CameraConfig(id="cam-1", name="Cam", connection_type="rtsp",
                        host="192.0.2.10", rtsp_url="rtsp://192.0.2.10/stream1")
    cfg = await manager._build_go2rtc_config([cam])
    assert cfg["streams"]["cam-1"] == "rtsp://192.0.2.10/stream1"


async def test_onvif_camera_resolves_via_live_onvif_call(manager, monkeypatch):
    FakeONVIFClient.profiles = [
        {"token": "main", "name": "Main", "rtsp_url": "rtsp://user:pass@192.0.2.10/ch0"},
        {"token": "sub", "name": "Sub", "rtsp_url": "rtsp://user:pass@192.0.2.10/ch1"},
    ]
    FakeONVIFClient.raise_on_connect = False
    monkeypatch.setattr(go2rtc_module, "ONVIFClient", FakeONVIFClient)

    cam = _onvif_camera(main_stream_profile="main", sub_stream_profile="sub")
    cfg = await manager._build_go2rtc_config([cam])

    assert cfg["streams"]["cam-1"] == "rtsp://user:pass@192.0.2.10/ch0"
    assert cfg["streams"]["cam-1_sub"] == "rtsp://user:pass@192.0.2.10/ch1"


async def test_blank_sub_profile_falls_back_to_cached_sub_rtsp_even_on_live_success(manager, monkeypatch):
    """Regression: a camera can end up with sub_stream_profile blank (a dialog
    save before a fresh ONVIF profile probe loaded — see onvif_dialog.js) even
    though sub_stream_rtsp is still cached and perfectly playable. A live
    ONVIF resolution succeeding for the main stream shouldn't silently drop
    a working sub stream just because the profile token can't be matched."""
    FakeONVIFClient.profiles = [
        {"token": "main", "name": "Main", "rtsp_url": "rtsp://user:pass@192.0.2.10/ch0"},
    ]
    FakeONVIFClient.raise_on_connect = False
    monkeypatch.setattr(go2rtc_module, "ONVIFClient", FakeONVIFClient)

    cam = _onvif_camera(main_stream_profile="main", sub_stream_profile="",
                         sub_stream_rtsp="rtsp://cached/ch1")
    cfg = await manager._build_go2rtc_config([cam])

    assert cfg["streams"]["cam-1"] == "rtsp://user:pass@192.0.2.10/ch0"
    assert cfg["streams"]["cam-1_sub"] == "rtsp://cached/ch1"


async def test_onvif_failure_falls_back_to_cached_rtsp_url(manager, monkeypatch):
    FakeONVIFClient.raise_on_connect = True
    monkeypatch.setattr(go2rtc_module, "ONVIFClient", FakeONVIFClient)

    cam = _onvif_camera(main_stream_rtsp="rtsp://cached/ch0", sub_stream_rtsp="rtsp://cached/ch1")
    cfg = await manager._build_go2rtc_config([cam])

    assert cfg["streams"]["cam-1"] == "rtsp://cached/ch0"
    assert cfg["streams"]["cam-1_sub"] == "rtsp://cached/ch1"


async def test_onvif_failure_with_no_cached_url_skips_camera(manager, monkeypatch):
    FakeONVIFClient.raise_on_connect = True
    monkeypatch.setattr(go2rtc_module, "ONVIFClient", FakeONVIFClient)

    cam = _onvif_camera()  # no main_stream_rtsp cached
    cfg = await manager._build_go2rtc_config([cam])

    assert cfg["streams"] == {}


async def test_never_emits_onvif_scheme_to_go2rtc(manager, monkeypatch):
    """The whole point of the fix: go2rtc must never see an onvif:// URL,
    since resolving it internally is what crashes go2rtc under Android's
    seccomp filter (see KNOWN_GOOD_VERSION in go2rtc.py)."""
    FakeONVIFClient.raise_on_connect = True
    monkeypatch.setattr(go2rtc_module, "ONVIFClient", FakeONVIFClient)

    cam = _onvif_camera(main_stream_rtsp="rtsp://cached/ch0")
    cfg = await manager._build_go2rtc_config([cam])

    assert all(not url.startswith("onvif://") for url in cfg["streams"].values())
