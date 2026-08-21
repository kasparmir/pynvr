import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, CONF_HOST, CONF_PORT

_LOGGER = logging.getLogger(__name__)

# CameraConfig.motion_detection / recording_mode / ptz_control are all 3-way,
# mutually exclusive choices — exactly one option applies per camera at a time.
_MOTION_OPTIONS = {
    "onvif": "ONVIF (on-device)",
    "pynvr": "Nativní (pyNVR)",
    "off": "Vypnuto",
}
_RECORDING_OPTIONS = {
    "continuous": "Kontinuální",
    "motion": "Při pohybu",
    "off": "Vypnuto",
}
_PTZ_OPTIONS = {
    "onvif": "ONVIF",
    "thingino": "Thingino (motor)",
    "off": "Vypnuto",
}


def _no_filter(cfg: dict, opts: dict) -> dict:
    return opts


def _hide_onvif_for_non_onvif(cfg: dict, opts: dict) -> dict:
    # "onvif" only makes sense for cameras with an actual ONVIF connection —
    # matches pyNVR's own RTSP-camera dialog, which omits it too.
    return {k: v for k, v in opts.items() if k != "onvif" or cfg.get("connection_type") == "onvif"}


def _hide_thingino_for_non_thingino(cfg: dict, opts: dict) -> dict:
    return {k: v for k, v in opts.items() if k != "thingino" or cfg.get("thingino")}


def _is_onvif_camera(cfg: dict) -> bool:
    return cfg.get("connection_type") == "onvif"


def _always(cfg: dict) -> bool:
    return True


# (config field, options, entity name, unique suffix, create_if(cfg), filter_options(cfg, opts))
_SELECT_DEFS = [
    ("motion_detection", _MOTION_OPTIONS, "Motion Detection", "motion_detection",
     _always, _hide_onvif_for_non_onvif),
    ("recording_mode", _RECORDING_OPTIONS, "Recording", "recording_mode",
     _always, _no_filter),
    # PTZ select only exists for ONVIF-connected cameras — pyNVR's own RTSP
    # dialog has no PTZ UI at all (ptz_control is hardcoded "off" for those).
    ("ptz_control", _PTZ_OPTIONS, "PTZ Control", "ptz_control",
     _is_onvif_camera, _hide_thingino_for_non_thingino),
]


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
            for field, options, name, suffix, create_if, filter_options in _SELECT_DEFS:
                uid = f"{cam_id}_{suffix}"
                if uid in known:
                    continue
                if not create_if(cfg):
                    continue
                known.add(uid)
                new_entities.append(
                    PyNVRSelect(coordinator, entry, cfg, field, options, name, suffix, filter_options)
                )

        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_handle_update))
    _handle_update()


class PyNVRSelect(CoordinatorEntity, SelectEntity):
    """Generic select bound to one CameraConfig field with a fixed option map."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, cam_cfg: dict, field: str, options: dict,
                 name: str, suffix: str, filter_options) -> None:
        super().__init__(coordinator)
        self._cam_cfg = cam_cfg
        self._entry = entry
        self._field = field
        cam_id = cam_cfg["id"]
        self._attr_unique_id = f"pynvr_{cam_id}_{suffix}"
        self._attr_name = name

        opts = filter_options(cam_cfg, dict(options))
        self._options_map = opts
        self._label_to_value = {v: k for k, v in opts.items()}
        self._attr_options = list(opts.values())

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cam_id)},
            name=cam_cfg["name"],
            manufacturer="pyNVR",
            model=cam_cfg.get("connection_type", "onvif").upper(),
        )

    @property
    def current_option(self) -> str | None:
        cameras = (self.coordinator.data or {}).get("cameras", [])
        for cam_data in cameras:
            if cam_data["config"]["id"] == self._cam_cfg["id"]:
                value = cam_data["config"].get(self._field)
                return self._options_map.get(value)
        return None

    async def async_select_option(self, option: str) -> None:
        value = self._label_to_value.get(option)
        if value is None:
            _LOGGER.error("Unknown %s option: %s", self._field, option)
            return
        session = async_get_clientsession(self.hass)
        d = self._entry.data
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.put(
                f"http://{d[CONF_HOST]}:{d[CONF_PORT]}/api/cameras/{cam_id}",
                json={self._field: value},
                timeout=10,
            )
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Failed to set %s for %s: %s", self._field, cam_id[:8], err)
        await self.coordinator.async_request_refresh()
