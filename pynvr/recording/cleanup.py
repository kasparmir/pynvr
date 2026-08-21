import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path

from ..config import get_config

log = logging.getLogger(__name__)

_REC_RE  = __import__('re').compile(r"^(\d{4}-\d{2}-\d{2})_\d{2}-\d{2}-\d{2}\.mp4$")
_SNAP_RE = __import__('re').compile(r"^(\d{4}-\d{2}-\d{2})_\d{2}-\d{2}-\d{2}\.jpg$")


async def cleanup_loop() -> None:
    while True:
        await asyncio.sleep(3600)
        await run_cleanup()


async def run_cleanup() -> None:
    cfg = get_config().recording
    if cfg.retention_days <= 0:
        return
    base = Path(cfg.path)
    if not base.exists():
        return
    cutoff = datetime.utcnow() - timedelta(days=cfg.retention_days)
    removed = 0

    for cam_dir in base.iterdir():
        if not cam_dir.is_dir():
            continue

        # Video recordings (flat *.mp4 files)
        for f in list(cam_dir.glob("*.mp4")):
            m = _REC_RE.match(f.name)
            if not m:
                continue
            try:
                dt = datetime.strptime(m.group(1), "%Y-%m-%d")
                if dt < cutoff:
                    f.unlink()
                    removed += 1
            except Exception:
                continue

        # Motion snapshots (cam_dir/snapshots/*.jpg)
        snap_dir = cam_dir / "snapshots"
        if snap_dir.is_dir():
            for f in list(snap_dir.glob("*.jpg")):
                m = _SNAP_RE.match(f.name)
                if not m:
                    continue
                try:
                    dt = datetime.strptime(m.group(1), "%Y-%m-%d")
                    if dt < cutoff:
                        f.unlink()
                        removed += 1
                except Exception:
                    continue

    if removed:
        log.info("Cleanup: smazáno %d starých souborů (retence %dd)", removed, cfg.retention_days)
