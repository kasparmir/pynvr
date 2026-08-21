import logging

from homeassistant.components.image import ImageEntity
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, CONF_HOST, CONF_PORT

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    @callback
    def _handle_update():
        new_entities = []
        cameras = (coordinator.data or {}).get("cameras", [])
        for cam_data in cameras:
            cfg = cam_data["config"]
            cam_id = cfg["id"]
            if cam_id not in known:
                known.add(cam_id)
                new_entities.append(PyNVRSnapshotImage(hass, coordinator, entry, cfg))

        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_handle_update))
    _handle_update()


class PyNVRSnapshotImage(CoordinatorEntity, ImageEntity):
    """Latest still snapshot, as a standalone entity separate from the
    streaming Camera entity — cheaper for dashboards/notifications that just
    want the current frame without starting a live stream."""

    _attr_has_entity_name = True
    _attr_name = "Snapshot"

    def __init__(self, hass, coordinator, entry, cam_cfg: dict) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        ImageEntity.__init__(self, hass)
        self._cam_cfg = cam_cfg
        self._entry = entry
        cam_id = cam_cfg["id"]
        self._attr_unique_id = f"pynvr_{cam_id}_snapshot"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cam_id)},
            name=cam_cfg["name"],
            manufacturer="pyNVR",
            model=cam_cfg.get("connection_type", "onvif").upper(),
        )
        self._attr_image_last_updated = dt_util.utcnow()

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

    @callback
    def _handle_coordinator_update(self) -> None:
        # Bump "last updated" on every coordinator refresh so HA's frontend
        # knows to re-fetch the image at the same cadence as the rest of the
        # integration's data (UPDATE_INTERVAL), via a fresh cache-busted URL.
        self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.get(f"{self._pynvr_url}/api/cameras/{cam_id}/snapshot", timeout=10)
            if resp.status == 200:
                return await resp.read()
        except Exception as err:
            _LOGGER.debug("Snapshot error %s: %s", cam_id[:8], err)
        return None
