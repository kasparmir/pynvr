import logging
import socket

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from ..camera.registry import registry
from ..config import get_config
from ..streaming.go2rtc import go2rtc_manager

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/stream", tags=["stream"])


def _go2rtc_host(request: Request) -> str:
    return request.headers.get("host", "localhost").split(":")[0]


_local_ip_cache: str | None = None


def _local_ip() -> str:
    """This machine's LAN IP — used for the rtsp:// URL so it's always
    reachable even when the web UI itself is accessed through a reverse
    proxy (nginx etc.) under a different hostname. RTSP isn't HTTP, so a
    typical HTTP-only reverse proxy doesn't forward it — an RTSP client
    needs the real address, not whatever Host header the browser saw.
    Cached: this doesn't change while the process is running, and opening
    a socket per request is wasteful.
    """
    global _local_ip_cache
    if _local_ip_cache is None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                # UDP "connect" doesn't send any packets — it just asks the
                # OS to pick the outbound interface/IP for that destination.
                s.connect(("8.8.8.8", 80))
                _local_ip_cache = s.getsockname()[0]
        except Exception as e:
            log.warning("Could not detect local IP for RTSP URLs, falling back to 127.0.0.1: %s", e)
            _local_ip_cache = "127.0.0.1"
    return _local_ip_cache


@router.get("/health")
async def stream_health():
    """Server-side check — vyhne se CORS problémům při volání go2rtc přímo z browseru."""
    cfg = get_config().go2rtc
    proc_running = (
        go2rtc_manager._proc is not None
        and go2rtc_manager._proc.returncode is None
    )
    reachable = False
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"http://localhost:{cfg.api_port}/api")
            reachable = resp.status_code < 500
    except Exception:
        pass
    return {"running": proc_running, "reachable": reachable}


@router.get("/{camera_id}/urls")
async def stream_urls(camera_id: str, request: Request):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    cfg = get_config().go2rtc
    host = _go2rtc_host(request)
    rtsp_host = _local_ip()  # always an IP, never the (possibly proxied) request Host
    # sub_stream_profile is just a "which ONVIF profile" hint used to re-derive
    # a fresh URL on reconnect (see go2rtc.py's _resolve_onvif_urls) — the
    # actually-usable signal is whether we have a real sub RTSP URL cached.
    # A camera can end up with sub_stream_rtsp set but sub_stream_profile
    # blank (e.g. a dialog save while a fresh ONVIF probe hadn't loaded), and
    # the stream is still perfectly playable — don't hide it in that case.
    has_sub = bool(cam.sub_stream_profile or cam.sub_stream_rtsp)
    result = {
        "webrtc": f"http://{host}:{cfg.api_port}/stream.html?src={camera_id}",
        "hls": f"http://{host}:{cfg.api_port}/stream.m3u8?src={camera_id}",
        "rtsp": f"rtsp://{rtsp_host}:{cfg.rtsp_port}/{camera_id}",
        "has_sub": has_sub,
    }
    if has_sub:
        sub_id = f"{camera_id}_sub"
        result["webrtc_sub"] = f"http://{host}:{cfg.api_port}/stream.html?src={sub_id}"
        result["hls_sub"] = f"http://{host}:{cfg.api_port}/stream.m3u8?src={sub_id}"
        result["rtsp_sub"] = f"rtsp://{rtsp_host}:{cfg.rtsp_port}/{sub_id}"
    return result


@router.post("/{camera_id}/webrtc")
async def stream_webrtc(camera_id: str, request: Request, sub: bool = False):
    """Proxy WebRTC SDP offer → go2rtc → SDP answer."""
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    cfg = get_config().go2rtc
    stream_id = f"{camera_id}_sub" if sub else camera_id
    offer = await request.body()
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"http://localhost:{cfg.api_port}/api/webrtc?src={stream_id}",
                content=offer,
                headers={"Content-Type": request.headers.get("content-type", "application/sdp")},
            )
            return Response(
                content=resp.content,
                media_type=resp.headers.get("content-type", "application/sdp"),
                status_code=resp.status_code,
            )
    except Exception as e:
        raise HTTPException(502, f"WebRTC proxy error: {e}") from e


@router.get("/status")
async def stream_status():
    return await go2rtc_manager.get_streams_status()


@router.get("/motion")
async def motion_status():
    """Aktuální stav detekce pohybu a objektů pro všechny kamery."""
    cameras = await registry.get_all()
    result = {}
    for cam in cameras:
        if cam.motion_detection == "off":
            continue
        status = registry.get_status(cam.id)
        result[cam.id] = {
            "name": cam.name,
            "enabled": True,
            # registry.status.motion is the source-agnostic flag (set by
            # whichever of pynvr/onvif is actually driving this camera — see
            # main.py's _on_motion) — NOT motion_detector.get_state(), which
            # only ever reflects pyNVR's own frame-diff detector and would
            # always read False for cameras running ONVIF-driven detection.
            "motion": status.motion if status else False,
            "person_detection": cam.person_detection_enabled,
            "animal_detection": cam.animal_detection_enabled,
            "person_detected": status.person_detected if status else False,
            "animal_detected": status.animal_detected if status else False,
        }
    return result
