import asyncio
import logging
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from ..camera.onvif_client import ONVIFClient, discover_cameras
from ..camera.onvif_events import onvif_motion_manager
from ..camera.registry import registry
from ..camera.rtsp_probe import is_rtsp_reachable
from ..camera.thingino_client import ThinginoClient
from ..recording.engine import recording_engine
from ..streaming.go2rtc import go2rtc_manager
from .router_ptz import invalidate_ptz_client

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/cameras", tags=["cameras"])


@router.get("")
async def list_cameras():
    cameras = await registry.get_all()
    result = []
    for cam in cameras:
        status = registry.get_status(cam.id)
        result.append({
            "config": cam.model_dump(),
            "status": status.model_dump() if status else None,
        })
    return result


@router.post("")
async def add_camera(data: dict):
    cam = await registry.add(data)
    registry.add_camera_status(cam.id)
    cameras = await registry.get_all()
    await go2rtc_manager.update_streams(cameras)
    if cam.enabled and cam.recording_mode != "off":
        await recording_engine.start_camera(cam)
    await onvif_motion_manager.start_camera(cam)
    return cam.model_dump()


# Must be declared before /{camera_id} routes to avoid routing conflicts
@router.post("/discover")
async def discover():
    cameras = await discover_cameras()
    return [c.model_dump() for c in cameras]


class ONVIFProbeRequest(BaseModel):
    host: str
    onvif_port: int = 80
    username: str = ""
    password: str = ""


@router.post("/onvif/probe")
async def onvif_probe(req: ONVIFProbeRequest):
    """Connect to an ONVIF device and return its profiles + device info without saving anything."""
    try:
        client = ONVIFClient(req.host, req.onvif_port, req.username, req.password)
        thingino = ThinginoClient(req.host, req.onvif_port)
        await client.connect()
        results = await asyncio.gather(
            client.get_device_info(),
            client.get_profiles(),
            thingino.probe(),
            return_exceptions=True,
        )
        device_info  = results[0] if not isinstance(results[0], Exception) else {}
        profiles     = results[1] if not isinstance(results[1], Exception) else []
        is_thingino  = bool(results[2]) if not isinstance(results[2], Exception) else False
        return {"device_info": device_info, "profiles": profiles, "is_thingino": is_thingino}
    except Exception as e:
        log.warning("ONVIF probe %s:%d failed: %s", req.host, req.onvif_port, e)
        raise HTTPException(502, f"Nelze se připojit k zařízení: {e}") from e


@router.get("/{camera_id}")
async def get_camera(camera_id: str):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    status = registry.get_status(camera_id)
    return {"config": cam.model_dump(), "status": status.model_dump() if status else None}


@router.put("/{camera_id}")
async def update_camera(camera_id: str, data: dict):
    data.pop("id", None)
    cam = await registry.update(camera_id, data)
    if not cam:
        raise HTTPException(404, "Camera not found")
    cameras = await registry.get_all()
    await go2rtc_manager.update_streams(cameras)
    # Restart ONVIF watcher in case motion_detection or connection params changed
    await onvif_motion_manager.stop_camera(camera_id)
    await onvif_motion_manager.start_camera(cam)
    # Drop any cached PTZ connection too — host/port/credentials/ptz_control
    # may have changed, and a stale cached client would keep using the old
    # ones (or PTZ a camera that's no longer set to onvif control).
    invalidate_ptz_client(camera_id)
    return cam.model_dump()


@router.delete("/{camera_id}")
async def delete_camera(camera_id: str):
    await recording_engine.stop_camera(camera_id)
    await onvif_motion_manager.stop_camera(camera_id)
    invalidate_ptz_client(camera_id)
    ok = await registry.delete(camera_id)
    if not ok:
        raise HTTPException(404, "Camera not found")
    cameras = await registry.get_all()
    await go2rtc_manager.update_streams(cameras)
    return {"ok": True}


async def _grab_rtsp_frame(rtsp_url: str, timeout: float = 10.0) -> bytes | None:
    """Grab a single JPEG frame directly from an RTSP stream via ffmpeg."""
    cmd = [
        "ffmpeg", "-y", "-rtsp_transport", "tcp",
        "-i", rtsp_url, "-frames:v", "1",
        "-f", "image2", "-vcodec", "mjpeg", "pipe:1",
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    if proc.returncode == 0 and stdout:
        return stdout
    return None


@router.get("/{camera_id}/snapshot")
async def get_snapshot(camera_id: str):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")

    if cam.connection_type == "onvif":
        # Fast path: try direct HTTP snapshot (Thingino/prudynt-t, no SOAP overhead)
        try:
            thingino = ThinginoClient(cam.host, cam.onvif_port,
                                      api_key=cam.thingino_api_key or "")
            data = await thingino.get_snapshot()
            if data:
                registry.set_online(camera_id, True)
                return Response(content=data, media_type="image/jpeg")
        except Exception as e:
            log.debug("Thingino snapshot failed for %s: %s", camera_id, e)

        # Fallback: ONVIF GetSnapshotUri
        try:
            client = ONVIFClient(cam.host, cam.onvif_port, cam.username, cam.password)
            await client.connect()
            snapshot_url = await client.get_snapshot_url()
            if snapshot_url:
                async with httpx.AsyncClient(timeout=5.0) as http:
                    resp = await http.get(
                        snapshot_url,
                        auth=(cam.username, cam.password) if cam.username else None,
                    )
                    if resp.status_code == 200:
                        registry.set_online(camera_id, True)
                        return Response(content=resp.content, media_type="image/jpeg")
        except Exception as e:
            log.debug("ONVIF snapshot failed for %s: %s", camera_id, e)

        # Last resort: some cameras advertise a GetSnapshotUri that doesn't
        # actually work (buggy ONVIF firmware — SOAP calls succeed but the
        # snapshot HTTP endpoint itself refuses/drops the request). If we
        # already know the camera's RTSP URL, grab a frame from that instead.
        rtsp_url = cam.main_stream_rtsp
        if rtsp_url:
            try:
                data = await _grab_rtsp_frame(rtsp_url)
                if data:
                    registry.set_online(camera_id, True)
                    return Response(content=data, media_type="image/jpeg")
            except Exception as e:
                log.debug("RTSP frame grab failed for %s: %s", camera_id, e)

    elif cam.connection_type == "rtsp" and cam.rtsp_url:
        try:
            data = await _grab_rtsp_frame(cam.rtsp_url)
            if data:
                registry.set_online(camera_id, True)
                return Response(content=data, media_type="image/jpeg")
        except Exception as e:
            log.debug("RTSP frame grab failed for %s: %s", camera_id, e)

    registry.set_online(camera_id, False)
    raise HTTPException(503, "Snapshot unavailable")


@router.get("/{camera_id}/presets")
async def get_presets(camera_id: str):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    if cam.ptz_control != "onvif" or cam.connection_type != "onvif":
        return []
    try:
        client = ONVIFClient(cam.host, cam.onvif_port, cam.username, cam.password)
        await client.connect()
        presets = await client.get_ptz_presets()
        return [p.model_dump() for p in presets]
    except Exception as e:
        log.error("get_presets error: %s", e)
        raise HTTPException(500, str(e)) from e


@router.get("/{camera_id}/attributes")
async def get_onvif_attributes(camera_id: str):
    """
    Return all ONVIF attributes the camera reports: device info, capabilities,
    imaging settings, video encoder configs, event topics, PTZ, analytics, etc.
    Only available for ONVIF cameras.
    """
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    if cam.connection_type != "onvif":
        raise HTTPException(400, "Camera is not ONVIF")
    try:
        client = ONVIFClient(cam.host, cam.onvif_port, cam.username, cam.password)
        await client.connect()
        attrs = await client.get_all_attributes()
        # Annotate whether ONVIF motion watcher is currently active
        attrs["_onvif_motion_watcher_active"] = onvif_motion_manager.is_watching(camera_id)
        return attrs
    except Exception as e:
        log.error("get_onvif_attributes[%s] error: %s", camera_id, e)
        raise HTTPException(502, f"Cannot retrieve attributes: {e}") from e


@router.post("/{camera_id}/test")
async def test_camera(camera_id: str):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    result: dict[str, Any] = {"reachable": False}
    try:
        if cam.connection_type == "onvif":
            client = ONVIFClient(cam.host, cam.onvif_port, cam.username, cam.password)
            await client.connect()
            info = await client.get_device_info()
            profiles = await client.get_profiles()
            motion_supported = await client.probe_motion_support()
            result.update({
                "reachable": True,
                "device_info": info,
                "profiles": profiles,
                "onvif_motion_supported": motion_supported,
                "onvif_motion_watcher_active": onvif_motion_manager.is_watching(camera_id),
            })
        elif cam.connection_type == "rtsp":
            ok = await is_rtsp_reachable(cam.rtsp_url)
            result["reachable"] = ok
    except Exception as e:
        result["error"] = str(e)
    return result
