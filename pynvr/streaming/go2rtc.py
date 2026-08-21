import asyncio
import logging
import os
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
import yaml

from ..camera.onvif_client import ONVIFClient
from ..config import Go2RTCConfig, get_config
from ..models import CameraConfig

log = logging.getLogger(__name__)

# go2rtc version this app is known to run cleanly with on Android/Termux.
#
# go2rtc built for GOOS=linux crashes with SIGSYS whenever it spawns a
# subprocess (e.g. its ffmpeg fallback) on this platform: Android's seccomp
# filter kills the process instead of returning ENOSYS for the `faccessat2`
# and `pidfd_open` syscalls Go's os/exec has used since Go 1.20/1.21. Every
# go2rtc release with ONVIF support (v1.5.0+) is built with Go 1.20+, so it
# is affected. go2rtc v1.0.0 (2023-01-20) predates that Go toolchain and does
# not hit this — fetch it with scripts/fetch_go2rtc.sh (default version).
# This is *not* a hard requirement (a go2rtc rebuilt with GOOS=android, or
# one running on a non-Android host, works fine at any version) — we only
# warn if the running binary doesn't match. This app also resolves ONVIF
# stream URIs itself (see _resolve_onvif_urls below) and never hands go2rtc
# an onvif:// scheme, so go2rtc's own (missing, on v1.0.0) ONVIF support
# isn't needed either.
KNOWN_GOOD_VERSION = "1.0.0"


class Go2RTCManager:
    def __init__(self):
        self._proc: asyncio.subprocess.Process | None = None
        self._cfg = None
        self._watchdog_task: asyncio.Task | None = None

    def _get_cfg(self) -> Go2RTCConfig:
        if self._cfg is None:
            self._cfg = get_config().go2rtc
        return self._cfg

    async def _resolve_onvif_urls(self, cam: CameraConfig) -> tuple[str, str]:
        """Ask the camera itself for its RTSP URLs via ONVIF GetStreamUri.

        We deliberately never hand go2rtc an onvif:// stream and let *it* do
        this resolution — that's what triggers go2rtc's crash (see
        KNOWN_GOOD_VERSION above). The app owns ONVIF resolution and passes
        go2rtc a plain rtsp:// URL either way, regardless of go2rtc version.

        Falls back to the last-known main_stream_rtsp/sub_stream_rtsp cached
        in config.yaml (e.g. from the "Add camera" ONVIF probe dialog) if the
        live call fails, so a transient camera/network hiccup at pynvr
        startup doesn't take the stream down entirely.
        """
        try:
            client = ONVIFClient(cam.host, cam.onvif_port, cam.username, cam.password)
            await client.connect()
            profiles = await client.get_profiles()
            by_token = {p["token"]: p["rtsp_url"] for p in profiles}
            main = by_token.get(cam.main_stream_profile) or (profiles[0]["rtsp_url"] if profiles else "")
            # sub_stream_profile can be legitimately blank (e.g. a dialog save
            # while a fresh profile probe hadn't loaded — see onvif_dialog.js)
            # even though we still have a perfectly good cached sub_stream_rtsp.
            # Don't let a missing token silently drop a working sub stream.
            sub = (by_token.get(cam.sub_stream_profile) if cam.sub_stream_profile else None) or cam.sub_stream_rtsp
            if main:
                return main, sub
            log.warning("ONVIF probe for %s (%s) returned no usable stream URI", cam.name, cam.host)
        except Exception as e:
            log.warning("ONVIF stream URI resolution failed for %s (%s): %s", cam.name, cam.host, e)
        if cam.main_stream_rtsp:
            log.info("Using cached RTSP URL for %s (ONVIF probe unavailable)", cam.name)
        return cam.main_stream_rtsp, cam.sub_stream_rtsp

    async def _build_go2rtc_config(self, cameras: list[CameraConfig]) -> dict:
        cfg = self._get_cfg()
        streams: dict[str, str] = {}
        for cam in cameras:
            if not cam.enabled:
                continue
            if cam.connection_type == "rtsp":
                streams[cam.id] = cam.rtsp_url
                continue
            main_rtsp, sub_rtsp = await self._resolve_onvif_urls(cam)
            if not main_rtsp:
                log.error(
                    "No RTSP URL available for camera %s (%s) — ONVIF probe failed and "
                    "no cached URL in config; skipping this camera's go2rtc stream",
                    cam.name, cam.host,
                )
                continue
            streams[cam.id] = main_rtsp
            if sub_rtsp:
                streams[f"{cam.id}_sub"] = sub_rtsp
        return {
            "api":    {"listen": f":{cfg.api_port}"},
            "rtsp":   {"listen": f":{cfg.rtsp_port}"},
            "webrtc": {"listen": f":{cfg.webrtc_port}"},
            "streams": streams,
        }

    async def _write_config(self, cameras: list[CameraConfig]) -> None:
        cfg = self._get_cfg()
        config_path = Path(cfg.config_path)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        built = await self._build_go2rtc_config(cameras)
        with open(config_path, "w") as f:
            yaml.dump(built, f, default_flow_style=False)
        log.debug("Wrote go2rtc config to %s", config_path)

    def _resolve_binary(self) -> str | None:
        from ..config import _config_path
        binary = self._get_cfg().binary
        p = Path(binary)
        if p.is_absolute():
            if p.exists():
                return binary
            # Configured path is gone — fall back to the bare filename in PATH
            found = shutil.which(p.name)
            if found:
                log.warning("go2rtc not found at '%s', using '%s' from PATH instead", binary, found)
            return found
        config_dir = Path(os.environ.get("CONFIG_PATH", _config_path)).resolve().parent
        for base in (config_dir, config_dir.parent):
            candidate = base / binary
            if candidate.exists():
                return str(candidate)
        local = Path.cwd() / binary
        if local.exists():
            return str(local)
        return shutil.which(binary)

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def _pump_output(self, stream: asyncio.StreamReader, level: int) -> None:
        """Read lines from go2rtc's stdout/stderr and forward them to our logger.

        Without this, the subprocess's PIPE buffers just sit there unread (and
        can eventually fill up and stall the child), and we never see go2rtc's
        own diagnostics for why it exited.
        """
        try:
            while True:
                line = await stream.readline()
                if not line:
                    break
                log.log(level, "go2rtc: %s", line.decode(errors="replace").rstrip())
        except Exception:
            log.debug("go2rtc output pump stopped", exc_info=True)

    async def _launch(self) -> bool:
        """Start the go2rtc process (config must already be written). Returns True on success."""
        binary = self._resolve_binary()
        if not binary:
            log.warning("go2rtc binary '%s' not found, skipping", self._get_cfg().binary)
            return False
        cfg = self._get_cfg()
        self._proc = await asyncio.create_subprocess_exec(
            binary, "-config", cfg.config_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        log.info("go2rtc started (pid=%d)", self._proc.pid)
        asyncio.create_task(self._pump_output(self._proc.stdout, logging.INFO))
        asyncio.create_task(self._pump_output(self._proc.stderr, logging.WARNING))
        await self._wait_ready()
        return True

    async def start(self, cameras: list[CameraConfig]) -> None:
        await self._write_config(cameras)
        await self._launch()

    async def _wait_ready(self, timeout: float = 10.0) -> None:
        cfg = self._get_cfg()
        url = f"http://localhost:{cfg.api_port}/api"
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            try:
                async with httpx.AsyncClient(timeout=2.0) as http:
                    resp = await http.get(url)
                    if resp.status_code < 500:
                        log.info("go2rtc API is ready")
                        self._check_version(resp)
                        return
            except Exception:
                pass
            await asyncio.sleep(0.5)
        log.warning("go2rtc did not become ready within %.0fs", timeout)

    def _check_version(self, ready_response: httpx.Response) -> None:
        try:
            version = ready_response.json().get("version")
        except Exception:
            return
        if version and version != KNOWN_GOOD_VERSION:
            log.warning(
                "go2rtc reports version %s, not the known-good %s pinned for this "
                "deployment. If streams start crash-looping with 'rc=2' / SIGSYS in "
                "the pumped stderr, that's the Android/Termux seccomp bug — see "
                "KNOWN_GOOD_VERSION at the top of pynvr/streaming/go2rtc.py.",
                version, KNOWN_GOOD_VERSION,
            )

    async def watchdog_loop(self, get_cameras: Callable[[], Awaitable[list[CameraConfig]]]) -> None:
        while True:
            await asyncio.sleep(20)
            if self._proc is None:
                continue  # binary was never found
            if self._proc.returncode is not None:
                log.warning("go2rtc exited (rc=%s), restarting", self._proc.returncode)
                cameras = await get_cameras()
                await self._write_config(cameras)
                await self._launch()

    def start_watchdog(self, get_cameras: Callable[[], Awaitable[list[CameraConfig]]]) -> None:
        self._watchdog_task = asyncio.create_task(self.watchdog_loop(get_cameras))

    def stop_watchdog(self) -> None:
        if self._watchdog_task:
            self._watchdog_task.cancel()
            self._watchdog_task = None

    async def stop(self) -> None:
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except TimeoutError:
                self._proc.kill()
            log.info("go2rtc stopped")
        self._proc = None

    async def update_streams(self, cameras: list[CameraConfig]) -> None:
        await self._write_config(cameras)
        if self._proc and self._proc.returncode is None:
            # This used to send SIGHUP to reload go2rtc's config live — that's
            # a real go2rtc feature, but only in versions new enough to install
            # a SIGHUP handler for it. KNOWN_GOOD_VERSION (pinned for the
            # Android SIGSYS bug — see its comment above) predates that: with
            # no handler installed, the OS's default SIGHUP disposition just
            # terminates the process. That's the "go2rtc exited (rc=-1)"
            # you'll see in logs after every camera add/edit — -1 is
            # -signal.SIGHUP, not a mystery crash. A full stop+relaunch is
            # slower (briefly drops every stream, not just the changed one)
            # but actually works, and is no worse than what SIGHUP was
            # silently doing anyway (an uncontrolled crash, only recovered on
            # the watchdog's next 20s tick).
            await self.stop()
            await self._launch()

    def get_stream_url(self, camera_id: str, stream_type: str = "hls") -> str:
        cfg = self._get_cfg()
        match stream_type:
            case "webrtc":
                return f"http://localhost:{cfg.api_port}/stream.html?src={camera_id}"
            case "rtsp":
                return f"rtsp://localhost:{cfg.rtsp_port}/{camera_id}"
            case _:
                return f"http://localhost:{cfg.api_port}/stream.m3u8?src={camera_id}"

    async def get_streams_status(self) -> dict:
        cfg = self._get_cfg()
        url = f"http://localhost:{cfg.api_port}/api/streams"
        try:
            async with httpx.AsyncClient(timeout=3.0) as http:
                resp = await http.get(url)
                return resp.json()
        except Exception:
            return {}


go2rtc_manager = Go2RTCManager()
