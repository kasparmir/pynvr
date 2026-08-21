import logging

from homeassistant.components.frontend import async_register_built_in_panel, async_remove_panel
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, CONF_HOST, CONF_PORT
from .coordinator import PyNVRCoordinator
from .proxy import PROXY_URL_BASE, async_register_proxy, set_proxy_target

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["camera", "image", "binary_sensor", "switch", "select", "button"]

# Sidebar panel that embeds the pyNVR web UI in an iframe pointed at our own
# same-origin proxy (see proxy.py) rather than pyNVR's LAN address directly.
_PANEL_URL_PATH = DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = PyNVRCoordinator(
        hass,
        host=entry.data[CONF_HOST],
        port=entry.data[CONF_PORT],
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    set_proxy_target(hass, entry.data[CONF_HOST], entry.data[CONF_PORT])
    async_register_proxy(hass)
    async_register_built_in_panel(
        hass,
        component_name="iframe",
        sidebar_title="pyNVR",
        sidebar_icon="mdi:cctv",
        frontend_url_path=_PANEL_URL_PATH,
        config={"url": f"{PROXY_URL_BASE}/"},
        require_admin=False,
        update=True,
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        # Only drop the sidebar panel if no other pyNVR entry is still
        # loaded (multi-entry setups are unusual but shouldn't rip the
        # panel out from under a still-active instance).
        remaining = [k for k in hass.data.get(DOMAIN, {}) if k != entry.entry_id]
        if not remaining:
            async_remove_panel(hass, _PANEL_URL_PATH)
    return unloaded
