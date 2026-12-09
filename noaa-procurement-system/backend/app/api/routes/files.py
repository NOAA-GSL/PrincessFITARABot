"""File download route — serves files under OUTPUT_DIR with traversal protection."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app import identity
from app.config import Settings, get_settings

router = APIRouter()


@router.get("/files/{file_path:path}")
async def download_file(
    file_path: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Serve a file under OUTPUT_DIR. Rejects any path that resolves outside OUTPUT_DIR."""
    base = Path(settings.OUTPUT_DIR).resolve()

    # Catch ValueError (NUL bytes) and OSError (extreme paths) from resolve()
    # in addition to the relative_to check that detects traversal.
    try:
        candidate = (base / file_path).resolve()
        relative = candidate.relative_to(base)
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="Invalid file path")

    # Ownership is decided from where the path really points: a request that
    # starts inside one package and climbs into another is judged as the other.
    if user is not None and not identity.is_admin(user, settings):
        parts = relative.parts
        inside_package = len(parts) >= 3 and parts[0] == "packages"
        if not inside_package or not identity.package_allowed(parts[1], user, settings):
            raise HTTPException(status_code=404, detail="File not found")

    try:
        found = candidate.is_file()
    except OSError:                         # a name too long to be any file's
        found = False
    if not found:
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path=candidate, filename=candidate.name)
