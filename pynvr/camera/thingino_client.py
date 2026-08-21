"""
Thingino firmware HTTP client.

Authentication: static token as ?token=... query parameter on every request.
The token is shown in the camera web UI (Settings → API) or via curl example.

All CGI endpoints read QUERY_STRING only (shell eval), so every call is GET
with query parameters — POST body is never parsed by these scripts.

Endpoint summary:
  GET  /x/json-heartbeat.cgi        — SSE stream of camera state
  GET  /x/json-gpio.cgi?n=<var>&s=<0|1>  — GPIO pin control (toggle if s omitted)
  GET  /x/json-imp.cgi?cmd=<cmd>&val=<val>  — IMP/ISP controls (daynight, ir*, color…)
  GET  /x/json-imaging.cgi          — read ISP imaging settings
  POST /x/json-imaging.cgi          — write ISP imaging (form-encoded, uses stdin)
  GET  /x/json-send2.cgi             — read motion + notification service config
  POST /x/json-send2.cgi            — write motion/notification config as {"motion": {...}} JSON
  POST /x/json-prudynt.cgi          — JSON config for prudynt-t (privacy…)
  GET  /x/json-motor.cgi?d=<cmd>    — motor control
  GET  /x/json-system-usage.cgi     — system stats
  GET  /x/reboot.cgi                — reboot camera
"""

import json
import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)

_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)

_SNAPSHOT_PATHS = ["/x/ch0.jpg", "/image.jpg", "/snapshot.jpg", "/jpeg", "/image.jpeg"]

# Known ISP imaging params sent to json-imaging.cgi with their native 0.0-1.0 range
_IMAGING_PARAMS = ("brightness", "contrast", "saturation", "sharpness", "hue")

# Heartbeat state field → GPIO pin name used in json-gpio.cgi ?n=<pin>
# Null value in heartbeat = pin absent on this hardware (exclude from map).
# Missing field entirely  = firmware doesn't report it; assume pin present so
#   the switch appears in HA.  State will be filled by write-through cache in
#   router_thingino after the first successful SET, until the heartbeat catches up.
_HEARTBEAT_GPIO = {
    "ircut_state":   "ircut",
    "ir850_state":   "ir850",
    "ir940_state":   "ir940",
    "white_state":   "white",
    "status_state":  "status",
    "spk_enabled":   "spk",
    "mic_enabled":   "mic",
    "daynight_mode": "daynight",
}


def _derive_gpio_map(state: dict) -> dict[str, Any]:
    """Build {pin_name: current_value} for all known GPIO pins.
    Null heartbeat value = pin absent on hardware (excluded).
    Missing heartbeat field = assume present, value unknown (default 0) —
    router_thingino's write-through cache overrides this after any SET."""
    result = {}
    for field, pin in _HEARTBEAT_GPIO.items():
        if field in state:
            if state[field] is not None:
                result[pin] = state[field]
            # null → explicitly absent on this hardware, skip
        else:
            result[pin] = 0  # not reported by heartbeat, assume present
    return result


class ThinginoClient:
    """Async HTTP client for Thingino/prudynt-t firmware camera control."""

    def __init__(self, host: str, port: int = 80, *, api_key: str = ""):
        self.host = host
        self.port = port
        self._token = api_key
        self._base = f"http://{host}:{port}"
        self._gpio_map: dict | None = None  # cached after first get_gpio_map()

    def _params(self, extra: dict | None = None) -> dict | None:
        p = dict(extra) if extra else {}
        if self._token:
            p["token"] = self._token
        return p or None

    # ── Detection ──────────────────────────────────────────────────────────────

    async def probe(self) -> bool:
        """Return True if this camera responds to Thingino CGI endpoints."""
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            try:
                async with http.stream("GET", f"{self._base}/x/json-heartbeat.cgi",
                                       params=self._params()) as r:
                    if r.status_code in (401, 403):
                        return True
                    if r.status_code == 200:
                        ct = r.headers.get("content-type", "")
                        if "event-stream" in ct:
                            return True
                        body = await r.aread()
                        try:
                            data = json.loads(body)
                            if any(k in data for k in ("daynight_mode", "ircut_state",
                                                        "cpu_temp", "uptime")):
                                return True
                        except Exception:
                            pass
                        return True
            except Exception:
                pass
        return False

    async def get_state(self) -> dict:
        """Current camera state from heartbeat SSE."""
        state = await self._get_sse("/x/json-heartbeat.cgi")
        self._gpio_map = _derive_gpio_map(state)  # always refresh — never serve stale pin values
        return state

    # ── GPIO map ───────────────────────────────────────────────────────────────

    async def get_gpio_map(self) -> dict[str, Any]:
        """
        Return available GPIO pins for this device, derived from heartbeat state.
        Only pins with non-null values are present on the hardware.
        Result is cached for the lifetime of this client instance.
        """
        if self._gpio_map is not None:
            return self._gpio_map
        state = await self.get_state()
        self._gpio_map = _derive_gpio_map(state)
        return self._gpio_map

    # ── Snapshot ───────────────────────────────────────────────────────────────

    async def get_snapshot(
        self,
        width: int | None = None,
        height: int | None = None,
        quality: int | None = None,
    ) -> bytes | None:
        extra: dict[str, Any] = {}
        if width:   extra["width"]   = width
        if height:  extra["height"]  = height
        if quality: extra["qfactor"] = quality

        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            for path in _SNAPSHOT_PATHS:
                try:
                    r = await http.get(f"{self._base}{path}", params=self._params(extra))
                    if r.status_code == 200 and len(r.content) > 500:
                        ct = r.headers.get("content-type", "")
                        if "image" in ct or r.content[:2] == b"\xff\xd8":
                            return r.content
                except Exception:
                    continue
        return None

    # ── Night mode & IR ────────────────────────────────────────────────────────

    async def get_night_mode(self) -> dict:
        return await self.get_state()

    async def set_night_mode(self, enabled: bool) -> dict:
        return await self._imp("daynight", "night" if enabled else "day")

    async def set_night_mode_auto(self) -> dict:
        return await self._imp("daynight", "auto")

    async def set_ir_led(self, on: bool) -> dict:
        return await self._gpio("ir850", int(on))

    async def set_ir_cut(self, day: bool) -> dict:
        return await self._gpio("ircut", int(day))

    async def set_white_led(self, on: bool) -> dict:
        return await self._gpio("white", int(on))

    async def set_status_led(self, on: bool) -> dict:
        return await self._gpio("status", int(on))

    async def set_speaker(self, on: bool) -> dict:
        return await self._gpio("spk", int(on))

    async def set_privacy(self, on: bool) -> dict:
        return await self._post("/x/json-prudynt.cgi", {"privacy": {"enabled": on}})

    async def get_gpio(self) -> dict:
        return await self.get_state()

    async def set_gpio_raw(self, pins: dict[str, int | str]) -> dict:
        result = {}
        for name, state in pins.items():
            result[name] = await self._gpio(name, state)
        return result

    # ── Imaging (ISP) ──────────────────────────────────────────────────────────

    async def get_imaging(self) -> dict:
        """Read ISP imaging settings.
        Returns {param: {current, min, max}} for all known params.
        current=None when the camera doesn't report a value."""
        result: dict[str, dict] = {
            k: {"current": None, "min": 0.0, "max": 1.0} for k in _IMAGING_PARAMS
        }
        try:
            raw = await self._get("/x/json-imaging.cgi")
            # Try several response shapes: flat, {"message": {...}}, {"message": {"fields": {...}}}
            data = raw.get("message", raw)
            if isinstance(data, dict):
                data = data.get("fields", data)
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict):
                        # API uses "value" or "current" for the current setting
                        cur = v.get("value") if v.get("value") is not None else v.get("current")
                        mn  = v.get("min", 0)
                        mx  = v.get("max", 255)
                        result[k] = {
                            "current": float(cur) if cur is not None else None,
                            "min":     float(mn),
                            "max":     float(mx),
                        }
                    elif isinstance(v, (int, float)) and k in result:
                        result[k]["current"] = float(v)
        except Exception as e:
            log.debug("Thingino imaging GET error: %s", e)
        return result

    async def set_imaging(self, updates: dict[str, Any]) -> dict:
        """Update ISP imaging settings.
        Numeric params → form-encoded POST to json-imaging.cgi with integer values.
        flip / mirror / rotate → json-imp.cgi."""
        results: dict[str, Any] = {}

        isp = {k: str(int(round(float(updates[k])))) for k in _IMAGING_PARAMS if k in updates}
        if isp:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
                r = await http.post(
                    f"{self._base}/x/json-imaging.cgi",
                    data=isp,
                    params=self._params(),
                )
            log.debug("Thingino imaging SET → %d", r.status_code)
            try:
                results["isp"] = r.json()
            except Exception:
                results["isp"] = {"raw": r.text}
            if r.status_code >= 400:
                body = results["isp"]
                msg = (body.get("message") or body.get("error")
                       if isinstance(body, dict) else r.text[:200])
                raise Exception(f"HTTP {r.status_code} from camera (/x/json-imaging.cgi): {msg}")

        for k in ("flip", "mirror", "rotate"):
            if k in updates:
                v = updates[k]
                val = 1 if v is True else (0 if v is False else int(v))
                results[k] = await self._imp(k, val)

        return results

    # ── Motion detection ───────────────────────────────────────────────────────

    async def get_motion_config(self) -> dict:
        return await self._get("/x/json-send2.cgi")

    async def set_motion_config(self, enabled=None, sensitivity=None,
                                cooldown_time=None, send2email=None,
                                send2ftp=None, send2telegram=None,
                                roi=None) -> dict:
        # json-send2.cgi reads POST body via dd/CONTENT_LENGTH (not QUERY_STRING),
        # so JSON POST works. All motion fields go in {"motion": {...}}.
        payload: dict[str, Any] = {}
        if enabled is not None:        payload["enabled"]       = enabled
        if sensitivity is not None:    payload["sensitivity"]   = sensitivity
        if cooldown_time is not None:  payload["cooldown_time"] = cooldown_time
        if send2email is not None:     payload["send2email"]    = send2email
        if send2ftp is not None:       payload["send2ftp"]      = send2ftp
        if send2telegram is not None:  payload["send2telegram"] = send2telegram
        if payload:
            return await self._post("/x/json-send2.cgi", {"motion": payload})
        return {}

    # ── Step-motor PTZ ─────────────────────────────────────────────────────────
    # Motor CGI: GET /x/json-motor.cgi?d=<cmd>[&x=<steps>&y=<steps>]
    # Commands: g=goto(relative), h=home, s=stop, r=reset/calibrate, j=status, b=bookmark(save), i=bookmark(go)

    async def motor_move(self, x: int = 0, y: int = 0, speed: int = 100) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "g", "x": x, "y": y})

    async def motor_stop(self) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "s"})

    async def motor_home(self) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "h"})

    async def motor_calibrate(self) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "r"})

    async def motor_preset_go(self, preset_id: int) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "i", "x": preset_id})

    async def motor_preset_save(self, preset_id: int) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "b", "x": preset_id})

    async def get_motor_stream(self) -> dict:
        return await self._get("/x/json-motor.cgi", {"d": "j"})

    # ── Stream config ──────────────────────────────────────────────────────────

    async def get_stream_config(self) -> dict:
        return await self._get("/x/json-imp.cgi")

    async def set_stream_config(self, stream: int = 0, codec=None, width=None,
                                height=None, fps=None, bitrate=None, gop=None) -> dict:
        payload: dict[str, Any] = {"stream": stream}
        if codec:            payload["codec"]      = codec
        if width and height: payload["resolution"] = f"{width}x{height}"
        if fps is not None:  payload["fps"]        = fps
        if bitrate:          payload["bitrate"]    = bitrate
        if gop:              payload["gop"]        = gop
        return await self._post("/x/json-imp.cgi", payload)

    # ── System ─────────────────────────────────────────────────────────────────

    async def get_system_usage(self) -> dict:
        return await self._get("/x/json-system-usage.cgi")

    async def reboot(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as http:
                r = await http.get(f"{self._base}/x/reboot.cgi",
                                   params=self._params(), follow_redirects=False)
                return r.status_code in (200, 204, 302)
        except Exception:
            return False

    # ── IMP ────────────────────────────────────────────────────────────────────

    async def get_imp_config(self) -> dict:
        return await self._get("/x/json-imp.cgi")

    async def set_imp_config(self, updates: dict[str, Any]) -> dict:
        return await self._post("/x/json-imp.cgi", updates)

    # ── Low-level ──────────────────────────────────────────────────────────────

    async def _get(self, path: str, extra: dict | None = None) -> dict:
        """Simple authenticated GET."""
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            r = await http.get(f"{self._base}{path}", params=self._params(extra))
        log.debug("Thingino GET %s → %d", path, r.status_code)
        try:
            data = r.json()
        except Exception:
            data = {"raw": r.text}
        if r.status_code >= 400:
            msg = data.get("message") or data.get("error") or r.text[:200]
            raise Exception(f"HTTP {r.status_code} from camera ({path}): {msg}")
        return data

    async def _get_sse(self, path: str) -> dict:
        """GET SSE stream — read only the first data: event then close."""
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            async with http.stream("GET", f"{self._base}{path}",
                                   params=self._params()) as r:
                log.debug("Thingino SSE %s → %d", path, r.status_code)
                if r.status_code >= 400:
                    body = await r.aread()
                    try:
                        data = json.loads(body)
                    except Exception:
                        data = {}
                    msg = data.get("message") or data.get("error") or body.decode()[:200]
                    raise Exception(f"HTTP {r.status_code} from camera ({path}): {msg}")
                async for line in r.aiter_lines():
                    line = line.strip()
                    if line.startswith("data:"):
                        try:
                            return json.loads(line[5:].strip())
                        except Exception:
                            return {"raw": line[5:].strip()}
        return {}

    async def _post(self, path: str, payload: dict) -> dict:
        """POST with JSON body. Handles SSE responses transparently."""
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            async with http.stream("POST", f"{self._base}{path}", json=payload,
                                   params=self._params()) as r:
                log.debug("Thingino POST %s → %d", path, r.status_code)
                ct = r.headers.get("content-type", "")
                if "event-stream" in ct:
                    async for line in r.aiter_lines():
                        line = line.strip()
                        if line.startswith("data:"):
                            try:
                                return json.loads(line[5:].strip())
                            except Exception:
                                return {"raw": line[5:].strip()}
                    return {}
                body = await r.aread()
                status = r.status_code

        try:
            data = json.loads(body)
        except Exception:
            data = {"raw": body.decode(errors="replace")}

        if status >= 400:
            msg = data.get("message") or data.get("error") or body.decode(errors="replace")[:200]
            raise Exception(f"HTTP {status} from camera ({path}): {msg}")
        return data

    async def _imp(self, cmd: str, val: Any) -> dict:
        """GET json-imp.cgi with cmd/val as query params (CGI reads QUERY_STRING only)."""
        return await self._get("/x/json-imp.cgi", {"cmd": cmd, "val": str(val)})

    async def _gpio(self, name: str, state: Any) -> dict:
        """GET json-gpio.cgi with n/s as query params. Omit s to toggle."""
        params: dict[str, str] = {"n": name}
        if state != "t":
            params["s"] = str(state)
        return await self._get("/x/json-gpio.cgi", params)

