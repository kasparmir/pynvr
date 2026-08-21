import asyncio
import logging
import uuid
from datetime import datetime

from ..config import get_config, save_config
from ..models import CameraConfig, CameraStatus

log = logging.getLogger(__name__)


class CameraRegistry:
    def __init__(self):
        self._status: dict[str, CameraStatus] = {}
        self._lock = asyncio.Lock()

    async def load(self) -> None:
        cfg = get_config()
        for cam in cfg.cameras:
            self._status[cam.id] = self._default_status(cam.id, cfg)

    def _default_status(self, camera_id: str, cfg=None) -> CameraStatus:
        if cfg is None:
            cfg = get_config()
        return CameraStatus(
            id=camera_id,
            online=False,
            streaming=False,
            recording=False,
            last_seen=None,
            snapshot_url=f"/api/cameras/{camera_id}/snapshot",
            stream_urls={
                "webrtc": f"http://localhost:{cfg.go2rtc.api_port}/stream.html?src={camera_id}",
                "hls": f"http://localhost:{cfg.go2rtc.api_port}/stream.m3u8?src={camera_id}",
                "rtsp": f"rtsp://localhost:{cfg.go2rtc.rtsp_port}/{camera_id}",
            },
        )

    async def get_all(self) -> list[CameraConfig]:
        return list(get_config().cameras)

    async def get(self, camera_id: str) -> CameraConfig | None:
        return next((c for c in get_config().cameras if c.id == camera_id), None)

    async def add(self, cam_data: dict) -> CameraConfig:
        cam_data["id"] = str(uuid.uuid4())
        cam = CameraConfig(**cam_data)
        async with self._lock:
            cfg = get_config()
            cfg.cameras.append(cam)
            save_config(cfg)
            self._status[cam.id] = self._default_status(cam.id, cfg)
        return cam

    async def update(self, camera_id: str, cam_data: dict) -> CameraConfig | None:
        async with self._lock:
            cfg = get_config()
            for i, cam in enumerate(cfg.cameras):
                if cam.id == camera_id:
                    updated = cam.model_copy(update=cam_data)
                    cfg.cameras[i] = updated
                    save_config(cfg)
                    return updated
        return None

    async def delete(self, camera_id: str) -> bool:
        async with self._lock:
            cfg = get_config()
            before = len(cfg.cameras)
            cfg.cameras = [c for c in cfg.cameras if c.id != camera_id]
            if len(cfg.cameras) == before:
                return False
            save_config(cfg)
            self._status.pop(camera_id, None)
        return True

    def get_status(self, camera_id: str) -> CameraStatus | None:
        return self._status.get(camera_id)

    def set_online(self, camera_id: str, online: bool) -> None:
        if camera_id in self._status:
            s = self._status[camera_id]
            self._status[camera_id] = s.model_copy(update={
                "online": online,
                "last_seen": datetime.utcnow() if online else s.last_seen,
            })

    def set_streaming(self, camera_id: str, streaming: bool) -> None:
        if camera_id in self._status:
            self._status[camera_id] = self._status[camera_id].model_copy(
                update={"streaming": streaming}
            )

    def set_recording(self, camera_id: str, recording: bool) -> None:
        if camera_id in self._status:
            self._status[camera_id] = self._status[camera_id].model_copy(
                update={"recording": recording}
            )

    def set_motion(self, camera_id: str, motion: bool, source: str = "") -> None:
        if camera_id in self._status:
            self._status[camera_id] = self._status[camera_id].model_copy(
                update={"motion": motion, "motion_source": source}
            )

    def set_detections(self, camera_id: str, *, person: bool, animal: bool) -> None:
        if camera_id in self._status:
            self._status[camera_id] = self._status[camera_id].model_copy(
                update={"person_detected": person, "animal_detected": animal}
            )

    def add_camera_status(self, camera_id: str) -> None:
        if camera_id not in self._status:
            self._status[camera_id] = self._default_status(camera_id)


registry = CameraRegistry()
