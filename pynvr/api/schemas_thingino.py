"""Request bodies for the Thingino-specific API (router_thingino.py)."""

from typing import Any

from pydantic import BaseModel


class CredentialsRequest(BaseModel):
    api_key: str


class NightModeRequest(BaseModel):
    enabled: bool


class IRLedRequest(BaseModel):
    on: bool


class IRCutRequest(BaseModel):
    day: bool  # True = filter IN (color/day), False = filter OUT (IR/night)


class GPIORequest(BaseModel):
    pins: dict[str, int | str]  # e.g. {"ir_led": 1} or {"white": "t"} for toggle


class LEDRequest(BaseModel):
    on: bool


class ImagingRequest(BaseModel):
    updates: dict[str, Any]   # param → value in camera's native scale (from GET /thingino/image)


class IMPUpdateRequest(BaseModel):
    updates: dict[str, Any]


class MotionConfigRequest(BaseModel):
    enabled: bool | None = None
    sensitivity: int | None = None        # 1–5
    cooldown_time: int | None = None      # seconds between re-triggers
    send2email: bool | None = None
    send2ftp: bool | None = None
    send2telegram: bool | None = None
    roi: str | None = None                # "WIDTHxHEIGHTxX_OFFSETxY_OFFSET"


class MotorMoveRequest(BaseModel):
    x: int = 0      # relative steps: positive = right
    y: int = 0      # relative steps: positive = up
    speed: int = 100  # 0–100


class MotorPresetRequest(BaseModel):
    id: int  # preset index


class StreamConfigRequest(BaseModel):
    stream: int = 0            # 0 = main stream, 1 = sub stream
    codec: str | None = None   # h264 | h265
    width: int | None = None
    height: int | None = None
    fps: int | None = None
    bitrate: int | None = None
    gop: int | None = None
