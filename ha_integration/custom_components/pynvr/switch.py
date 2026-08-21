import asyncio
import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, CONF_HOST, CONF_PORT

_LOGGER = logging.getLogger(__name__)

# Config switches: (field_name, suffix, label)
# Motion detection and recording used to be plain on/off switches here
# (motion_enabled, recording_enabled), but both are now 3-way choices
# (CameraConfig.motion_detection / recording_mode) that don't map to a simple
# switch. See select.py for their replacements.
_CONFIG_SWITCHES = []

# Thingino switches: (thingino_state_key, gpio_pin, suffix, label, api_path, payload_key)
# gpio_pin matches the key in the _gpio_pins map (derived from heartbeat via _derive_gpio_map).
# api_path is relative to /api/cameras/{id}/thingino/...
# payload_key is the JSON body key for PUT
_THINGINO_SWITCHES = [
    # state_key,     gpio_pin,  suffix,       label,        api_suffix,        body
    ("ir850_state",  "ir850",   "ir_led",     "IR LED",     "ir/led",          "on"),
    ("ircut_state",  "ircut",   "ir_cut",     "IR Cut",     "ir/cut",          "day"),
    ("white_state",  "white",   "white_led",  "White LED",  "gpio/white-led",  "on"),
    ("status_state", "status",  "status_led", "Status LED", "gpio/status-led", "on"),
    ("spk_enabled",  "spk",     "speaker",    "Speaker",    "gpio/speaker",    "on"),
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

            for field, suffix, label in _CONFIG_SWITCHES:
                uid = f"{cam_id}_{suffix}"
                if uid not in known:
                    known.add(uid)
                    new_entities.append(PyNVRConfigSwitch(coordinator, entry, cfg, field, suffix, label))

            if cfg.get("thingino"):
                gpio_map = (coordinator.data or {}).get("thingino_gpio", {}).get(cam_id, {})
                for state_key, gpio_pin, suffix, label, api_suffix, body_key in _THINGINO_SWITCHES:
                    # gpio_map contains only pins present on the hardware:
                    # non-null heartbeat value → present, missing heartbeat key → assume present.
                    if gpio_pin not in gpio_map:
                        continue
                    uid = f"{cam_id}_{suffix}"
                    if uid not in known:
                        known.add(uid)
                        new_entities.append(
                            PyNVRThinginoSwitch(
                                coordinator, entry, cfg, state_key, gpio_pin, suffix, label, api_suffix, body_key
                            )
                        )

                # Night mode — daynight_mode: "auto"/"night"/"day"
                uid = f"{cam_id}_night_mode"
                if "daynight" in gpio_map and uid not in known:
                    known.add(uid)
                    new_entities.append(PyNVRNightModeSwitch(coordinator, entry, cfg))

        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_handle_update))
    _handle_update()


class _PyNVRSwitchBase(CoordinatorEntity, SwitchEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, cam_cfg, suffix, label):
        super().__init__(coordinator)
        self._cam_cfg = cam_cfg
        self._entry = entry
        cam_id = cam_cfg["id"]
        self._attr_unique_id = f"pynvr_{cam_id}_{suffix}"
        self._attr_name = label
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cam_id)},
            name=cam_cfg["name"],
            manufacturer="pyNVR",
            model=cam_cfg.get("connection_type", "onvif").upper(),
        )

    @property
    def _base_url(self) -> str:
        d = self._entry.data
        return f"http://{d[CONF_HOST]}:{d[CONF_PORT]}"


class PyNVRConfigSwitch(_PyNVRSwitchBase):
    def __init__(self, coordinator, entry, cam_cfg, field, suffix, label):
        super().__init__(coordinator, entry, cam_cfg, suffix, label)
        self._field = field

    @property
    def is_on(self) -> bool | None:
        cameras = (self.coordinator.data or {}).get("cameras", [])
        for cam_data in cameras:
            if cam_data["config"]["id"] == self._cam_cfg["id"]:
                return bool(cam_data["config"].get(self._field))
        return None

    async def async_turn_on(self, **kwargs):
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        await self._set(False)

    async def _set(self, value: bool):
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.put(
                f"{self._base_url}/api/cameras/{cam_id}",
                json={self._field: value},
                timeout=10,
            )
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Failed to set %s for %s: %s", self._field, cam_id[:8], err)
        await self.coordinator.async_request_refresh()


class PyNVRThinginoSwitch(_PyNVRSwitchBase):
    def __init__(self, coordinator, entry, cam_cfg, state_key, gpio_pin, suffix, label, api_suffix, body_key):
        super().__init__(coordinator, entry, cam_cfg, suffix, label)
        self._state_key = state_key
        self._gpio_pin = gpio_pin
        self._api_suffix = api_suffix
        self._body_key = body_key
        self._is_on: bool | None = self._read_state()
        # Tracks the value we just commanded so that a concurrent coordinator
        # refresh (30 s timer) cannot overwrite the optimistic state with stale
        # heartbeat data while the GPIO change is still propagating.
        self._expected_state: bool | None = None

    def _read_state(self) -> bool | None:
        data = self.coordinator.data or {}
        cam_id = self._cam_cfg["id"]
        cam_state = data.get("thingino", {}).get(cam_id, {})
        val = cam_state.get(self._state_key)
        if val is None and self._state_key not in cam_state:
            val = data.get("thingino_gpio", {}).get(cam_id, {}).get(self._gpio_pin)
        if val is None:
            return None
        return bool(val)

    @callback
    def _handle_coordinator_update(self) -> None:
        new_state = self._read_state()
        if new_state is not None:
            if self._expected_state is None:
                # No pending action — accept whatever the camera reports.
                self._is_on = new_state
            elif new_state == self._expected_state:
                # Camera confirmed the change we just made.
                self._is_on = new_state
                self._expected_state = None
            # else: coordinator returned stale data while our change is still
            # in flight — keep the optimistic state and wait for confirmation.
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    async def async_turn_on(self, **kwargs):
        self._is_on = True
        self._expected_state = True
        self.async_write_ha_state()
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        self._is_on = False
        self._expected_state = False
        self.async_write_ha_state()
        await self._set(False)

    async def _set(self, value: bool):
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.put(
                f"{self._base_url}/api/cameras/{cam_id}/thingino/{self._api_suffix}",
                json={self._body_key: value},
                timeout=10,
            )
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Thingino switch error %s/%s: %s", cam_id[:8], self._api_suffix, err)
            self._is_on = not value  # revert optimistic state on error
            self._expected_state = None
            self.async_write_ha_state()
            return
        # Give the camera heartbeat time to reflect the GPIO change.
        # 3 s is more conservative than 2 s; most Thingino cameras update within 1 s.
        await asyncio.sleep(3)
        await self.coordinator.async_request_refresh()
        # Unblock coordinator updates regardless of whether the camera confirmed.
        # If it hasn't confirmed yet, _is_on still shows the optimistic state and
        # the next regular 30 s refresh will correct it.
        self._expected_state = None


class PyNVRNightModeSwitch(_PyNVRSwitchBase):
    def __init__(self, coordinator, entry, cam_cfg):
        super().__init__(coordinator, entry, cam_cfg, "night_mode", "Night Mode")

    @property
    def is_on(self) -> bool | None:
        thingino = (self.coordinator.data or {}).get("thingino", {})
        cam_state = thingino.get(self._cam_cfg["id"], {})
        mode = cam_state.get("daynight_mode")
        if mode is None:
            return None
        return mode == "night"

    async def async_turn_on(self, **kwargs):
        await self._set_night(True)

    async def async_turn_off(self, **kwargs):
        await self._set_night(False)

    async def _set_night(self, enabled: bool):
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.put(
                f"{self._base_url}/api/cameras/{cam_id}/thingino/night",
                json={"enabled": enabled},
                timeout=10,
            )
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Night mode error %s: %s", cam_id[:8], err)
        await self.coordinator.async_request_refresh()
