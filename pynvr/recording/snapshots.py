import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from ..config import get_config
from ..models import SnapshotFile

log = logging.getLogger(__name__)

_FILENAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})\.jpg$")


class SnapshotManager:
    def snap_dir(self, camera_id: str) -> Path:
        cfg = get_config().recording
        return Path(cfg.path) / camera_id / "snapshots"

    async def save(self, camera_id: str, server_port: int) -> bool:
        """Fetch snapshot from pyNVR and persist to disk. Returns True on success."""
        try:
            url = f"http://localhost:{server_port}/api/cameras/{camera_id}/snapshot"
            async with httpx.AsyncClient(timeout=8.0) as http:
                resp = await http.get(url)
                if resp.status_code != 200 or not resp.content:
                    return False
            snap_dir = self.snap_dir(camera_id)
            snap_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.utcnow().strftime("%Y-%m-%d_%H-%M-%S")
            path = snap_dir / f"{ts}.jpg"
            path.write_bytes(resp.content)
            log.debug("Snapshot saved: %s", path)
            return True
        except Exception as e:
            log.debug("Snapshot save failed for %s: %s", camera_id[:8], e)
            return False

    def list_snapshots(self, camera_id: str, date: str | None = None) -> list[SnapshotFile]:
        snap_dir = self.snap_dir(camera_id)
        if not snap_dir.exists():
            return []
        results = []
        for f in sorted(snap_dir.glob("*.jpg"), reverse=True):
            m = _FILENAME_RE.match(f.name)
            if not m:
                continue
            file_date, file_time = m.group(1), m.group(2)
            if date and file_date != date:
                continue
            try:
                taken_at = datetime.strptime(f"{file_date}_{file_time}", "%Y-%m-%d_%H-%M-%S")
                results.append(SnapshotFile(
                    filename=f.name,
                    camera_id=camera_id,
                    date=file_date,
                    taken_at=taken_at,
                    size_bytes=f.stat().st_size,
                    # Root-relative on purpose — see the matching comment in
                    # recording/engine.py's list_recordings().
                    url=f"api/snapshots/{camera_id}/{f.name}",
                ))
            except Exception:
                continue
        return results

    def list_dates(self, camera_id: str) -> list[str]:
        snap_dir = self.snap_dir(camera_id)
        if not snap_dir.exists():
            return []
        dates: set[str] = set()
        for f in snap_dir.glob("*.jpg"):
            m = _FILENAME_RE.match(f.name)
            if m:
                dates.add(m.group(1))
        return sorted(dates)

    def cleanup(self) -> None:
        cfg = get_config().recording
        if cfg.retention_days <= 0:
            return
        base = Path(cfg.path)
        cutoff = datetime.utcnow() - timedelta(days=cfg.retention_days)
        for cam_dir in base.iterdir():
            snap_dir = cam_dir / "snapshots"
            if not snap_dir.is_dir():
                continue
            for f in list(snap_dir.glob("*.jpg")):
                m = _FILENAME_RE.match(f.name)
                if not m:
                    continue
                try:
                    dt = datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y-%m-%d_%H-%M-%S")
                    if dt < cutoff:
                        f.unlink()
                        log.info("Deleted old snapshot: %s", f)
                except Exception:
                    continue


snapshot_manager = SnapshotManager()
