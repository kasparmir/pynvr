"""CameraConfig.motion_detection replaced the old independent motion_enabled /
ondevice_motion_enabled booleans with a single mutually-exclusive choice,
recording_mode absorbed the old recording_enabled gate the same way, and
ptz_control replaced ptz_enabled with a 3-way onvif/thingino/off choice. These
tests lock in the migration that keeps pre-refactor config.yaml files (and any
API caller still sending the old keys) behaving the same way."""

from pynvr.models import CameraConfig


def _camera(**overrides) -> CameraConfig:
    defaults = dict(id="cam-1", name="Cam", connection_type="onvif", host="192.0.2.10")
    defaults.update(overrides)
    return CameraConfig(**defaults)


def test_default_motion_detection_is_pynvr():
    assert _camera().motion_detection == "pynvr"


def test_legacy_ondevice_motion_enabled_migrates_to_onvif():
    cam = _camera(ondevice_motion_enabled=True)
    assert cam.motion_detection == "onvif"


def test_legacy_ondevice_wins_over_legacy_motion_enabled_when_both_present():
    # Matches how the real config on the phone looked right after we first
    # turned ondevice on: motion_enabled was still True from before.
    cam = _camera(motion_enabled=True, ondevice_motion_enabled=True)
    assert cam.motion_detection == "onvif"


def test_legacy_motion_enabled_false_migrates_to_off():
    cam = _camera(motion_enabled=False)
    assert cam.motion_detection == "off"


def test_legacy_motion_enabled_true_migrates_to_pynvr_default():
    cam = _camera(motion_enabled=True)
    assert cam.motion_detection == "pynvr"


def test_explicit_motion_detection_is_not_overridden_by_legacy_keys():
    # New field wins outright if present, regardless of any legacy keys
    # a caller might still also send.
    cam = _camera(motion_detection="off", motion_enabled=True, ondevice_motion_enabled=True)
    assert cam.motion_detection == "off"


def test_default_recording_mode_is_continuous():
    assert _camera().recording_mode == "continuous"


def test_legacy_recording_enabled_false_forces_off_regardless_of_mode():
    cam = _camera(recording_enabled=False, recording_mode="motion")
    assert cam.recording_mode == "off"


def test_legacy_recording_enabled_true_leaves_recording_mode_as_given():
    cam = _camera(recording_enabled=True, recording_mode="motion")
    assert cam.recording_mode == "motion"


def test_recording_mode_off_is_a_first_class_value():
    cam = _camera(recording_mode="off")
    assert cam.recording_mode == "off"


def test_default_ptz_control_is_onvif():
    assert _camera().ptz_control == "onvif"


def test_legacy_ptz_enabled_false_migrates_to_off():
    cam = _camera(ptz_enabled=False)
    assert cam.ptz_control == "off"


def test_legacy_ptz_enabled_true_on_thingino_migrates_to_thingino():
    # Old behavior unconditionally gave thingino cameras the motor UI whenever
    # ptz_enabled was True — preserve that instead of switching them to
    # generic ONVIF PTZ, which they likely never used.
    cam = _camera(ptz_enabled=True, thingino=True)
    assert cam.ptz_control == "thingino"


def test_legacy_ptz_enabled_true_on_non_thingino_migrates_to_onvif():
    cam = _camera(ptz_enabled=True, thingino=False)
    assert cam.ptz_control == "onvif"


def test_explicit_ptz_control_is_not_overridden_by_legacy_ptz_enabled():
    cam = _camera(ptz_control="off", ptz_enabled=True, thingino=True)
    assert cam.ptz_control == "off"
