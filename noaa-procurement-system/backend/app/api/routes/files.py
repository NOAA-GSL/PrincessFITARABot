"""File download route — serves files under OUTPUT_DIR with traversal protection."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app import identity
from app.config import Settings, get_settings

router = APIRouter()


def _kept_for_the_app(parts: tuple[str, ...]) -> bool:
    """Whether a path under OUTPUT_DIR names something inside a package's folder that is not served.

    The first two parts name the package (or, for an administrator, one of the
    folders kept beside the packages): below that, ``package.json`` at any
    depth and every name that starts with a dot.
    """
    if len(parts) < 3 or parts[0] != "packages":
        return False
    return parts[-1] == "package.json" or any(part.startswith(".") for part in parts[2:])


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

    # A package's record, the note beside it and anything else whose name
    # starts with a dot are the app's own: they say how the package came to be
    # (its generation, what the last error was), and are no document of it.
    # Judged, like ownership, from where the path really points.
    if _kept_for_the_app(relative.parts):
        raise HTTPException(status_code=404, detail="File not found")

    try:
        found = candidate.is_file()
    except OSError:                         # a name too long to be any file's
        found = False
    if not found:
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path=candidate, filename=candidate.name)
