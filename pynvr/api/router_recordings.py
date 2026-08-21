import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..camera.registry import registry
from ..recording.engine import recording_engine

router = APIRouter(prefix="/api/recordings", tags=["recordings"])


@router.get("/{camera_id}")
async def list_recordings(camera_id: str, date: str | None = None):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    files = recording_engine.list_recordings(camera_id, date)
    return [f.model_dump() for f in files]


@router.get("/{camera_id}/dates")
async def list_dates(camera_id: str):
    cam = await registry.get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    return recording_engine.list_dates(camera_id)


@router.get("/{camera_id}/{filename}")
async def download_recording(camera_id: str, filename: str):
    file_path = recording_engine._cam_dir(camera_id) / filename
    if not file_path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(str(file_path), media_type="video/mp4", filename=filename)


@router.delete("/{camera_id}/{filename}")
async def delete_recording(camera_id: str, filename: str):
    file_path = recording_engine._cam_dir(camera_id) / filename
    if not file_path.exists():
        raise HTTPException(404, "File not found")
    os.remove(file_path)
    return {"ok": True}
