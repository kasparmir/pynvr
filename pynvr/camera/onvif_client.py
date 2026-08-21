import asyncio
import logging
from urllib.parse import urlparse

from onvif import ONVIFCamera
from zeep.transports import Transport

from ..models import DiscoveredCamera, PTZPreset

log = logging.getLogger(__name__)

# See the matching comment in camera/onvif_events.py — zeep's Transport has no
# default timeout on SOAP operation calls, so an unresponsive camera would
# otherwise hang whatever request triggered this (probing, PTZ, presets)
# indefinitely instead of failing visibly.
_OPERATION_TIMEOUT_SEC = 10.0


class ONVIFClient:
    def __init__(self, host: str, port: int, username: str, password: str):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self._cam: ONVIFCamera | None = None
        self._media = None
        self._ptz = None
        self._profiles: list[dict] = []
        self._ptz_token: str | None = None

    async def connect(self) -> None:
        loop = asyncio.get_event_loop()
        self._cam = await loop.run_in_executor(
            None,
            lambda: ONVIFCamera(
                self.host, self.port, self.username, self.password,
                transport=Transport(operation_timeout=_OPERATION_TIMEOUT_SEC),
            ),
        )
        self._media = await loop.run_in_executor(None, self._cam.create_media_service)
        try:
            self._ptz = await loop.run_in_executor(None, self._cam.create_ptz_service)
        except Exception:
            self._ptz = None

    def _run(self, fn):
        return asyncio.get_event_loop().run_in_executor(None, fn)

    async def get_profiles(self) -> list[dict]:
        profiles = await self._run(self._media.GetProfiles)
        result = []
        for p in profiles:
            try:
                req = self._media.create_type("GetStreamUri")
                req.ProfileToken = p.token
                req.StreamSetup = {
                    "Stream": "RTP-Unicast",
                    "Transport": {"Protocol": "RTSP"},
                }
                uri_resp = await self._run(lambda r=req: self._media.GetStreamUri(r))
                rtsp_url = uri_resp.Uri
                if self.username:
                    parsed = urlparse(rtsp_url)
                    rtsp_url = parsed._replace(
                        netloc=f"{self.username}:{self.password}@{parsed.hostname}:{parsed.port or 554}"
                    ).geturl()
            except Exception:
                rtsp_url = ""
            result.append({"token": p.token, "name": p.Name, "rtsp_url": rtsp_url})
        self._profiles = result
        return result

    async def get_snapshot_url(self) -> str:
        if not self._profiles:
            await self.get_profiles()
        if not self._profiles:
            return ""
        try:
            req = self._media.create_type("GetSnapshotUri")
            req.ProfileToken = self._profiles[0]["token"]
            resp = await self._run(lambda r=req: self._media.GetSnapshotUri(r))
            return resp.Uri
        except Exception as e:
            log.debug("get_snapshot_url failed: %s", e)
            return ""

    async def get_device_info(self) -> dict:
        info = await self._run(self._cam.devicemgmt.GetDeviceInformation)
        return {
            "make": getattr(info, "Manufacturer", ""),
            "model": getattr(info, "Model", ""),
            "firmware": getattr(info, "FirmwareVersion", ""),
        }

    async def get_ptz_presets(self) -> list[PTZPreset]:
        if not self._ptz:
            return []
        token = await self._get_ptz_token()
        if not token:
            return []
        try:
            req = self._ptz.create_type("GetPresets")
            req.ProfileToken = token
            presets = await self._run(lambda r=req: self._ptz.GetPresets(r))
            return [PTZPreset(token=p.token, name=p.Name or p.token) for p in presets]
        except Exception as e:
            log.debug("get_ptz_presets failed: %s", e)
            return []

    async def _get_ptz_token(self) -> str | None:
        """Profile token for PTZ calls, fetched (and cached on this client
        instance) via a bare GetProfiles — deliberately NOT the heavier
        get_profiles() above, which also resolves a GetStreamUri per profile
        (one extra network round trip each) that PTZ has no use for at all.
        Combined with router_ptz.py caching the ONVIFClient itself across
        requests, this means a connected camera's *first* PTZ action pays for
        one GetProfiles call and every action after that is just the actual
        PTZ operation — previously every single move/stop/preset/home call
        reconnected from scratch AND re-resolved stream URIs, which measured
        multiple seconds to tens of seconds per call end-to-end (see
        router_ptz.py's module docstring)."""
        if self._ptz_token:
            return self._ptz_token
        if self._profiles:  # already resolved by a prior get_profiles() call
            self._ptz_token = self._profiles[0]["token"]
            return self._ptz_token
        try:
            profiles = await self._run(self._media.GetProfiles)
            if profiles:
                self._ptz_token = profiles[0].token
                return self._ptz_token
        except Exception as e:
            log.debug("PTZ profile token fetch failed: %s", e)
        return None

    async def ptz_continuous_move(self, pan: float, tilt: float, zoom: float, speed: float) -> None:
        if not self._ptz:
            return
        token = await self._get_ptz_token()
        if not token:
            return
        req = self._ptz.create_type("ContinuousMove")
        req.ProfileToken = token
        req.Velocity = {
            "PanTilt": {"x": pan * speed, "y": tilt * speed},
            "Zoom": {"x": zoom * speed},
        }
        await self._run(lambda r=req: self._ptz.ContinuousMove(r))

    async def ptz_stop(self) -> None:
        if not self._ptz:
            return
        token = await self._get_ptz_token()
        if not token:
            return
        req = self._ptz.create_type("Stop")
        req.ProfileToken = token
        req.PanTilt = True
        req.Zoom = True
        await self._run(lambda r=req: self._ptz.Stop(r))

    async def ptz_go_to_preset(self, token: str) -> None:
        if not self._ptz:
            return
        profile_token = await self._get_ptz_token()
        if not profile_token:
            return
        req = self._ptz.create_type("GotoPreset")
        req.ProfileToken = profile_token
        req.PresetToken = token
        await self._run(lambda r=req: self._ptz.GotoPreset(r))

    async def ptz_go_to_home(self) -> None:
        if not self._ptz:
            return
        token = await self._get_ptz_token()
        if not token:
            return
        req = self._ptz.create_type("GotoHomePosition")
        req.ProfileToken = token
        await self._run(lambda r=req: self._ptz.GotoHomePosition(r))

    # ── Capabilities & attributes ──────────────────────────────────────────────

    async def get_capabilities(self) -> dict:
        """Return ONVIF capabilities dict (which services the device supports)."""
        try:
            caps = await self._run(self._cam.devicemgmt.GetCapabilities)
            return _serialize(caps)
        except Exception as e:
            log.debug("GetCapabilities failed: %s", e)
            return {"error": str(e)}

    async def get_all_attributes(self) -> dict:
        """
        Comprehensive attribute scan over all ONVIF services the camera supports.
        Every section is attempted independently; failures are stored as {"error": "..."}.
        Designed for maximum compatibility with Thingino/prudynt-t and standard cameras.
        """
        loop = asyncio.get_event_loop()
        attrs: dict = {}

        # ── Device management ──
        attrs["device_info"] = await _safe(self._run(self._cam.devicemgmt.GetDeviceInformation))
        attrs["capabilities"] = await _safe(self._run(self._cam.devicemgmt.GetCapabilities))
        attrs["scopes"] = await _safe(self._run(self._cam.devicemgmt.GetScopes))
        attrs["system_time"] = await _safe(self._run(self._cam.devicemgmt.GetSystemDateAndTime))
        attrs["network_interfaces"] = await _safe(self._run(self._cam.devicemgmt.GetNetworkInterfaces))
        attrs["dns"] = await _safe(self._run(self._cam.devicemgmt.GetDNS))
        attrs["ntp"] = await _safe(self._run(self._cam.devicemgmt.GetNTP))
        attrs["hostname"] = await _safe(self._run(self._cam.devicemgmt.GetHostname))
        attrs["services"] = await _safe(self._run(
            lambda: self._cam.devicemgmt.GetServices({"IncludeCapability": False})
        ))

        # ── Media ──
        attrs["video_sources"] = await _safe(self._run(self._media.GetVideoSources))
        attrs["video_encoder_configs"] = await _safe(self._run(self._media.GetVideoEncoderConfigurations))
        attrs["profiles"] = await _safe(self._run(self._media.GetProfiles))

        # audio is optional — many cameras lack it
        attrs["audio_sources"] = await _safe(self._run(self._media.GetAudioSources))
        attrs["audio_encoder_configs"] = await _safe(self._run(self._media.GetAudioEncoderConfigurations))

        # ── Imaging ──
        try:
            imaging = await loop.run_in_executor(None, self._cam.create_imaging_service)
            raw_sources = await _safe(self._run(self._media.GetVideoSources))
            vs_token = _first_token(raw_sources)
            if vs_token:
                req = imaging.create_type("GetImagingSettings")
                req.VideoSourceToken = vs_token
                attrs["imaging_settings"] = await _safe(
                    loop.run_in_executor(None, lambda r=req: imaging.GetImagingSettings(r))
                )
                req2 = imaging.create_type("GetOptions")
                req2.VideoSourceToken = vs_token
                attrs["imaging_options"] = await _safe(
                    loop.run_in_executor(None, lambda r=req2: imaging.GetOptions(r))
                )

                # Move options (OSD, etc.) — Thingino-specific but harmless elsewhere
                try:
                    req3 = imaging.create_type("GetMoveOptions")
                    req3.VideoSourceToken = vs_token
                    attrs["imaging_move_options"] = await _safe(
                        loop.run_in_executor(None, lambda r=req3: imaging.GetMoveOptions(r))
                    )
                except Exception:
                    pass
            else:
                attrs["imaging_settings"] = {"error": "no video source token"}
        except Exception as e:
            attrs["imaging_settings"] = {"error": str(e)}

        # ── PTZ ──
        if self._ptz:
            attrs["ptz_configs"] = await _safe(self._run(self._ptz.GetConfigurations))
            attrs["ptz_config_options"] = await _safe(self._run(self._ptz.GetConfigurationOptions))
            if self._profiles:
                token = self._profiles[0]["token"]
                req = self._ptz.create_type("GetStatus")
                req.ProfileToken = token
                attrs["ptz_status"] = await _safe(
                    self._run(lambda r=req: self._ptz.GetStatus(r))
                )
                req2 = self._ptz.create_type("GetPresets")
                req2.ProfileToken = token
                attrs["ptz_presets"] = await _safe(
                    self._run(lambda r=req2: self._ptz.GetPresets(r))
                )

        # ── Events / motion ──
        try:
            event_svc = await loop.run_in_executor(None, self._cam.create_events_service)
            supported, topics, motion_topics = await self._probe_events(event_svc)
            attrs["events"] = {
                "supported": supported,
                "topics": topics,
                "motion_topics": motion_topics,
            }
        except Exception as e:
            attrs["events"] = {"error": str(e), "supported": False, "topics": [], "motion_topics": []}

        # ── Analytics ──
        try:
            analytics = await loop.run_in_executor(None, self._cam.create_analytics_service)
            if analytics:
                attrs["analytics_modules"] = await _safe(
                    self._run(analytics.GetSupportedAnalyticsModules)
                )
                attrs["analytics_rules"] = await _safe(
                    self._run(analytics.GetSupportedRules)
                )
        except Exception as e:
            attrs["analytics"] = {"error": str(e)}

        # Serialize everything to plain Python objects
        return _serialize(attrs)

    async def probe_motion_support(self) -> bool:
        """
        Quickly check whether this camera supports ONVIF motion events.
        Used at startup to decide whether to launch an ONVIFMotionWatcher.
        """
        try:
            loop = asyncio.get_event_loop()
            event_svc = await loop.run_in_executor(None, self._cam.create_events_service)
            supported, _, _ = await self._probe_events(event_svc)
            return supported
        except Exception:
            return False

    async def _probe_events(self, event_svc) -> tuple[bool, list[str], list[str]]:
        """
        Try GetEventProperties to enumerate topics; fall back to a short subscription probe.
        Returns (supported, all_topics, motion_topics).
        """
        motion_kws = ("MotionAlarm", "CellMotionDetector", "MotionRegion", "MotionDetection")

        # Preferred: GetEventProperties (no subscription needed, fast)
        try:
            props = await self._run(event_svc.GetEventProperties)
            topic_set = getattr(props, "TopicSet", None)
            topics: list[str] = []
            if topic_set:
                _flatten_topic_set(_serialize(topic_set), "", topics)
            motion_topics = [t for t in topics if any(k in t for k in motion_kws)]
            return True, topics, motion_topics
        except Exception as e:
            log.debug("GetEventProperties failed: %s", e)

        # Fallback: try to create a short-lived pull-point subscription
        try:
            req = event_svc.create_type("CreatePullPointSubscription")
            req.InitialTerminationTime = "PT30S"
            resp = await self._run(lambda r=req: event_svc.CreatePullPointSubscription(r))
            if resp is not None:
                return True, [], []
        except Exception as e:
            log.debug("CreatePullPointSubscription probe failed: %s", e)

        return False, [], []


# ── Helpers ───────────────────────────────────────────────────────────────────

def _serialize(obj):
    """Convert zeep objects to plain Python dicts/lists recursively."""
    try:
        from zeep.helpers import serialize_object
        return serialize_object(obj, target_cls=dict)
    except Exception:
        try:
            return str(obj)
        except Exception:
            return None


async def _safe(coro) -> any:
    """Await a coroutine and return its serialized result, or {"error": ...} on failure."""
    try:
        result = await coro
        return _serialize(result)
    except Exception as e:
        return {"error": str(e)}


def _first_token(raw) -> str:
    """Extract the token from the first item of a GetVideoSources-like result."""
    try:
        if isinstance(raw, list) and raw:
            return raw[0].get("token", "") if isinstance(raw[0], dict) else getattr(raw[0], "token", "")
        if isinstance(raw, dict):
            return raw.get("token", "")
        return getattr(raw, "token", "")
    except Exception:
        return ""


def _flatten_topic_set(obj, prefix: str, result: list[str], depth: int = 0) -> None:
    """Recursively walk a serialized TopicSet dict and collect topic path strings."""
    if depth > 10 or obj is None:
        return
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key.startswith("_"):
                continue
            path = f"{prefix}/{key}" if prefix else key
            result.append(path)
            _flatten_topic_set(val, path, result, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _flatten_topic_set(item, prefix, result, depth + 1)


# ── WS-Discovery ──────────────────────────────────────────────────────────────

async def discover_cameras(timeout: float = 5.0) -> list[DiscoveredCamera]:
    try:
        from wsdiscovery import WSDiscovery

        loop = asyncio.get_event_loop()

        def _discover():
            wsd = WSDiscovery()
            wsd.start()
            services = wsd.searchServices(timeout=timeout)
            wsd.stop()
            return services

        services = await loop.run_in_executor(None, _discover)
        seen: set[str] = set()
        cameras = []
        for svc in services:
            for xaddr in svc.getXAddrs():
                parsed = urlparse(xaddr)
                if not parsed.hostname or parsed.hostname in seen:
                    continue
                seen.add(parsed.hostname)
                cameras.append(DiscoveredCamera(
                    host=parsed.hostname,
                    onvif_port=parsed.port or 80,
                    name=svc.getEPR() or parsed.hostname,
                    xaddr=xaddr,
                ))
        return cameras
    except Exception as e:
        log.warning("ONVIF discovery failed: %s", e)
        return []
