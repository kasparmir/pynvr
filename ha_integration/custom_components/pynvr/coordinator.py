import asyncio
import logging
from datetime import timedelta

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)


class PyNVRCoordinator(DataUpdateCoordinator):
    go2rtc_api_url: str = ""
    go2rtc_rtsp_url: str = ""

    def __init__(self, hass, host: str, port: int) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=UPDATE_INTERVAL),
        )
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}"

    async def _async_update_data(self) -> dict:
        session = async_get_clientsession(self.hass)
        try:
            cameras_resp, settings_resp, motion_resp = await asyncio.gather(
                session.get(f"{self.base_url}/api/cameras", timeout=10),
                session.get(f"{self.base_url}/api/settings", timeout=10),
                session.get(f"{self.base_url}/api/stream/motion", timeout=5),
            )
            cameras_resp.raise_for_status()
            cameras: list[dict] = await cameras_resp.json()

            if settings_resp.status == 200:
                settings = await settings_resp.json()
                go2rtc = settings.get("go2rtc", {})
                self.go2rtc_api_url = f"http://{self.host}:{go2rtc.get('api_port', 1984)}"
                self.go2rtc_rtsp_url = f"rtsp://{self.host}:{go2rtc.get('rtsp_port', 8554)}"

            motion: dict = {}
            if motion_resp.status == 200:
                motion = await motion_resp.json()

            # Per-camera stream URLs (webrtc/hls/rtsp, main + sub) straight from
            # pynvr's own /api/stream/{id}/urls — same links the web UI uses, and
            # correctly resolved even if pynvr sits behind a reverse proxy (rtsp
            # always comes back as pynvr's real LAN IP; see router_stream.py).
            stream_urls: dict = {}
            if cameras:
                url_resps = await asyncio.gather(
                    *[
                        session.get(f"{self.base_url}/api/stream/{c['config']['id']}/urls", timeout=5)
                        for c in cameras
                    ],
                    return_exceptions=True,
                )
                for cam_data, resp in zip(cameras, url_resps):
                    cam_id = cam_data["config"]["id"]
                    if isinstance(resp, Exception):
                        _LOGGER.debug("Stream URLs fetch failed %s: %s", cam_id[:8], resp)
                        continue
                    try:
                        if resp.status == 200:
                            stream_urls[cam_id] = await resp.json()
                    except Exception as e:
                        _LOGGER.debug("Stream URLs parse failed %s: %s", cam_id[:8], e)

            # Thingino state – paralelně pro všechny Thingino kamery
            thingino_cams = [c for c in cameras if c["config"].get("thingino")]
            thingino: dict = {}
            thingino_gpio: dict = {}
            if thingino_cams:
                th_resps = await asyncio.gather(
                    *[
                        session.get(
                            f"{self.base_url}/api/cameras/{c['config']['id']}/thingino/state",
                            timeout=5,
                        )
                        for c in thingino_cams
                    ],
                    return_exceptions=True,
                )
                for cam_data, resp in zip(thingino_cams, th_resps):
                    cam_id = cam_data["config"]["id"]
                    if isinstance(resp, Exception):
                        _LOGGER.debug("Thingino state fetch failed %s: %s", cam_id[:8], resp)
                        continue
                    try:
                        if resp.status == 200:
                            data = await resp.json()
                            # _gpio_pins is derived server-side and tells us which pins exist
                            thingino_gpio[cam_id] = data.pop("_gpio_pins", {})
                            thingino[cam_id] = data
                    except Exception as e:
                        _LOGGER.debug("Thingino state parse failed %s: %s", cam_id[:8], e)

            return {
                "cameras": cameras,
                "motion": motion,
                "stream_urls": stream_urls,
                "thingino": thingino,
                "thingino_gpio": thingino_gpio,
            }
        except Exception as err:
            raise UpdateFailed(f"pyNVR API error: {err}") from err
