"""ONVIF PTZ control.

Each move/stop/preset/home call used to build a brand-new ONVIFClient from
scratch — full WSDL/service setup plus a get_profiles() call that *also*
resolves a GetStreamUri per stream profile (irrelevant for PTZ, pure extra
network round trips). Measured live: a single move call took >20s and a
stop call ~16s end-to-end, because a joystick press/release is two separate
HTTP requests and each one paid that full reconnect cost independently — by
the time Stop actually reached the camera, it had already overshot well past
where the user let go. That's what "PTZ doesn't really work" meant in
practice, not that the ONVIF calls themselves were failing.

Fix: cache the connected ONVIFClient per camera across requests, and have
ONVIFClient itself skip the GetStreamUri detour for PTZ (see
_get_ptz_token() in onvif_client.py). A camera's first PTZ action after
(re)connecting still pays for one GetProfiles call; every action after that
is just the actual PTZ operation.
"""

import logging

from fastapi import APIRouter, HTTPException

from ..camera.onvif_client import ONVIFClient
from ..camera.registry import registry
from ..models import PTZCommand

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ptz", tags=["ptz"])

_clients: dict[str, ONVIFClient] = {}


def invalidate_ptz_client(camera_id: str) -> None:
    """Drop any cached ONVIF connection for this camera — call after a
    camera's host/port/credentials/ptz_control change (see router_cameras.py)
    so PTZ doesn't keep using stale ones."""
    _clients.pop(camera_id, None)


async def _get_ptz_client(camera_id: str, *, fresh: bool = False) -> tuple:
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    if cam.ptz_control != "onvif":
        raise HTTPException(400, "Camera is not set to ONVIF PTZ control")
    if cam.connection_type != "onvif":
        raise HTTPException(400, "PTZ only supported for ONVIF cameras")

    client = None if fresh else _clients.get(camera_id)
    if client is None:
        client = ONVIFClient(cam.host, cam.onvif_port, cam.username, cam.password)
        await client.connect()
        _clients[camera_id] = client
    return cam, client


async def _ptz_call(camera_id: str, method: str, *args) -> None:
    """Run a PTZ operation against the cached client. ONVIF/HTTP gives no
    "connection about to go stale" signal, so if the cached client's call
    fails, reconnect once and retry before surfacing an error — covers a
    camera that dropped the connection after being idle, without paying the
    reconnect cost on every single call in the common case."""
    _, client = await _get_ptz_client(camera_id)
    try:
        await getattr(client, method)(*args)
        return
    except Exception as first_err:
        log.debug("PTZ %s failed on cached client for %s, reconnecting: %s",
                   method, camera_id[:8], first_err)
    invalidate_ptz_client(camera_id)
    _, client = await _get_ptz_client(camera_id, fresh=True)
    await getattr(client, method)(*args)


@router.post("/{camera_id}/move")
async def ptz_move(camera_id: str, cmd: PTZCommand):
    try:
        await _ptz_call(camera_id, "ptz_continuous_move", cmd.pan, cmd.tilt, cmd.zoom, cmd.speed)
    except HTTPException:
        raise
    except Exception as e:
        log.error("PTZ move error: %s", e)
        raise HTTPException(500, str(e)) from e
    return {"ok": True}


@router.post("/{camera_id}/stop")
async def ptz_stop(camera_id: str):
    try:
        await _ptz_call(camera_id, "ptz_stop")
    except HTTPException:
        raise
    except Exception as e:
        log.error("PTZ stop error: %s", e)
        raise HTTPException(500, str(e)) from e
    return {"ok": True}


@router.post("/{camera_id}/preset/{token}")
async def ptz_preset(camera_id: str, token: str):
    try:
        await _ptz_call(camera_id, "ptz_go_to_preset", token)
    except HTTPException:
        raise
    except Exception as e:
        log.error("PTZ preset error: %s", e)
        raise HTTPException(500, str(e)) from e
    return {"ok": True}


@router.post("/{camera_id}/home")
async def ptz_home(camera_id: str):
    try:
        await _ptz_call(camera_id, "ptz_go_to_home")
    except HTTPException:
        raise
    except Exception as e:
        log.error("PTZ home error: %s", e)
        raise HTTPException(500, str(e)) from e
    return {"ok": True}
