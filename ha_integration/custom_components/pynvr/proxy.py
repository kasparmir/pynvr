"""Reverse-proxies the pyNVR web UI (HTML/JS/CSS/API calls/snapshots/WebRTC
SDP exchange) through Home Assistant's own origin, so it can be embedded as
a sidebar panel.

Why a proxy and not a plain <iframe src="http://<phone-ip>:8080">:
  - Mixed content: if HA is served over HTTPS (a reverse proxy, Nabu Casa,
    a real cert), browsers block an http:// iframe embedded in an https://
    page. Proxying through HA's own backend makes the iframe same-origin
    and same-scheme as the HA page itself.
  - Remote access: pyNVR's LAN IP (the phone) usually isn't reachable at
    all from outside the LAN — only HA is, via whatever remote-access
    mechanism the user already has. Routing pyNVR's HTTP traffic through
    HA's backend reuses that same path.

pyNVR's frontend uses root-relative asset/API paths resolved against
document.baseURI (see ui/js/api.js and ui/index.html) rather than
hardcoded absolute ones, specifically so it can be embedded under an
arbitrary sub-path like this. index.html responses get a <base href> tag
injected here pointing back at this proxy's own prefix, so every
subsequent request the page makes (JS, CSS, /api/* calls, snapshot
images, the WebRTC SDP offer/answer exchange) comes back through us too.

One thing this proxy does NOT cover: go2rtc's own WebRTC/HLS endpoints
(the video streams themselves) are served directly from the phone's own
ports (1984/8554) rather than through pyNVR's app — see
/api/stream/{id}/urls. Those still require the viewing device to reach
the phone directly (LAN, or a VPN/port-forward), same as pyNVR's
standalone UI today. Live view inside the HA panel therefore only works
from a device that can already reach the phone; snapshots, recordings,
camera management, motion sensors etc. all work anywhere HA itself does.
"""

import logging

import aiohttp
from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PROXY_URL_BASE = "/api/pynvr_proxy"

# Hop-by-hop / framing headers that must never be copied straight through —
# aiohttp (client and server side) manages these itself, and forwarding the
# upstream's verbatim values corrupts the response (e.g. a stale
# Content-Length after we've already re-encoded the body).
_DROP_RESPONSE_HEADERS = {
    "content-encoding", "content-length", "transfer-encoding",
    "connection", "keep-alive",
}
_DROP_REQUEST_HEADERS = {"host", "cookie", "content-length"}

_DATA_KEY = f"{DOMAIN}_proxy_target"


def set_proxy_target(hass: HomeAssistant, host: str, port: int) -> None:
    """Point the (singleton) proxy view at a pyNVR instance. Safe to call
    again on every config entry (re)load — last one wins. A single HA
    install is expected to only ever have one pyNVR instance embedded."""
    hass.data[_DATA_KEY] = (host, port)


def async_register_proxy(hass: HomeAssistant) -> None:
    """Register the proxy view once per HA process. Re-registering the same
    view/URL on a config entry reload would raise, so this is idempotent."""
    if hass.data.get(f"{_DATA_KEY}_registered"):
        return
    hass.http.register_view(PyNVRProxyView(hass))
    hass.data[f"{_DATA_KEY}_registered"] = True


class PyNVRProxyView(HomeAssistantView):
    # A plain <iframe src="..."> load is a top-level browser navigation, not
    # a fetch() made by HA's own frontend JS — it can't carry the
    # Authorization: Bearer token HA's SPA normally uses, and HA has no
    # login *cookie* to fall back on for this. requires_auth = True here is
    # therefore never satisfiable and just 401s every load. This view is
    # deliberately public instead — same exposure model as HA's own
    # unauthenticated /local/* static path. It only ever proxies to the
    # pyNVR host configured in this config entry (not an open relay), and
    # pyNVR's own optional server.api_key (if the user enables it) still
    # gates the real API underneath.
    url = PROXY_URL_BASE + "/{path:.*}"
    name = f"api:{DOMAIN}:proxy"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def _handle(self, request: web.Request, path: str = "") -> web.StreamResponse:
        target = self._hass.data.get(_DATA_KEY)
        if not target:
            return web.Response(status=503, text="pyNVR proxy not configured")
        host, port = target
        url = f"http://{host}:{port}/{path}"

        session = async_get_clientsession(self._hass)
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() not in _DROP_REQUEST_HEADERS}
        body = await request.read()

        try:
            upstream = await session.request(
                request.method, url,
                params=request.query,
                headers=headers,
                data=body or None,
                timeout=aiohttp.ClientTimeout(total=30),
            )
            content = await upstream.read()
        except Exception as err:
            _LOGGER.error("pyNVR proxy error for %s: %s", path, err)
            return web.Response(status=502, text=f"pyNVR unreachable: {err}")

        content_type = upstream.headers.get("Content-Type", "")
        if (path in ("", "index.html")) and "text/html" in content_type:
            content = _inject_base_tag(content)

        resp_headers = {k: v for k, v in upstream.headers.items()
                         if k.lower() not in _DROP_RESPONSE_HEADERS}
        return web.Response(body=content, status=upstream.status, headers=resp_headers)

    async def get(self, request: web.Request, path: str = "") -> web.StreamResponse:
        return await self._handle(request, path)

    async def post(self, request: web.Request, path: str = "") -> web.StreamResponse:
        return await self._handle(request, path)

    async def put(self, request: web.Request, path: str = "") -> web.StreamResponse:
        return await self._handle(request, path)

    async def delete(self, request: web.Request, path: str = "") -> web.StreamResponse:
        return await self._handle(request, path)

    async def patch(self, request: web.Request, path: str = "") -> web.StreamResponse:
        return await self._handle(request, path)


def _inject_base_tag(content: bytes) -> bytes:
    """So pyNVR's root-relative asset/API references resolve back through
    this proxy prefix instead of Home Assistant's own root."""
    html = content.decode("utf-8", errors="replace")
    base_tag = f'<base href="{PROXY_URL_BASE}/">'
    if "<head>" in html:
        html = html.replace("<head>", "<head>" + base_tag, 1)
    return html.encode("utf-8")
