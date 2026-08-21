import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..camera.registry import registry
from ..recording.snapshots import snapshot_manager

router = APIRouter(prefix="/api/snapshots", tags=["snapshots"])


@router.get("/{camera_id}/dates")
async def list_snapshot_dates(camera_id: str):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    return snapshot_manager.list_dates(camera_id)


@router.get("/{camera_id}")
async def list_snapshots(camera_id: str, date: str | None = None):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    return [s.model_dump() for s in snapshot_manager.list_snapshots(camera_id, date)]


@router.get("/{camera_id}/{filename}")
async def get_snapshot(camera_id: str, filename: str):
    path = snapshot_manager.snap_dir(camera_id) / filename
    if not path.exists():
        raise HTTPException(404, "Snapshot not found")
    return FileResponse(str(path), media_type="image/jpeg", filename=filename)


@router.delete("/{camera_id}/{filename}")
async def delete_snapshot(camera_id: str, filename: str):
    path = snapshot_manager.snap_dir(camera_id) / filename
    if not path.exists():
        raise HTTPException(404, "Snapshot not found")
    os.remove(path)
    return {"ok": True}
