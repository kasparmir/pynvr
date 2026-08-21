from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, model_validator


class CameraConfig(BaseModel):
    id: str
    name: str
    enabled: bool = True
    connection_type: Literal["onvif", "rtsp"]
    host: str
    port: int = 554
    username: str = ""
    password: str = ""
    rtsp_url: str = ""
    onvif_port: int = 80
    main_stream_profile: str = ""
    sub_stream_profile: str = ""
    # Exactly one PTZ implementation at a time. "onvif": generic ONVIF PTZ
    # commands (see api/router_ptz.py) — the default for every ONVIF camera.
    # "thingino": Thingino's own step-motor API (api/router_thingino.py's
    # motor_* endpoints) — only meaningful (and only offered in the UI) for
    # cameras with thingino=True. "off": no PTZ controls shown anywhere,
    # including Live View (see liveview.js).
    ptz_control: Literal["onvif", "thingino", "off"] = "onvif"
    # "continuous": always recording. "motion": only while motion is active
    #               (see recording/engine.py's on_motion). "off": never.
    recording_mode: Literal["continuous", "motion", "off"] = "continuous"
    # Exactly one motion-detection implementation at a time — never both.
    # "onvif": camera's own on-device detector, pushed via ONVIF pull-point
    #          events (see camera/onvif_events.py).
    # "pynvr": pyNVR's own frame-diff analysis (see motion/detector.py). Also
    #          the only mode person/animal (YOLO) detection runs under, since
    #          that piggybacks on this detector's frame-capture triggers.
    # "off":   no motion detection for this camera.
    motion_detection: Literal["onvif", "pynvr", "off"] = "pynvr"
    motion_sensitivity: float = 0.5
    person_detection_enabled: bool = False
    animal_detection_enabled: bool = False
    motion_snapshot: bool = True   # uložit snapshot při detekci pohybu
    timestamp_overlay: bool = False
    main_stream_rtsp: str = ""
    sub_stream_rtsp: str = ""
    group: str = ""
    thingino: bool = False        # True when Thingino firmware confirmed
    thingino_api_key: str = ""   # X-API-Key from camera Settings page

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_fields(cls, data: Any) -> Any:
        """Pre-refactor config.yaml files (or API callers) may still carry the
        old independent `motion_enabled`/`ondevice_motion_enabled`,
        `recording_enabled`, and `ptz_enabled` booleans — translate those into
        the new single `motion_detection`/`recording_mode`/`ptz_control`
        choices so existing configs keep behaving the way they did before."""
        if isinstance(data, dict):
            if "motion_detection" not in data:
                if data.get("ondevice_motion_enabled"):
                    data["motion_detection"] = "onvif"
                elif data.get("motion_enabled") is False:
                    data["motion_detection"] = "off"
                # else: leave the "pynvr" default (covers motion_enabled=True/absent)

            # recording_enabled used to be the master gate regardless of mode —
            # an explicit False always meant "off", no matter what recording_mode
            # said. recording_mode itself is unchanged/reused as the new field.
            if data.get("recording_enabled") is False:
                data["recording_mode"] = "off"

            if "ptz_control" not in data and "ptz_enabled" in data:
                if not data.get("ptz_enabled"):
                    data["ptz_control"] = "off"
                elif data.get("thingino"):
                    # Old behavior unconditionally gave thingino cameras the
                    # motor UI whenever ptz_enabled was True — preserve that
                    # for existing configs rather than silently switching them
                    # to generic ONVIF PTZ (which they likely never used).
                    data["ptz_control"] = "thingino"
                # else: leave the "onvif" default (non-thingino, ptz_enabled=True)
        return data


class CameraStatus(BaseModel):
    id: str
    online: bool
    streaming: bool
    recording: bool
    motion: bool = False
    motion_source: str = ""   # "pynvr" | "onvif" | ""
    person_detected: bool = False
    animal_detected: bool = False
    last_seen: datetime | None
    snapshot_url: str
    stream_urls: dict


class CameraWithStatus(BaseModel):
    config: CameraConfig
    status: CameraStatus


class PTZCommand(BaseModel):
    action: Literal["move", "stop", "preset", "home"]
    pan: float = 0.0
    tilt: float = 0.0
    zoom: float = 0.0
    preset_token: str = ""
    speed: float = 0.5


class PTZPreset(BaseModel):
    token: str
    name: str


class RecordingFile(BaseModel):
    filename: str
    camera_id: str
    date: str
    started_at: datetime
    duration_seconds: int | None
    size_bytes: int
    url: str


class SnapshotFile(BaseModel):
    filename: str
    camera_id: str
    date: str
    taken_at: datetime
    size_bytes: int
    url: str


class DiscoveredCamera(BaseModel):
    host: str
    onvif_port: int
    name: str
    hardware: str = ""
    xaddr: str = ""
