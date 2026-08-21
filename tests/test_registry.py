import pytest

from pynvr.camera.registry import CameraRegistry
from pynvr.config import load_config


@pytest.fixture
def registry(tmp_path):
    load_config(str(tmp_path / "config.yaml"))
    return CameraRegistry()


async def test_add_persists_camera_and_default_status(registry):
    cam = await registry.add({
        "name": "Front door", "connection_type": "onvif", "host": "192.0.2.1",
    })

    assert cam.id  # uuid assigned
    assert (await registry.get(cam.id)).name == "Front door"
    status = registry.get_status(cam.id)
    assert status is not None
    assert status.online is False
    assert status.snapshot_url == f"/api/cameras/{cam.id}/snapshot"


async def test_update_changes_fields_and_persists(registry):
    cam = await registry.add({
        "name": "Backyard", "connection_type": "onvif", "host": "192.0.2.2",
    })

    updated = await registry.update(cam.id, {"name": "Backyard (renamed)"})

    assert updated.name == "Backyard (renamed)"
    assert (await registry.get(cam.id)).name == "Backyard (renamed)"


async def test_update_unknown_camera_returns_none(registry):
    assert await registry.update("does-not-exist", {"name": "x"}) is None


async def test_delete_removes_camera_and_status(registry):
    cam = await registry.add({
        "name": "Garage", "connection_type": "onvif", "host": "192.0.2.3",
    })

    assert await registry.delete(cam.id) is True
    assert await registry.get(cam.id) is None
    assert registry.get_status(cam.id) is None


async def test_delete_unknown_camera_returns_false(registry):
    assert await registry.delete("does-not-exist") is False


async def test_set_motion_updates_status_in_place(registry):
    cam = await registry.add({
        "name": "Yard", "connection_type": "onvif", "host": "192.0.2.4",
    })

    registry.set_motion(cam.id, True, source="pynvr")

    status = registry.get_status(cam.id)
    assert status.motion is True
    assert status.motion_source == "pynvr"


async def test_set_detections_updates_person_and_animal_flags(registry):
    cam = await registry.add({
        "name": "Yard", "connection_type": "onvif", "host": "192.0.2.5",
    })

    registry.set_detections(cam.id, person=True, animal=False)

    status = registry.get_status(cam.id)
    assert status.person_detected is True
    assert status.animal_detected is False
