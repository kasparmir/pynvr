from pynvr.config import AppConfig, get_config, load_config, save_config
from pynvr.models import CameraConfig


def _sample_camera(id_="cam-1") -> CameraConfig:
    return CameraConfig(
        id=id_, name="Test cam", connection_type="onvif", host="192.0.2.10",
    )


def test_load_config_missing_file_returns_defaults(tmp_path):
    cfg = load_config(str(tmp_path / "does-not-exist.yaml"))
    assert isinstance(cfg, AppConfig)
    assert cfg.cameras == []
    assert cfg.server.port == 8080


def test_get_config_caches_singleton(tmp_path):
    first = get_config()
    second = get_config()
    assert first is second


def test_save_then_load_round_trips_cameras(tmp_path):
    path = tmp_path / "config.yaml"
    cfg = load_config(str(path))
    cfg.cameras.append(_sample_camera())
    save_config(cfg)

    reloaded = load_config(str(path))
    assert len(reloaded.cameras) == 1
    assert reloaded.cameras[0].id == "cam-1"
    assert reloaded.cameras[0].host == "192.0.2.10"


def test_save_config_updates_the_cached_singleton(tmp_path):
    path = tmp_path / "config.yaml"
    cfg = load_config(str(path))
    cfg.cameras.append(_sample_camera())
    save_config(cfg)

    assert get_config() is cfg
    assert len(get_config().cameras) == 1


def test_unmodeled_top_level_keys_survive_a_save_load_round_trip(tmp_path):
    """Regression test: AppConfig doesn't model every key config.yaml may
    contain (e.g. "ha" for the MQTT integration). Without extra="allow",
    load_config -> save_config used to silently delete those sections the
    first time settings were saved from the UI."""
    path = tmp_path / "config.yaml"
    path.write_text("ha:\n  broker_host: 192.0.2.1\n  password: secret\n")

    cfg = load_config(str(path))
    save_config(cfg)  # simulates PUT /api/settings re-saving the whole config

    reloaded = load_config(str(path))
    assert reloaded.model_dump()["ha"] == {
        "broker_host": "192.0.2.1", "password": "secret",
    }
