import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .camera.onvif_events import onvif_motion_manager
from .camera.registry import registry
from .config import get_config, load_config
from .motion.detector import motion_detector
from .motion.object_detector import object_detector
from .recording.cleanup import cleanup_loop
from .recording.engine import recording_engine
from .recording.snapshots import snapshot_manager
from .streaming.go2rtc import go2rtc_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_config()
    cfg = get_config()

    if not cfg.server.api_key:
        log.warning(
            "server.api_key is not set — the API on %s:%d is reachable by anyone "
            "on the network with no authentication. Set server.api_key in config.yaml "
            "(or via Settings) to require it.",
            cfg.server.host, cfg.server.port,
        )

    await registry.load()

    cameras = await registry.get_all()
    await go2rtc_manager.start(cameras)
    go2rtc_manager.start_watchdog(registry.get_all)

    if cfg.recording.enabled:
        await recording_engine.start_all(cameras)
        recording_engine.start_watchdog()

    async def _on_motion(camera_id: str, is_motion: bool, source: str = "") -> None:
        registry.set_motion(camera_id, is_motion, source)
        await recording_engine.on_motion(camera_id, is_motion)
        if is_motion:
            cam = await registry.get(camera_id)
            if cam and cam.motion_snapshot:
                asyncio.create_task(
                    snapshot_manager.save(camera_id, get_config().server.port)
                )

    async def _on_pynvr_motion(camera_id: str, is_motion: bool) -> None:
        await _on_motion(camera_id, is_motion, "pynvr")
        if not is_motion:
            registry.set_detections(camera_id, person=False, animal=False)

    async def _on_frame_for_detection(cam, jpeg_bytes: bytes) -> None:
        if not (cam.person_detection_enabled or cam.animal_detection_enabled):
            return
        result = await object_detector.detect(
            cam.id, jpeg_bytes,
            detect_person=cam.person_detection_enabled,
            detect_animal=cam.animal_detection_enabled,
        )
        registry.set_detections(cam.id, person=result["person"], animal=result["animal"])

    async def _on_onvif_motion(camera_id: str, is_motion: bool) -> None:
        await _on_motion(camera_id, is_motion, "onvif")

    motion_detector.add_listener(_on_pynvr_motion)
    motion_detector.add_frame_listener(_on_frame_for_detection)
    motion_detector.start()

    onvif_motion_manager.set_motion_callback(_on_onvif_motion)
    await onvif_motion_manager.start_all(cameras)

    cleanup_task = asyncio.create_task(cleanup_loop())

    log.info("pyNVR started on %s:%d", cfg.server.host, cfg.server.port)

    yield

    cleanup_task.cancel()
    motion_detector.stop()
    onvif_motion_manager.stop_all()
    recording_engine.stop_watchdog()
    await recording_engine.stop_all()
    go2rtc_manager.stop_watchdog()
    await go2rtc_manager.stop()
    log.info("pyNVR stopped")


app = FastAPI(title="pyNVR", lifespan=lifespan)


@app.middleware("http")
async def require_api_key(request: Request, call_next):
    """Gate every /api/* request behind server.api_key, if one is configured.
    Empty api_key (the default) leaves the API open, matching pre-existing
    behavior. Accepts the key via 'X-API-Key' header or '?api_key=' query
    param — the UI uses the header; the query param lets go2rtc-style tools
    or curl use it too."""
    required = get_config().server.api_key
    if required and request.url.path.startswith("/api/"):
        supplied = request.headers.get("x-api-key") or request.query_params.get("api_key") or ""
        if not secrets.compare_digest(supplied, required):
            return JSONResponse({"detail": "Invalid or missing API key"}, status_code=401)
    return await call_next(request)


from .api.router_cameras import router as cameras_router
from .api.router_ptz import router as ptz_router
from .api.router_recordings import router as recordings_router
from .api.router_settings import router as settings_router
from .api.router_snapshots import router as snapshots_router
from .api.router_stream import router as stream_router
from .api.router_thingino import router as thingino_router

app.include_router(cameras_router)
app.include_router(ptz_router)
app.include_router(recordings_router)
app.include_router(snapshots_router)
app.include_router(stream_router)
app.include_router(settings_router)
app.include_router(thingino_router)

_ui_dir = Path(__file__).parent.parent / "ui"
if _ui_dir.exists():
    app.mount("/", StaticFiles(directory=str(_ui_dir), html=True), name="ui")


def run():
    cfg = load_config()
    uvicorn.run(
        "pynvr.main:app",
        host=cfg.server.host,
        port=cfg.server.port,
        reload=False,
    )


if __name__ == "__main__":
    run()
