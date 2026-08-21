import logging

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

_SENSOR_DEFS = [
    # (key_in_motion, is_enabled(cfg) -> bool, unique_suffix, name, device_class)
    # "motion" is created regardless of *which* implementation is driving it
    # (pynvr frame-diff or onvif on-device) — only skipped when the camera's
    # single motion_detection choice is "off". See CameraConfig.motion_detection.
    ("motion",          lambda cfg: cfg.get("motion_detection", "pynvr") != "off",
     "motion", "Motion", BinarySensorDeviceClass.MOTION),
    ("person_detected", lambda cfg: bool(cfg.get("person_detection_enabled")),
     "person", "Person", BinarySensorDeviceClass.MOTION),
    ("animal_detected", lambda cfg: bool(cfg.get("animal_detection_enabled")),
     "animal", "Animal", BinarySensorDeviceClass.MOTION),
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
            for motion_key, is_enabled, suffix, name, device_class in _SENSOR_DEFS:
                uid = f"{cam_id}_{suffix}"
                if uid in known:
                    continue
                if not is_enabled(cfg):
                    continue
                known.add(uid)
                new_entities.append(
                    PyNVRBinarySensor(coordinator, entry, cfg, motion_key, suffix, name, device_class)
                )

        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_handle_update))
    _handle_update()


class PyNVRBinarySensor(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, cam_cfg, motion_key, suffix, name, device_class):
        super().__init__(coordinator)
        self._cam_cfg = cam_cfg
        self._motion_key = motion_key
        cam_id = cam_cfg["id"]
        self._attr_unique_id = f"pynvr_{cam_id}_{suffix}"
        self._attr_name = name
        self._attr_device_class = device_class
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cam_id)},
            name=cam_cfg["name"],
            manufacturer="pyNVR",
            model=cam_cfg.get("connection_type", "onvif").upper(),
        )

    @property
    def is_on(self) -> bool | None:
        motion = (self.coordinator.data or {}).get("motion", {})
        cam_state = motion.get(self._cam_cfg["id"])
        if cam_state is None:
            return None
        if self._motion_key == "motion":
            return cam_state.get("motion", False)
        return cam_state.get(self._motion_key, False)
