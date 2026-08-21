import asyncio
import io
import logging
from datetime import datetime, timedelta

import httpx
from PIL import Image, ImageChops, ImageFilter

from ..config import get_config
from ..models import CameraConfig

log = logging.getLogger(__name__)

CHECK_INTERVAL_SEC = 3
MOTION_COOLDOWN_SEC = 15
WARMUP_FRAMES = 3       # počet snímků, které se zahodí na začátku (stabilizace)
FRAME_W, FRAME_H = 320, 180


def _px_threshold(sensitivity: float) -> int:
    """Pixel diff threshold: sensitivity 0→1 maps to 45→8."""
    return max(8, int(45 - sensitivity * 37))


def _min_fraction(sensitivity: float) -> float:
    """Minimum fraction of changed pixels: sensitivity 0→1 maps to 2%→0.3%."""
    return max(0.003, 0.02 - sensitivity * 0.017)


def _load_frame(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data)).convert("L")
    img = img.resize((FRAME_W, FRAME_H), Image.BILINEAR)
    return img.filter(ImageFilter.GaussianBlur(radius=2))


def _diff_fraction(frame: Image.Image, prev: Image.Image, threshold: int) -> float:
    """Fraction of pixels that differ by more than threshold.
    Uses PIL histogram — much faster than per-pixel Python iteration."""
    diff = ImageChops.difference(frame, prev)
    hist = diff.histogram()          # 256 bins, grayscale
    total = FRAME_W * FRAME_H
    above = sum(hist[threshold:])    # pixels changed significantly
    return above / total


class _CamState:
    __slots__ = ("prev_frame", "motion_on", "last_trigger", "warmup")

    def __init__(self):
        self.prev_frame: Image.Image | None = None
        self.motion_on: bool = False
        self.last_trigger: datetime | None = None
        self.warmup: int = WARMUP_FRAMES


class MotionDetector:
    def __init__(self):
        self._states: dict[str, _CamState] = {}
        self._task: asyncio.Task | None = None
        self._listeners: list = []
        self._frame_listeners: list = []

    def add_listener(self, callback) -> None:
        """callback async (camera_id: str, is_motion: bool) — voláno při změně stavu."""
        self._listeners.append(callback)

    def add_frame_listener(self, callback) -> None:
        """callback async (cam: CameraConfig, jpeg_bytes: bytes) — při rising edge pohybu."""
        self._frame_listeners.append(callback)

    def get_state(self, camera_id: str) -> bool:
        s = self._states.get(camera_id)
        return s.motion_on if s else False

    # ── Frame acquisition ─────────────────────────────────────────────────────

    async def _fetch_frame(
        self, cam: CameraConfig, go2rtc_port: int, server_port: int
    ) -> tuple[Image.Image | None, bytes | None]:
        """Returns (processed_gray_frame, raw_jpeg_bytes)."""
        # Primárně: go2rtc frame API (využívá existující stream, velmi rychlé)
        try:
            url = f"http://localhost:{go2rtc_port}/api/frame.jpeg?src={cam.id}"
            async with httpx.AsyncClient(timeout=3.0) as http:
                r = await http.get(url)
                if r.status_code == 200 and len(r.content) > 1000:
                    return _load_frame(r.content), r.content
        except Exception:
            pass

        # Fallback: pyNVR snapshot endpoint (pomalejší, ale vždy funguje)
        try:
            url = f"http://localhost:{server_port}/api/cameras/{cam.id}/snapshot"
            async with httpx.AsyncClient(timeout=10.0) as http:
                r = await http.get(url)
                if r.status_code == 200 and r.content:
                    log.debug("motion[%s]: using snapshot fallback", cam.id[:8])
                    return _load_frame(r.content), r.content
        except Exception as e:
            log.debug("motion[%s]: no frame available: %s", cam.id[:8], e)
        return None, None

    # ── Per-camera check ──────────────────────────────────────────────────────

    async def _check(self, cam: CameraConfig, go2rtc_port: int, server_port: int) -> None:
        if cam.id not in self._states:
            self._states[cam.id] = _CamState()
        state = self._states[cam.id]

        frame, raw_bytes = await self._fetch_frame(cam, go2rtc_port, server_port)
        if frame is None:
            return

        # Warmup — stabilizace kamery, zahazujeme první snímky
        if state.warmup > 0:
            state.prev_frame = frame
            state.warmup -= 1
            log.debug("motion[%s]: warmup %d", cam.id[:8], state.warmup)
            return

        if state.prev_frame is None:
            state.prev_frame = frame
            return

        threshold = _px_threshold(cam.motion_sensitivity)
        min_frac = _min_fraction(cam.motion_sensitivity)
        fraction = _diff_fraction(frame, state.prev_frame, threshold)
        state.prev_frame = frame

        now = datetime.utcnow()
        was_on = state.motion_on

        if fraction >= min_frac:
            state.last_trigger = now
            new_on = True
        elif state.last_trigger and (now - state.last_trigger) < timedelta(seconds=MOTION_COOLDOWN_SEC):
            new_on = True   # cooldown — drž "on"
        else:
            new_on = False

        log.debug(
            "motion[%s] frac=%.4f min=%.4f px_thr=%d → %s",
            cam.id[:8], fraction, min_frac, threshold, "ON" if new_on else "off",
        )

        state.motion_on = new_on
        if new_on != was_on:
            log.info("motion[%s] %s", cam.name, "DETECTED" if new_on else "cleared")
            for cb in self._listeners:
                asyncio.create_task(cb(cam.id, new_on))
            if new_on and raw_bytes:
                for cb in self._frame_listeners:
                    asyncio.create_task(cb(cam, raw_bytes))

    # ── Main loop ─────────────────────────────────────────────────────────────

    async def _loop(self) -> None:
        while True:
            try:
                cfg = get_config()
                from ..camera.registry import registry
                cameras = await registry.get_all()
                for cam in [c for c in cameras if c.motion_detection == "pynvr"]:
                    await self._check(cam, cfg.go2rtc.api_port, cfg.server.port)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("motion loop error: %s", e)
            await asyncio.sleep(CHECK_INTERVAL_SEC)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None


motion_detector = MotionDetector()
