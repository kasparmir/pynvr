import asyncio

import pytest

from pynvr.config import load_config
from pynvr.models import CameraConfig
from pynvr.recording.engine import RecordingEngine
from pynvr.streaming.go2rtc import Go2RTCManager


class FakeStderr:
    """Empty async-iterable stand-in for proc.stderr (no output, immediate EOF)."""

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration


class FakeProcess:
    def __init__(self):
        self.stderr = FakeStderr()
        self.returncode = None
        self.terminated = False
        self.killed = False
        self.pid = 4242

    async def wait(self):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15  # SIGTERM, matches the "clean stop" the code expects

    def kill(self):
        self.killed = True


@pytest.fixture
def fake_subprocess(monkeypatch):
    """Replace asyncio.create_subprocess_exec with one returning a FakeProcess,
    and record every command it was invoked with."""
    calls = []

    async def _fake(*cmd, **kwargs):
        calls.append(cmd)
        return FakeProcess()

    monkeypatch.setattr("pynvr.recording.engine.asyncio.create_subprocess_exec", _fake)
    return calls


@pytest.fixture
def go2rtc_running(monkeypatch):
    """go2rtc_manager.is_running is a read-only @property; patch it at class level."""
    monkeypatch.setattr(Go2RTCManager, "is_running", True)


@pytest.fixture
def engine(tmp_path):
    cfg = load_config(str(tmp_path / "config.yaml"))
    cfg.recording.path = str(tmp_path / "recordings")
    return RecordingEngine()


def _camera(recording_mode="continuous") -> CameraConfig:
    return CameraConfig(
        id="cam-1", name="Test cam", connection_type="onvif", host="192.0.2.10",
        recording_mode=recording_mode,
    )


async def test_continuous_camera_starts_ffmpeg_immediately(engine, fake_subprocess, go2rtc_running):
    cam = _camera(recording_mode="continuous")

    await engine.start_camera(cam)

    assert engine.is_recording(cam.id) is True
    assert len(fake_subprocess) == 1
    cmd = fake_subprocess[0]
    assert cmd[0] == "ffmpeg"
    assert any(cam.id in part for part in cmd)  # rtsp source and/or output path reference the camera


async def test_motion_camera_does_not_start_until_triggered(engine, fake_subprocess, go2rtc_running):
    cam = _camera(recording_mode="motion")
    engine._cameras[cam.id] = cam  # normally populated by start_all/start_camera bookkeeping

    await engine.start_camera(cam)

    assert engine.is_recording(cam.id) is False
    assert len(fake_subprocess) == 0


async def test_recording_disabled_camera_never_starts(engine, fake_subprocess, go2rtc_running):
    cam = _camera(recording_mode="off")

    await engine.start_camera(cam)

    assert engine.is_recording(cam.id) is False
    assert len(fake_subprocess) == 0


async def test_motion_start_triggers_ffmpeg(engine, fake_subprocess, go2rtc_running):
    cam = _camera(recording_mode="motion")
    engine._cameras[cam.id] = cam

    await engine.on_motion(cam.id, True)

    assert engine.is_recording(cam.id) is True


async def test_motion_stop_is_delayed_then_stops_recording(engine, fake_subprocess, go2rtc_running, monkeypatch):
    monkeypatch.setattr("pynvr.recording.engine.MOTION_STOP_DELAY_SEC", 0.01)
    cam = _camera(recording_mode="motion")
    engine._cameras[cam.id] = cam
    await engine.on_motion(cam.id, True)
    assert engine.is_recording(cam.id) is True

    await engine.on_motion(cam.id, False)
    assert engine.is_recording(cam.id) is True  # not stopped yet, delay pending

    await asyncio.sleep(0.05)
    assert engine.is_recording(cam.id) is False


async def test_stop_camera_terminates_process(engine, fake_subprocess, go2rtc_running):
    cam = _camera(recording_mode="continuous")
    await engine.start_camera(cam)
    proc = engine._procs[cam.id]

    await engine.stop_camera(cam.id)

    assert proc.terminated is True
    assert engine.is_recording(cam.id) is False
