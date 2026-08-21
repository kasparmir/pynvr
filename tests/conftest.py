import pytest

from pynvr import config as config_module


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path, monkeypatch):
    """Every test gets its own config file and a clean in-memory config
    singleton, so tests can't see state left behind by another test."""
    monkeypatch.delenv("CONFIG_PATH", raising=False)
    config_module._config = None
    config_module._config_path = str(tmp_path / "config.yaml")
    yield tmp_path
    config_module._config = None
    config_module._config_path = "config/config.yaml"
