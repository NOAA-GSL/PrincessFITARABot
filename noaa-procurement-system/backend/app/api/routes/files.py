"""File download route — serves files under OUTPUT_DIR with traversal protection."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.config import Settings, get_settings

router = APIRouter()


@router.get("/files/{file_path:path}")
async def download_file(
    file_path: str,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Serve a file under OUTPUT_DIR. Rejects any path that resolves outside OUTPUT_DIR."""
    base = Path(settings.OUTPUT_DIR).resolve()

    # Catch ValueError (NUL bytes) and OSError (extreme paths) from resolve()
    # in addition to the relative_to check that detects traversal.
    try:
        candidate = (base / file_path).resolve()
        candidate.relative_to(base)
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="Invalid file path")

    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path=candidate, filename=candidate.name)
