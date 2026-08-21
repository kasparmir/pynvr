import asyncio
import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, CONF_HOST, CONF_PORT

_LOGGER = logging.getLogger(__name__)

# ONVIF PTZ is continuous-move-until-stopped (see pynvr's ptz_joystick.js, which
# starts the move on pointerdown and stops on pointerup) — a HA button only gets
# a single "press" event, so we simulate a nudge: move, wait a short pulse, stop.
_PTZ_PULSE_SECONDS = 0.5
_PTZ_SPEED = 0.5

# Thingino's step-motor move is a single relative-steps command (not
# continuous), so a plain move call is already a complete nudge — no pulse
# needed. Defaults mirror thingino_motor.js's own defaults.
_MOTOR_STEPS = 40
_MOTOR_SPEED = 100

_ONVIF_DIRECTIONS = [
    # (suffix, name, icon, pan, tilt, zoom)
    ("up",       "Up",       "mdi:arrow-up-bold",     0,  1,  0),
    ("down",     "Down",     "mdi:arrow-down-bold",   0, -1,  0),
    ("left",     "Left",     "mdi:arrow-left-bold",  -1,  0,  0),
    ("right",    "Right",    "mdi:arrow-right-bold",  1,  0,  0),
    ("zoom_in",  "Zoom In",  "mdi:magnify-plus",      0,  0,  1),
    ("zoom_out", "Zoom Out", "mdi:magnify-minus",     0,  0, -1),
]

_MOTOR_DIRECTIONS = [
    # (suffix, name, icon, x, y)
    ("up",    "Up",    "mdi:arrow-up-bold",    0,  1),
    ("down",  "Down",  "mdi:arrow-down-bold",  0, -1),
    ("left",  "Left",  "mdi:arrow-left-bold", -1,  0),
    ("right", "Right", "mdi:arrow-right-bold", 1,  0),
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

            if cfg.get("thingino") and cam_id not in known:
                known.add(cam_id)
                new_entities.append(PyNVRRebootButton(coordinator, entry, cfg))

            ptz_uid = f"{cam_id}_ptz"
            ptz_control = cfg.get("ptz_control", "onvif")
            if ptz_uid not in known:
                if ptz_control == "thingino" and cfg.get("thingino"):
                    known.add(ptz_uid)
                    for suffix, name, icon, x, y in _MOTOR_DIRECTIONS:
                        new_entities.append(
                            PyNVRMotorMoveButton(coordinator, entry, cfg, suffix, name, icon, x, y)
                        )
                    new_entities.append(PyNVRMotorHomeButton(coordinator, entry, cfg))
                elif ptz_control == "onvif":
                    known.add(ptz_uid)
                    for suffix, name, icon, pan, tilt, zoom in _ONVIF_DIRECTIONS:
                        new_entities.append(
                            PyNVRPTZMoveButton(coordinator, entry, cfg, suffix, name, icon, pan, tilt, zoom)
                        )
                    new_entities.append(PyNVRPTZHomeButton(coordinator, entry, cfg))

        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_handle_update))
    _handle_update()


class _PyNVRCameraButtonBase(CoordinatorEntity, ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, cam_cfg, unique_suffix, name, icon=None):
        super().__init__(coordinator)
        self._cam_cfg = cam_cfg
        self._entry = entry
        cam_id = cam_cfg["id"]
        self._attr_unique_id = f"pynvr_{cam_id}_{unique_suffix}"
        self._attr_name = name
        if icon:
            self._attr_icon = icon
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


class PyNVRRebootButton(_PyNVRCameraButtonBase):
    def __init__(self, coordinator, entry, cam_cfg):
        super().__init__(coordinator, entry, cam_cfg, "reboot", "Reboot", "mdi:restart")

    async def async_press(self) -> None:
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.post(f"{self._base_url}/api/cameras/{cam_id}/thingino/reboot", timeout=10)
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Reboot error %s: %s", cam_id[:8], err)


class PyNVRPTZMoveButton(_PyNVRCameraButtonBase):
    """Generic ONVIF PTZ nudge — move, brief pulse, stop."""

    def __init__(self, coordinator, entry, cam_cfg, suffix, name, icon, pan, tilt, zoom):
        super().__init__(coordinator, entry, cam_cfg, f"ptz_{suffix}", f"PTZ {name}", icon)
        self._pan, self._tilt, self._zoom = pan, tilt, zoom

    async def async_press(self) -> None:
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.post(
                f"{self._base_url}/api/ptz/{cam_id}/move",
                json={"action": "move", "pan": self._pan, "tilt": self._tilt,
                      "zoom": self._zoom, "speed": _PTZ_SPEED},
                timeout=5,
            )
            resp.raise_for_status()
            await asyncio.sleep(_PTZ_PULSE_SECONDS)
        except Exception as err:
            _LOGGER.error("PTZ move error %s: %s", cam_id[:8], err)
        finally:
            try:
                resp = await session.post(f"{self._base_url}/api/ptz/{cam_id}/stop", timeout=5)
                resp.raise_for_status()
            except Exception as err:
                _LOGGER.debug("PTZ stop error %s: %s", cam_id[:8], err)


class PyNVRPTZHomeButton(_PyNVRCameraButtonBase):
    def __init__(self, coordinator, entry, cam_cfg):
        super().__init__(coordinator, entry, cam_cfg, "ptz_home", "PTZ Home", "mdi:home")

    async def async_press(self) -> None:
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.post(f"{self._base_url}/api/ptz/{cam_id}/home", timeout=10)
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("PTZ home error %s: %s", cam_id[:8], err)


class PyNVRMotorMoveButton(_PyNVRCameraButtonBase):
    """Thingino step-motor nudge — a single relative move, no pulse needed."""

    def __init__(self, coordinator, entry, cam_cfg, suffix, name, icon, x, y):
        super().__init__(coordinator, entry, cam_cfg, f"motor_{suffix}", f"PTZ {name}", icon)
        self._x, self._y = x * _MOTOR_STEPS, y * _MOTOR_STEPS

    async def async_press(self) -> None:
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.post(
                f"{self._base_url}/api/cameras/{cam_id}/thingino/motor/move",
                json={"x": self._x, "y": self._y, "speed": _MOTOR_SPEED},
                timeout=10,
            )
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Motor move error %s: %s", cam_id[:8], err)


class PyNVRMotorHomeButton(_PyNVRCameraButtonBase):
    def __init__(self, coordinator, entry, cam_cfg):
        super().__init__(coordinator, entry, cam_cfg, "motor_home", "PTZ Home", "mdi:home")

    async def async_press(self) -> None:
        session = async_get_clientsession(self.hass)
        cam_id = self._cam_cfg["id"]
        try:
            resp = await session.post(f"{self._base_url}/api/cameras/{cam_id}/thingino/motor/home", timeout=10)
            resp.raise_for_status()
        except Exception as err:
            _LOGGER.error("Motor home error %s: %s", cam_id[:8], err)
