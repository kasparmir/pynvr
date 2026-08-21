from fastapi import APIRouter

from ..config import AppConfig, get_config, save_config

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
async def get_settings():
    return get_config().model_dump()


@router.put("")
async def put_settings(data: dict):
    old_cfg = get_config()
    data.setdefault("cameras", [c.model_dump() for c in old_cfg.cameras])
    cfg = AppConfig.model_validate(data)
    save_config(cfg)
    return cfg.model_dump()
