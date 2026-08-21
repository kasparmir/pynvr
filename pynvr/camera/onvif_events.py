"""
ONVIF pull-point event subscription for camera-native (on-device) motion detection.

Logic:
  - camera.motion_detection == "onvif" → this module drives motion via the camera's own events.
    Mutually exclusive with pyNVR frame-diff (motion_detection == "pynvr") — exactly one
    implementation runs per camera at a time (see CameraConfig.motion_detection).

Works for Thingino/prudynt-t as well as standard cameras — an earlier version of this
module excluded Thingino, on the belief that its firmware didn't implement pull-point
events. That was wrong: `GetServiceCapabilities()` reports `WSPullPointSupport: True`,
and a real subscription + PullMessages against a Thingino camera returns proper
`tns1:VideoSource/MotionAlarm` / `IsMotion` events. The actual problem was in *this*
client: `zeep_client.create_type("CreatePullPointSubscription"/"PullMessages")` raises
`zeep.exceptions.LookupError` for these operations (a namespace-resolution bug in the
bundled ONVIF WSDL handling — it looks the element up under the wrong namespace,
`.../wsrf/rw-2` instead of the events WSDL's own). Passing the request params as a
plain dict instead of `create_type()` sidesteps it and works.

Separately, zeep also failed to deserialize the `<wsnt:Topic>` element's text content
(mixed simple-content-with-attribute) — `topic._value_1` came back `None` even though
the raw SOAP XML clearly has e.g. `<wsnt:Topic Dialect="...">tns1:VideoSource/MotionAlarm
</wsnt:Topic>`. So message parsing here works off the raw SOAP envelope (captured via a
zeep HistoryPlugin) with lxml/XPath instead of trusting zeep's typed response objects
for the notification content.
"""

import asyncio
import logging

from lxml import etree
from onvif import ONVIFCamera
from zeep.plugins import HistoryPlugin
from zeep.transports import Transport

from ..models import CameraConfig

log = logging.getLogger(__name__)

_NS = {
    "wsnt": "http://docs.oasis-open.org/wsn/b-2",
    "tt": "http://www.onvif.org/ver10/schema",
}

# ONVIF topic fragments that indicate motion events (case-sensitive)
_MOTION_KEYWORDS = (
    "MotionAlarm",
    "CellMotionDetector",
    "MotionRegionDetector",
    "MotionDetection",
)

# SimpleItem name variants that carry the boolean motion state
_MOTION_VALUE_NAMES = {"ismotion", "state", "value", "alarm", "motion", "active"}

_POLL_TIMEOUT_XML = "PT5S"       # ONVIF server holds connection up to 5 s waiting for events
_RENEWAL_THRESHOLD_SEC = 50 * 60  # renew subscription before its 1 h expiry
_ERROR_RETRY_SEC = 30.0
_MAX_MESSAGES = 100

# zeep's Transport defaults operation_timeout to None (no timeout at all) for
# actual SOAP calls — only the WSDL fetch itself has a default timeout. A
# camera whose ONVIF firmware doesn't properly implement WS-BaseNotification
# (accepts the TCP connection but never replies to CreatePullPointSubscription,
# or PullMessages) hangs this watcher's background task forever: no
# "subscribed" log line, no error, no retry — it just silently never detects
# motion again. 15s gives PullMessages' 5s server-side long-poll (see
# _POLL_TIMEOUT_XML) generous network/processing margin while still recovering
# from a genuinely unresponsive camera within a bounded time via _run_loop's
# normal except/retry path.
_OPERATION_TIMEOUT_SEC = 15.0


class ONVIFMotionWatcher:
    """
    Polls a single camera's ONVIF pull-point subscription for motion alarms.
    Calls on_motion(camera_id, is_motion: bool) on every state change.

    Camera-firmware quirks handled:
    - pull-point address may equal the main service address
    - motion topic seen in practice: tns1:VideoSource/MotionAlarm,
      tns1:RuleEngine/CellMotionDetector/Motion
    - SimpleItem name is "IsMotion" (checked case-insensitively)
    - subscription address is in _value_1 (zeep wrapper) — this one deserializes fine
    """

    def __init__(self, cam: CameraConfig, on_motion):
        self._cam = cam
        self._on_motion = on_motion   # async (camera_id: str, is_motion: bool)
        self._task: asyncio.Task | None = None
        self.motion_state: bool = False

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    def start(self) -> None:
        self._task = asyncio.create_task(
            self._run_loop(), name=f"onvif-motion-{self._cam.id[:8]}"
        )

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    # ── Main loop ──────────────────────────────────────────────────────────────

    async def _run_loop(self) -> None:
        while True:
            try:
                await self._watch_session()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning(
                    "ONVIF motion[%s] session error: %s — retry in %ds",
                    self._cam.name, e, int(_ERROR_RETRY_SEC),
                )
                await asyncio.sleep(_ERROR_RETRY_SEC)

    async def _watch_session(self) -> None:
        """One subscription session: connect → subscribe → poll until renewal needed."""
        loop = asyncio.get_running_loop()

        # Connect (blocking zeep/WSDL work in thread pool)
        onvif_cam: ONVIFCamera = await loop.run_in_executor(None, self._connect)
        event_svc = await loop.run_in_executor(None, onvif_cam.create_events_service)

        # Create pull-point subscription. Params passed as a plain dict, NOT via
        # event_svc.create_type("CreatePullPointSubscription") — that raises
        # zeep.exceptions.LookupError (see module docstring). The dict form lets
        # zeep resolve the operation's own request schema instead, which works.
        sub_resp = await loop.run_in_executor(
            None, lambda: event_svc.CreatePullPointSubscription({"InitialTerminationTime": "PT1H"})
        )

        # Override xaddr for pull-point service with the returned subscription URL
        sub_addr = _subscription_address(sub_resp)
        if sub_addr:
            onvif_cam.xaddrs[
                "http://www.onvif.org/ver10/events/wsdl/PullPointSubscription"
            ] = sub_addr
            log.info("ONVIF motion[%s] subscribed → %s", self._cam.name, sub_addr)
        else:
            log.info("ONVIF motion[%s] subscribed (no explicit pull-point URL)", self._cam.name)

        pullpoint_svc = await loop.run_in_executor(None, onvif_cam.create_pullpoint_service)

        # Capture the raw SOAP response — zeep's typed PullMessages response fails to
        # deserialize the Topic element's text (see module docstring), so we parse the
        # actual XML ourselves instead of trusting the zeep response object for it.
        history = HistoryPlugin()
        pullpoint_svc.zeep_client.plugins.append(history)

        session_start = loop.time()

        while True:
            if loop.time() - session_start > _RENEWAL_THRESHOLD_SEC:
                log.debug("ONVIF motion[%s] renewing subscription", self._cam.name)
                return  # outer loop will reconnect

            # PullMessages blocks on the server for up to POLL_TIMEOUT_XML seconds.
            # Same create_type() issue as the subscription call — use a dict.
            await loop.run_in_executor(
                None,
                lambda: pullpoint_svc.PullMessages(
                    {"MessageLimit": _MAX_MESSAGES, "Timeout": _POLL_TIMEOUT_XML}
                ),
            )
            envelope = history.last_received["envelope"]
            await self._process_messages(envelope)

    def _connect(self) -> ONVIFCamera:
        return ONVIFCamera(
            self._cam.host,
            self._cam.onvif_port,
            self._cam.username,
            self._cam.password,
            transport=Transport(operation_timeout=_OPERATION_TIMEOUT_SEC),
        )

    # ── Message processing ─────────────────────────────────────────────────────

    async def _process_messages(self, envelope: etree._Element) -> None:
        """Parse NotificationMessages straight from the raw SOAP envelope — see
        module docstring for why we don't use zeep's typed response here."""
        for note in envelope.findall(".//wsnt:NotificationMessage", _NS):
            topic_el = note.find("wsnt:Topic", _NS)
            topic = (topic_el.text or "").strip() if topic_el is not None else ""
            if not topic:
                continue
            if not any(kw in topic for kw in _MOTION_KEYWORDS):
                log.debug("ONVIF motion[%s] ignoring topic: %s", self._cam.name, topic)
                continue

            is_motion = _extract_motion_value(note)
            if is_motion is None:
                log.debug("ONVIF motion[%s] topic %s — could not parse value", self._cam.name, topic)
                continue

            if is_motion != self.motion_state:
                self.motion_state = is_motion
                log.info(
                    "ONVIF motion[%s] %s (topic=%s)",
                    self._cam.name, "DETECTED" if is_motion else "cleared", topic,
                )
                asyncio.create_task(self._on_motion(self._cam.id, is_motion))


# ── Manager ───────────────────────────────────────────────────────────────────

class ONVIFMotionManager:
    """
    Manages per-camera ONVIFMotionWatcher instances.

    Starts a watcher for every ONVIF camera with motion_detection == "onvif".
    """

    def __init__(self):
        self._watchers: dict[str, ONVIFMotionWatcher] = {}
        self._on_motion = None

    def set_motion_callback(self, cb) -> None:
        """cb must be async (camera_id: str, is_motion: bool)."""
        self._on_motion = cb

    def _should_watch(self, cam: CameraConfig) -> bool:
        return (
            cam.enabled
            and cam.connection_type == "onvif"
            and cam.motion_detection == "onvif"
        )

    async def start_camera(self, cam: CameraConfig) -> bool:
        """Start ONVIF motion watcher if conditions are met. Returns True if started."""
        if not self._on_motion:
            return False
        await self.stop_camera(cam.id)
        if not self._should_watch(cam):
            return False
        watcher = ONVIFMotionWatcher(cam, self._on_motion)
        watcher.start()
        self._watchers[cam.id] = watcher
        log.info("ONVIF motion watcher started for %s", cam.name)
        return True

    async def stop_camera(self, camera_id: str) -> None:
        watcher = self._watchers.pop(camera_id, None)
        if watcher:
            watcher.stop()
            log.debug("ONVIF motion watcher stopped for %s", camera_id)

    async def start_all(self, cameras: list[CameraConfig]) -> None:
        for cam in cameras:
            await self.start_camera(cam)

    def stop_all(self) -> None:
        for w in self._watchers.values():
            w.stop()
        self._watchers.clear()

    def get_motion_state(self, camera_id: str) -> bool:
        w = self._watchers.get(camera_id)
        return w.motion_state if w else False

    def is_watching(self, camera_id: str) -> bool:
        return camera_id in self._watchers


onvif_motion_manager = ONVIFMotionManager()


# ── Parsing helpers ───────────────────────────────────────────────────────────

def _subscription_address(sub_resp) -> str:
    """Extract the pull-point URL from a CreatePullPointSubscription response."""
    try:
        ref = sub_resp.SubscriptionReference
        addr = ref.Address
        # zeep wraps element text content in _value_1
        val = getattr(addr, "_value_1", None)
        if val:
            return str(val).strip()
        return str(addr).strip()
    except Exception:
        return ""


def _extract_motion_value(note: etree._Element) -> bool | None:
    """
    Parse the motion boolean from a NotificationMessage's Data section, straight
    from the raw SOAP XML (see module docstring for why: zeep's typed response
    doesn't reliably deserialize this content for every camera).

    Handles multiple firmware styles:
    - Standard: Data/SimpleItem[@Name='IsMotion']/@Value
    - Thingino/prudynt-t: same, with Name='IsMotion'
    - Some cameras use 'State', 'Value', or 'Alarm'
    """
    for item in note.findall(".//tt:Data/tt:SimpleItem", _NS):
        name = (item.get("Name") or "").lower()
        if name not in _MOTION_VALUE_NAMES:
            continue
        val = item.get("Value")
        if val is None:
            continue
        return val.lower() in ("true", "1", "yes", "on", "active")
    return None
