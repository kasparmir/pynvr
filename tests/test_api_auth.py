"""Middleware smoke tests. Uses TestClient without entering it as a context
manager, so FastAPI's lifespan (which would start go2rtc/recording/ONVIF)
never runs — routes still work, only startup/shutdown side effects are
skipped. That's enough here since the middleware itself doesn't depend on
lifespan state."""

from fastapi.testclient import TestClient

from pynvr.config import get_config, save_config
from pynvr.main import app


def test_api_open_by_default(tmp_path):
    client = TestClient(app)
    resp = client.get("/api/cameras")
    assert resp.status_code == 200


def test_api_requires_key_once_configured(tmp_path):
    cfg = get_config()
    cfg.server.api_key = "s3cret"
    save_config(cfg)
    client = TestClient(app)

    no_key = client.get("/api/cameras")
    assert no_key.status_code == 401

    wrong_key = client.get("/api/cameras", headers={"X-API-Key": "nope"})
    assert wrong_key.status_code == 401

    header_ok = client.get("/api/cameras", headers={"X-API-Key": "s3cret"})
    assert header_ok.status_code == 200

    query_ok = client.get("/api/cameras?api_key=s3cret")
    assert query_ok.status_code == 200


def test_non_api_paths_are_never_gated(tmp_path):
    cfg = get_config()
    cfg.server.api_key = "s3cret"
    save_config(cfg)
    client = TestClient(app)

    resp = client.get("/")
    assert resp.status_code != 401
