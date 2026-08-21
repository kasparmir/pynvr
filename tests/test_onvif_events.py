"""Regression tests for the ONVIF motion-event fixes: parsing straight from the
raw SOAP XML (zeep's typed response fails to deserialize the Topic text — see
onvif_events.py's module docstring), and no longer excluding Thingino cameras
(they do support pull-point events; the old exclusion was working around a bug
in *our* client code, not an actual camera limitation)."""

from lxml import etree

from pynvr.camera.onvif_events import ONVIFMotionManager, _extract_motion_value
from pynvr.models import CameraConfig

# Captured verbatim (values tweaked per-test) from a real Thingino camera's
# PullMessages response.
_NOTIFICATION_MOTION = """
<wsnt:NotificationMessage xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2"
                           xmlns:tt="http://www.onvif.org/ver10/schema">
  <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:VideoSource/MotionAlarm</wsnt:Topic>
  <wsnt:Message>
    <tt:Message UtcTime="2026-08-14T05:32:17Z" PropertyOperation="Initialized">
      <tt:Source>
        <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfigToken"/>
      </tt:Source>
      <tt:Data>
        <tt:SimpleItem Name="IsMotion" Value="true"/>
      </tt:Data>
    </tt:Message>
  </wsnt:Message>
</wsnt:NotificationMessage>
"""

_NOTIFICATION_UNRELATED = """
<wsnt:NotificationMessage xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2"
                           xmlns:tt="http://www.onvif.org/ver10/schema">
  <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:Device/HardwareFailure</wsnt:Topic>
  <wsnt:Message>
    <tt:Message UtcTime="2026-08-14T05:32:17Z" PropertyOperation="Initialized">
      <tt:Source>
        <tt:SimpleItem Name="Source" Value="HardwareId"/>
      </tt:Source>
      <tt:Data>
        <tt:SimpleItem Name="SomethingElse" Value="false"/>
      </tt:Data>
    </tt:Message>
  </wsnt:Message>
</wsnt:NotificationMessage>
"""


def _note(xml: str) -> etree._Element:
    return etree.fromstring(xml.strip().encode())


def test_extract_motion_value_true_from_real_thingino_xml():
    assert _extract_motion_value(_note(_NOTIFICATION_MOTION)) is True


def test_extract_motion_value_false():
    xml = _NOTIFICATION_MOTION.replace('Value="true"', 'Value="false"')
    assert _extract_motion_value(_note(xml)) is False


def test_extract_motion_value_none_when_no_recognized_simple_item():
    assert _extract_motion_value(_note(_NOTIFICATION_UNRELATED)) is None


def test_extract_motion_value_recognizes_cell_motion_detector_topic():
    xml = _NOTIFICATION_MOTION.replace(
        "tns1:VideoSource/MotionAlarm", "tns1:RuleEngine/CellMotionDetector/Motion"
    )
    assert _extract_motion_value(_note(xml)) is True


def _onvif_camera(**overrides) -> CameraConfig:
    defaults = dict(id="cam-1", name="Cam", connection_type="onvif", host="192.0.2.10",
                     enabled=True, motion_detection="onvif")
    defaults.update(overrides)
    return CameraConfig(**defaults)


def test_should_watch_no_longer_excludes_thingino_cameras():
    manager = ONVIFMotionManager()
    assert manager._should_watch(_onvif_camera(thingino=True)) is True


def test_should_watch_requires_onvif_connection_type():
    manager = ONVIFMotionManager()
    cam = _onvif_camera(connection_type="rtsp")
    assert manager._should_watch(cam) is False


def test_should_watch_requires_motion_detection_set_to_onvif():
    manager = ONVIFMotionManager()
    assert manager._should_watch(_onvif_camera(motion_detection="pynvr")) is False
    assert manager._should_watch(_onvif_camera(motion_detection="off")) is False


def test_should_watch_requires_camera_enabled():
    manager = ONVIFMotionManager()
    assert manager._should_watch(_onvif_camera(enabled=False)) is False
