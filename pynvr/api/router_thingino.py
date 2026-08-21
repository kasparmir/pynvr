"""
REST API for Thingino-specific camera controls.

Base path: /api/cameras/{camera_id}/thingino/...

Auth: ?token=<token> query parameter on every request to the camera.
Endpoints return raw camera responses; fields depend on camera model and firmware version.
"""

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ..camera.registry import registry
from ..camera.thingino_client import ThinginoClient
from ..models import CameraConfig
from .schemas_thingino import (
    CredentialsRequest,
    GPIORequest,
    ImagingRequest,
    IMPUpdateRequest,
    IRCutRequest,
    IRLedRequest,
    LEDRequest,
    MotionConfigRequest,
    MotorMoveRequest,
    MotorPresetRequest,
    NightModeRequest,
    StreamConfigRequest,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/cameras", tags=["thingino"])

# Write-through GPIO state cache  {camera_id: {pin_name: 0|1}}
# Updated after every successful GPIO SET so that get_state() can return the
# correct value even when the camera's heartbeat hasn't reflected the change yet
# (or when the firmware never includes that field in the heartbeat).
# Heartbeat values always win on a get_state() call; the cache only fills in
# for pins absent from the heartbeat.
_gpio_write_cache: dict[str, dict[str, int]] = {}


def _cache_gpio(camera_id: str, pin: str, value: int) -> None:
    _gpio_write_cache.setdefault(camera_id, {})[pin] = value


# ── Helpers ───────────────────────────────────────────────────────────────────

def _mk_client(cam: CameraConfig) -> ThinginoClient:
    return ThinginoClient(cam.host, cam.onvif_port, api_key=cam.thingino_api_key)


async def _get_cam(camera_id: str) -> CameraConfig:
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    if cam.connection_type != "onvif":
        raise HTTPException(400, "Only ONVIF cameras can be Thingino")
    return cam


async def _call(cam: CameraConfig, method: str, *args, **kwargs):
    """Call a ThinginoClient method, translating any error into HTTP 502."""
    client = _mk_client(cam)
    try:
        return await getattr(client, method)(*args, **kwargs)
    except Exception as e:
        raise HTTPException(502, str(e)) from e


# ── Credentials ──────────────────────────────────────────────────────────────

@router.put("/{camera_id}/thingino/credentials")
async def save_thingino_credentials(camera_id: str, req: CredentialsRequest):
    """Save Thingino X-API-Key."""
    await _get_cam(camera_id)
    await registry.update(camera_id, {
        "thingino": True,
        "thingino_api_key": req.api_key,
    })
    return {"ok": True}


# ── Auth diagnostics ─────────────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/auth-test")
async def test_thingino_auth(camera_id: str):
    """Diagnostic: test ?token= authentication."""
    import httpx as _httpx
    cam = await _get_cam(camera_id)
    token = cam.thingino_api_key
    base = f"http://{cam.host}:{cam.onvif_port}"

    async def _try(path, method="POST", params=None):
        try:
            async with _httpx.AsyncClient(timeout=_httpx.Timeout(5.0)) as http:
                if method == "GET":
                    r = await http.get(f"{base}{path}", params=params)
                else:
                    r = await http.post(f"{base}{path}", json={}, params=params)
                ct = r.headers.get("content-type", "")
                body = r.text[:150] if "json" in ct or "text" in ct else f"<binary {len(r.content)}B>"
                return {"status": r.status_code, "body": body}
        except Exception as e:
            return {"error": str(e)}

    tp = {"token": token} if token else {}
    results = {
        "token_configured": bool(token),
        "token_len": len(token),
        "token_preview": repr(token[:12]) if token else None,
        "GET_snapshot_no_token":   await _try("/x/ch0.jpg", "GET"),
        "GET_snapshot_with_token": await _try("/x/ch0.jpg", "GET", tp),
        "POST_heartbeat_no_token":   await _try("/x/json-heartbeat.cgi"),
        "POST_heartbeat_with_token": await _try("/x/json-heartbeat.cgi", params=tp),
    }
    try:
        state = await _mk_client(cam).get_state()
        results["full_flow"] = {"status": "OK", "keys": list(state.keys())[:8]}
    except Exception as exc:
        results["full_flow"] = {"status": f"FAILED: {exc}"}
    return results


# ── Detection & status ────────────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/detect")
async def detect_thingino(camera_id: str):
    """Check if this camera runs Thingino firmware."""
    cam = await _get_cam(camera_id)
    try:
        is_thingino = await _mk_client(cam).probe()
        return {"thingino": is_thingino, "host": cam.host, "port": cam.onvif_port}
    except Exception as e:
        return {"thingino": False, "error": str(e)}


@router.get("/{camera_id}/thingino/state")
async def get_state(camera_id: str):
    """Full current camera state (heartbeat): night mode, GPIO, motion, …
    Response includes _gpio_pins: derived map of available pins on this hardware.
    Heartbeat values take precedence; write-through cache fills in pins the
    heartbeat doesn't report (or hasn't updated yet after a recent SET)."""
    cam = await _get_cam(camera_id)
    client = _mk_client(cam)
    try:
        state = await client.get_state()  # also populates client._gpio_map
    except Exception as e:
        raise HTTPException(502, str(e)) from e
    # Heartbeat wins; cache fills in any gaps
    gpio_pins = {**_gpio_write_cache.get(camera_id, {}), **(client._gpio_map or {})}
    state["_gpio_pins"] = gpio_pins
    return state


# ── Snapshot (fast path, no ONVIF overhead) ───────────────────────────────────

@router.get("/{camera_id}/thingino/snapshot")
async def thingino_snapshot(
    camera_id: str,
    width: int | None = None,
    height: int | None = None,
    quality: int | None = None,
):
    """
    Direct JPEG snapshot from prudynt-t (no ONVIF session overhead).
    Optional: ?width=640&height=360&quality=80
    """
    cam = await _get_cam(camera_id)
    data = await _call(cam, "get_snapshot", width, height, quality)
    if not data:
        raise HTTPException(503, "Snapshot unavailable")
    return Response(content=data, media_type="image/jpeg")


# ── Night mode & IR control ───────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/night")
async def get_night_mode(camera_id: str):
    """Current night-mode status and config."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_night_mode")


@router.put("/{camera_id}/thingino/night")
async def set_night_mode(camera_id: str, req: NightModeRequest):
    """Force day (false) or night (true) mode."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_night_mode", req.enabled)


@router.post("/{camera_id}/thingino/night/auto")
async def set_night_mode_auto(camera_id: str):
    """Re-enable automatic day/night switching."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_night_mode_auto")


@router.put("/{camera_id}/thingino/ir/led")
async def set_ir_led(camera_id: str, req: IRLedRequest):
    """Directly toggle IR LED (independent of night-mode logic)."""
    cam = await _get_cam(camera_id)
    result = await _call(cam, "set_ir_led", req.on)
    _cache_gpio(camera_id, "ir850", int(req.on))
    return result


@router.put("/{camera_id}/thingino/ir/cut")
async def set_ir_cut(camera_id: str, req: IRCutRequest):
    """Set IR-cut filter: day=true → filter in (color), day=false → filter out (IR)."""
    cam = await _get_cam(camera_id)
    result = await _call(cam, "set_ir_cut", req.day)
    _cache_gpio(camera_id, "ircut", int(req.day))
    return result


# ── GPIO ──────────────────────────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/gpio/map")
async def get_gpio_map(camera_id: str):
    """
    GPIO pins available on this specific device, derived from heartbeat.
    Keys are pin names (passed as ?n=<pin> to gpio.cgi), values are current state.
    Pins absent are not present on the hardware (e.g. ir940 on cameras without 940nm IR).
    """
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_gpio_map")


@router.get("/{camera_id}/thingino/gpio")
async def get_gpio(camera_id: str):
    """Current state of all named GPIO pins (model-specific)."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_gpio")


@router.put("/{camera_id}/thingino/gpio")
async def set_gpio(camera_id: str, req: GPIORequest):
    """Set arbitrary GPIO pins by name. Pin names from /etc/thingino.json device profile."""
    cam = await _get_cam(camera_id)
    result = await _call(cam, "set_gpio_raw", req.pins)
    for pin, val in req.pins.items():
        if val != "t":  # skip toggle — we don't know the resulting state
            try:
                _cache_gpio(camera_id, pin, int(val))
            except (ValueError, TypeError):
                pass
    return result


@router.put("/{camera_id}/thingino/gpio/white-led")
async def set_white_led(camera_id: str, req: LEDRequest):
    """Toggle white/full-spectrum LED (cameras that have it)."""
    cam = await _get_cam(camera_id)
    result = await _call(cam, "set_white_led", req.on)
    _cache_gpio(camera_id, "white", int(req.on))
    return result


@router.put("/{camera_id}/thingino/gpio/status-led")
async def set_status_led(camera_id: str, req: LEDRequest):
    """Toggle the status indicator LED."""
    cam = await _get_cam(camera_id)
    result = await _call(cam, "set_status_led", req.on)
    _cache_gpio(camera_id, "status", int(req.on))
    return result


@router.put("/{camera_id}/thingino/gpio/speaker")
async def set_speaker(camera_id: str, req: LEDRequest):
    """Activate / deactivate the buzzer or speaker."""
    cam = await _get_cam(camera_id)
    result = await _call(cam, "set_speaker", req.on)
    _cache_gpio(camera_id, "spk", int(req.on))
    return result


@router.put("/{camera_id}/thingino/privacy")
async def set_privacy(camera_id: str, req: LEDRequest):
    """Enable / disable privacy mode via IMP (blacks out video output)."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_privacy", req.on)


# ── Imaging / ISP ─────────────────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/image")
async def get_imaging(camera_id: str):
    """Current ISP imaging settings (brightness, contrast, saturation, …)."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_imaging")


@router.put("/{camera_id}/thingino/image")
async def set_imaging(camera_id: str, req: ImagingRequest):
    """Update ISP imaging settings. Values must be in the camera's native scale."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_imaging", req.updates)


# ── IMP (Ingenic Image Media Processor) ──────────────────────────────────────

@router.get("/{camera_id}/thingino/imp")
async def get_imp_config(camera_id: str):
    """Advanced Ingenic IMP (ISP) configuration."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_imp_config")


@router.patch("/{camera_id}/thingino/imp")
async def update_imp_config(camera_id: str, req: IMPUpdateRequest):
    """Directly update IMP config fields."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_imp_config", req.updates)


# ── Motion detection (Thingino-native) ───────────────────────────────────────

@router.get("/{camera_id}/thingino/motion")
async def get_motion_config(camera_id: str):
    """Thingino-native motion detection settings (separate from pyNVR/ONVIF detection)."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_motion_config")


@router.put("/{camera_id}/thingino/motion")
async def set_motion_config(camera_id: str, req: MotionConfigRequest):
    """Configure Thingino-native motion detection."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_motion_config", **req.model_dump(exclude_none=True))


# ── Step-motor PTZ ────────────────────────────────────────────────────────────

@router.post("/{camera_id}/thingino/motor/move")
async def motor_move(camera_id: str, req: MotorMoveRequest):
    """Move step motors by relative steps. x=right/left, y=up/down."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "motor_move", req.x, req.y, req.speed)


@router.post("/{camera_id}/thingino/motor/stop")
async def motor_stop(camera_id: str):
    """Stop all motor movement immediately."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "motor_stop")


@router.post("/{camera_id}/thingino/motor/home")
async def motor_home(camera_id: str):
    """Move to home/center position."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "motor_home")


@router.post("/{camera_id}/thingino/motor/calibrate")
async def motor_calibrate(camera_id: str):
    """Run motor calibration to find physical boundaries."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "motor_calibrate")


@router.post("/{camera_id}/thingino/motor/preset/go")
async def motor_preset_go(camera_id: str, req: MotorPresetRequest):
    """Move motors to a stored preset position."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "motor_preset_go", req.id)


@router.post("/{camera_id}/thingino/motor/preset/save")
async def motor_preset_save(camera_id: str, req: MotorPresetRequest):
    """Save current motor position as a preset."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "motor_preset_save", req.id)


@router.get("/{camera_id}/thingino/motor")
async def get_motor_state(camera_id: str):
    """Return current motor position and movement state."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_motor_stream")


# ── Stream configuration ───────────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/stream")
async def get_stream_config(camera_id: str):
    """Current video stream configuration (codec, resolution, fps, bitrate)."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_stream_config")


@router.put("/{camera_id}/thingino/stream")
async def set_stream_config(camera_id: str, req: StreamConfigRequest):
    """Update video stream settings."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "set_stream_config", **req.model_dump(exclude_none=True))


# ── System ─────────────────────────────────────────────────────────────────────

@router.get("/{camera_id}/thingino/system")
async def get_system_usage(camera_id: str):
    """CPU, memory, network stats, uptime, temperature."""
    cam = await _get_cam(camera_id)
    return await _call(cam, "get_system_usage")


@router.post("/{camera_id}/thingino/reboot")
async def reboot_camera(camera_id: str):
    """Reboot the camera."""
    cam = await _get_cam(camera_id)
    ok = await _call(cam, "reboot")
    if not ok:
        raise HTTPException(502, "Reboot command not accepted by camera")
    return {"ok": True}
