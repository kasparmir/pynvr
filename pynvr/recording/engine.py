import asyncio
import logging
import re
from datetime import datetime
from pathlib import Path

from ..config import get_config
from ..models import CameraConfig, RecordingFile
from ..streaming.go2rtc import go2rtc_manager

log = logging.getLogger(__name__)

# Filename pattern: YYYY-MM-DD_HH-MM-SS.mp4 — flat inside per-camera directory.
# ffmpeg expands strftime in the filename; parent dir is pre-created so it always exists.
_FILENAME_PATTERN = "%Y-%m-%d_%H-%M-%S.mp4"
_FILENAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})\.mp4$")


MOTION_STOP_DELAY_SEC = 60   # sekundy po konci pohybu, než se zastaví nahrávání


class RecordingEngine:
    def __init__(self):
        self._procs: dict[str, asyncio.subprocess.Process] = {}
        self._stderr_tasks: dict[str, asyncio.Task] = {}
        self._watchdog_task: asyncio.Task | None = None
        self._cameras: dict[str, CameraConfig] = {}
        self._motion_stop_tasks: dict[str, asyncio.Task] = {}

    def _cam_dir(self, camera_id: str) -> Path:
        cfg = get_config().recording
        return Path(cfg.path) / camera_id

    def _ffmpeg_cmd(self, cam: CameraConfig) -> list[str]:
        cfg = get_config()
        rtsp_src = f"rtsp://localhost:{cfg.go2rtc.rtsp_port}/{cam.id}"
        out_pattern = str(self._cam_dir(cam.id) / _FILENAME_PATTERN)
        return [
            "ffmpeg",
            "-rtsp_transport", "tcp",
            "-i", rtsp_src,
            "-c:v", "copy",   # video beze ztráty
            "-c:a", "aac",    # audio → AAC (MP4 nepodporuje pcm_mulaw, g711, atd.)
            "-f", "segment",
            "-segment_time", str(cfg.recording.segment_seconds),
            "-segment_format", "mp4",
            "-reset_timestamps", "1",
            "-strftime", "1",
            out_pattern,
        ]

    async def _drain_stderr(self, camera_id: str, proc: asyncio.subprocess.Process) -> None:
        """Read ffmpeg stderr and emit last lines as warning when process exits."""
        lines: list[str] = []
        assert proc.stderr
        async for raw in proc.stderr:
            line = raw.decode(errors="replace").rstrip()
            lines.append(line)
            if len(lines) > 30:
                lines.pop(0)
        await proc.wait()  # ensure returncode is set after stderr EOF
        if proc.returncode not in (0, -15):  # -15 = SIGTERM (clean stop)
            for line in lines[-10:]:
                log.warning("ffmpeg[%s] %s", camera_id[:8], line)

    async def start_camera(self, cam: CameraConfig) -> None:
        if cam.recording_mode == "off":
            return
        if cam.id in self._procs and self._procs[cam.id].returncode is None:
            return
        self._cameras[cam.id] = cam
        cfg = get_config().recording
        if not cfg.enabled:
            return
        # Motion-only cameras start only when triggered by motion event
        if cam.recording_mode == "motion":
            return
        if not go2rtc_manager.is_running:
            log.debug("go2rtc not running, deferring recording for %s", cam.id[:8])
            return
        await self._start_ffmpeg(cam)

    async def on_motion(self, camera_id: str, is_motion: bool) -> None:
        cam = self._cameras.get(camera_id)
        if not cam or cam.recording_mode != "motion":
            return
        if not go2rtc_manager.is_running:
            return

        if is_motion:
            # Cancel any pending stop
            stop_task = self._motion_stop_tasks.pop(camera_id, None)
            if stop_task:
                stop_task.cancel()
            # Start if not already recording
            if camera_id not in self._procs or self._procs[camera_id].returncode is not None:
                await self._start_ffmpeg(cam)
        else:
            # Delay stop to avoid tiny files from brief motion gaps
            async def _delayed_stop():
                await asyncio.sleep(MOTION_STOP_DELAY_SEC)
                await self.stop_camera(camera_id)
                log.info("Motion recording stopped for %s", camera_id[:8])

            stop_task = self._motion_stop_tasks.pop(camera_id, None)
            if stop_task:
                stop_task.cancel()
            self._motion_stop_tasks[camera_id] = asyncio.create_task(_delayed_stop())

    async def _start_ffmpeg(self, cam: CameraConfig) -> None:
        """Spustí ffmpeg pro danou kameru — předpokládá, že kontroly proběhly."""
        cam_dir = self._cam_dir(cam.id)
        cam_dir.mkdir(parents=True, exist_ok=True)
        cmd = self._ffmpeg_cmd(cam)
        log.info("Starting recording for camera %s", cam.id)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self._procs[cam.id] = proc
        self._stderr_tasks[cam.id] = asyncio.create_task(
            self._drain_stderr(cam.id, proc)
        )

    async def stop_camera(self, camera_id: str) -> None:
        stop_task = self._motion_stop_tasks.pop(camera_id, None)
        if stop_task:
            stop_task.cancel()
        task = self._stderr_tasks.pop(camera_id, None)
        if task:
            task.cancel()
        proc = self._procs.pop(camera_id, None)
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5.0)
            except TimeoutError:
                proc.kill()
            log.info("Stopped recording for camera %s", camera_id)

    async def restart_camera(self, camera_id: str) -> None:
        await self.stop_camera(camera_id)
        cam = self._cameras.get(camera_id)
        if cam:
            await asyncio.sleep(2)
            await self.start_camera(cam)

    async def start_all(self, cameras: list[CameraConfig]) -> None:
        for cam in cameras:
            if cam.enabled and cam.recording_mode != "off":
                await self.start_camera(cam)

    async def stop_all(self) -> None:
        for camera_id in list(self._procs.keys()):
            await self.stop_camera(camera_id)

    async def watchdog_loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            if not get_config().recording.enabled:
                continue
            if not go2rtc_manager.is_running:
                log.debug("go2rtc not running, skipping recording watchdog cycle")
                continue
            # Start recording for cameras that were deferred (go2rtc wasn't ready at startup)
            for cam in self._cameras.values():
                if cam.id not in self._procs:
                    await self.start_camera(cam)
            for camera_id, proc in list(self._procs.items()):
                if proc.returncode is not None:
                    cam = self._cameras.get(camera_id)
                    if cam and cam.recording_mode == "motion":
                        continue  # motion cameras restart only on motion event
                    log.warning(
                        "Recording process for %s exited (rc=%s), restarting",
                        camera_id, proc.returncode,
                    )
                    await self.restart_camera(camera_id)

    def start_watchdog(self) -> None:
        self._watchdog_task = asyncio.create_task(self.watchdog_loop())

    def stop_watchdog(self) -> None:
        if self._watchdog_task:
            self._watchdog_task.cancel()

    def is_recording(self, camera_id: str) -> bool:
        proc = self._procs.get(camera_id)
        return proc is not None and proc.returncode is None

    def list_recordings(self, camera_id: str, date: str | None = None) -> list[RecordingFile]:
        cam_dir = self._cam_dir(camera_id)
        if not cam_dir.exists():
            return []
        results = []
        for f in sorted(cam_dir.glob("*.mp4")):
            m = _FILENAME_RE.match(f.name)
            if not m:
                continue
            file_date, file_time = m.group(1), m.group(2)
            if date and file_date != date:
                continue
            try:
                started_at = datetime.strptime(f"{file_date}_{file_time}", "%Y-%m-%d_%H-%M-%S")
                stat = f.stat()
                results.append(RecordingFile(
                    filename=f.name,
                    camera_id=camera_id,
                    date=file_date,
                    started_at=started_at,
                    duration_seconds=None,
                    size_bytes=stat.st_size,
                    # Deliberately root-relative (no leading "/") — the web UI
                    # renders this straight into <a href>/<video src>, and a
                    # relative path resolves correctly against document.baseURI
                    # whether pynvr is served from its own root or embedded
                    # under a reverse-proxy sub-path (e.g. the HA sidebar
                    # panel's <base href> — see ha_integration/.../proxy.py).
                    url=f"api/recordings/{camera_id}/{f.name}",
                ))
            except Exception:
                continue
        return results

    def list_dates(self, camera_id: str) -> list[str]:
        cam_dir = self._cam_dir(camera_id)
        if not cam_dir.exists():
            return []
        dates: set[str] = set()
        for f in cam_dir.glob("*.mp4"):
            m = _FILENAME_RE.match(f.name)
            if m:
                dates.add(m.group(1))
        return sorted(dates)


recording_engine = RecordingEngine()
