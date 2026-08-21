import logging

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, CONF_HOST, CONF_PORT

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    @callback
    def _handle_update():
        new_entities = []
        cameras = (coordinator.data or {}).get("cameras", [])
        stream_urls = (coordinator.data or {}).get("stream_urls", {})
        for cam_data in cameras:
            cfg = cam_data["config"]
            cam_id = cfg["id"]

            if cam_id not in known:
                known.add(cam_id)
                new_entities.append(PyNVRCamera(coordinator, entry, cfg, sub=False))

            # has_sub mirrors pynvr's own check (sub_stream_profile OR cached
            # sub_stream_rtsp — see has_sub in router_stream.py) rather than the
            # profile token alone, which can be blank even for a perfectly
            # playable sub stream (dialog save before a fresh ONVIF probe).
            has_sub = stream_urls.get(cam_id, {}).get("has_sub", False)
            if has_sub and f"{cam_id}_sub" not in known:
                known.add(f"{cam_id}_sub")
                new_entities.append(PyNVRCamera(coordinator, entry, cfg, sub=True))

        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_handle_update))
    _handle_update()


class PyNVRCamera(CoordinatorEntity, Camera):
    _attr_supported_features = CameraEntityFeature.STREAM
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, cam_cfg: dict, sub: bool) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        Camera.__init__(self)
        self._cam_cfg = cam_cfg
        self._sub = sub
        self._entry = entry

        cam_id = cam_cfg["id"]
        self._stream_id = f"{cam_id}_sub" if sub else cam_id
        self._attr_unique_id = f"pynvr_{self._stream_id}"
        # _attr_has_entity_name = True means a bare None here would make the
        # main-stream entity's friendly name just the device/camera name
        # (e.g. "Backyard") with no way to tell it apart from the device
        # itself in the entity picker — give it an explicit label like the
        # sub stream gets, so it reads "Backyard Main Stream".
        self._attr_name = "Sub Stream" if sub else "Main Stream"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cam_id)},
            name=cam_cfg["name"],
            manufacturer="pyNVR",
            model=cam_cfg.get("connection_type", "onvif").upper(),
        )

    @property
    def _pynvr_url(self) -> str:
        d = self._entry.data
        return f"http://{d[CONF_HOST]}:{d[CONF_PORT]}"

    @property
    def available(self) -> bool:
        cameras = (self.coordinator.data or {}).get("cameras", [])
        for cam_data in cameras:
            if cam_data["config"]["id"] == self._cam_cfg["id"]:
                return cam_data.get("status", {}).get("online", False)
        return False

    @property
    def _urls(self) -> dict:
        return (self.coordinator.data or {}).get("stream_urls", {}).get(self._cam_cfg["id"], {})

    async def stream_source(self) -> str | None:
        suffix = "_sub" if self._sub else ""
        return self._urls.get(f"rtsp{suffix}")

    @property
    def extra_state_attributes(self) -> dict:
        """Same webrtc/hls/rtsp links the pyNVR web UI itself uses (see
        /api/stream/{id}/urls) — handy for dashboards/automations that want
        to embed the stream directly instead of going through HA's camera
        proxy."""
        suffix = "_sub" if self._sub else ""
        urls = self._urls
        return {
            "webrtc_url": urls.get(f"webrtc{suffix}"),
            "hls_url": urls.get(f"hls{suffix}"),
            "rtsp_url": urls.get(f"rtsp{suffix}"),
        }

    async def async_camera_image(self, width=None, height=None) -> bytes | None:
        session = async_get_clientsession(self.hass)
        try:
            resp = await session.get(
                f"{self._pynvr_url}/api/cameras/{self._cam_cfg['id']}/snapshot",
                timeout=5,
            )
            if resp.status == 200:
                return await resp.read()
        except Exception as err:
            _LOGGER.debug("Snapshot error %s: %s", self._stream_id, err)
        return None
