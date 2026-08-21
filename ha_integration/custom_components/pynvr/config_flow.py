import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN, CONF_HOST, CONF_PORT, DEFAULT_PORT


class PyNVRConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip().rstrip("/")
            port = user_input[CONF_PORT]
            try:
                session = async_get_clientsession(self.hass)
                resp = await session.get(
                    f"http://{host}:{port}/api/cameras",
                    timeout=5,
                )
                if resp.status == 200:
                    await self.async_set_unique_id(f"pynvr_{host}_{port}")
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=f"pyNVR ({host})",
                        data={CONF_HOST: host, CONF_PORT: port},
                    )
                errors["base"] = "cannot_connect"
            except Exception:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
            }),
            errors=errors,
        )
