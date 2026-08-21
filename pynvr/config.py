import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from .models import CameraConfig


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8080
    api_key: str = ""  # if set, all /api/* requests must send it (X-API-Key header or ?api_key=)


class Go2RTCConfig(BaseModel):
    binary: str = "go2rtc"
    config_path: str = "data/go2rtc.yaml"
    api_port: int = 1984
    rtsp_port: int = 8554
    webrtc_port: int = 8555


class RecordingConfig(BaseModel):
    enabled: bool = True
    segment_seconds: int = 900
    retention_days: int = 7
    path: str = "data/recordings"


class AppConfig(BaseModel):
    # extra="allow": preserve top-level keys we don't model yet (e.g. "ha") so
    # save_config() round-trips them instead of silently deleting them. Bit us
    # once already — config.yaml's `ha:` block (MQTT broker settings) would
    # vanish the first time anyone saved Settings from the UI.
    model_config = ConfigDict(extra="allow")

    server: ServerConfig = ServerConfig()
    go2rtc: Go2RTCConfig = Go2RTCConfig()
    recording: RecordingConfig = RecordingConfig()
    cameras: list[CameraConfig] = []


_config: AppConfig | None = None
_config_path: str = "config/config.yaml"


def load_config(path: str | None = None) -> AppConfig:
    global _config, _config_path
    if path:
        _config_path = path
    cfg_path = os.environ.get("CONFIG_PATH", _config_path)
    if Path(cfg_path).exists():
        with open(cfg_path) as f:
            data = yaml.safe_load(f) or {}
        _config = AppConfig.model_validate(data)
    else:
        _config = AppConfig()
    return _config


def get_config() -> AppConfig:
    global _config
    if _config is None:
        _config = load_config()
    return _config


def save_config(cfg: AppConfig) -> None:
    global _config, _config_path
    cfg_path = os.environ.get("CONFIG_PATH", _config_path)
    Path(cfg_path).parent.mkdir(parents=True, exist_ok=True)
    with open(cfg_path, "w") as f:
        yaml.dump(cfg.model_dump(), f, default_flow_style=False, allow_unicode=True)
    _config = cfg
