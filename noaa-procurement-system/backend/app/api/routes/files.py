"""File download route — serves files under OUTPUT_DIR with traversal protection."""
import errno
import logging
import os
import stat
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app import identity
from app.api.routes.packages import NOT_THERE, READY, current_record, real_path
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
router = APIRouter()
CANNOT_READ = "The file could not be read just now. Try again shortly."


def _kept_for_the_app(parts: tuple[str, ...]) -> bool:
    """Whether a path under OUTPUT_DIR names something inside a package's folder that is not served.

    The first two parts name the package (or, for an administrator, one of the
    folders kept beside the packages): below that, ``package.json`` at any
    depth and every name that starts with a dot.
    """
    if len(parts) < 3 or parts[0] != "packages":
        return False
    return parts[-1] == "package.json" or any(part.startswith(".") for part in parts[2:])


def _of_a_package_that_is_not_ready(base: Path, parts: tuple[str, ...]) -> bool:
    """Whether a path under OUTPUT_DIR names something in the folder of a package that is not ready as it stands.

    A package's folder holds files from its first good generation on, but
    they are its documents only while its record says it is ready: after a
    publish that failed or died part-way they are of two generations, and
    the record lists none of them. While a ready package is generated again
    they are still the earlier package's. A folder with no record that can
    be read is judged by who is asking alone, as before; so are the folders
    kept beside the packages, which are nobody's package. Raises the
    ``OSError`` when the record cannot be read just now: that is not a
    folder without a record, whose files would be served.
    """
    if len(parts) < 3 or parts[0] != "packages" or not identity.package_name(parts[1]):
        return False
    record = current_record(base / "packages" / parts[1])
    if record is None:
        return False
    status = record.get("status")
    return not (isinstance(status, str) and status in READY)


def _really(path: Path) -> Path:
    """Where the path really leads, every link on the way followed.

    A path under which the filesystem says there is nothing, or that no
    file could have (a name too long, a link that leads round in a circle),
    comes back as far as it can be followed, the rest as it was written:
    it is then judged like any other, and found to be a file that is not
    there. ``os.path.realpath`` is asked, not ``Path.resolve()``, which
    before Python 3.13 raises RuntimeError for such a link.

    So does a path into a place the server may not enter
    (``PermissionError``): it is followed no further. Asking again changes
    nothing about it, and what it names cannot be served: outside the
    output directory it is refused as any address outside it, and inside
    it the look at the file itself says that it cannot be read.

    Any other error of the disk or the share raises the 503 of this route:
    a link that could not be looked at would otherwise stay in the path as
    it was written, as if it were no link.
    """
    try:
        real = real_path(path)
    except OSError as e:
        if not isinstance(e, PermissionError) and e.errno not in (errno.ENAMETOOLONG, errno.ELOOP):
            logger.warning("Where a file's address leads could not be looked at just now (%s)", type(e).__name__)
            raise HTTPException(status_code=503, detail=CANNOT_READ) from None
        real = None
    return real if real is not None else Path(os.path.realpath(path))


@router.get("/files/{file_path:path}")
def download_file(
    file_path: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Serve a file under OUTPUT_DIR. Rejects any path that resolves outside OUTPUT_DIR."""
    # Where a path really points is asked link by link (see _really). A link
    # that cannot be looked at just now ends the request with a 503: left as
    # it was written, the output directory's own address and the file's could
    # come out differently, and a file inside it be refused as one outside.
    base = _really(Path(settings.OUTPUT_DIR))

    # Catch ValueError (NUL bytes) and OSError (extreme paths) from realpath()
    # in addition to the relative_to check that detects traversal.
    try:
        candidate = _really(base / file_path)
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

    # The same answer for a file of a package that is not ready (the ZIP
    # included: see packages.download_package). Asked last of the refusals, and
    # only of a path that is inside a package's folder.
    # A record or a file that cannot be looked at just now (the disk or the
    # network share answered with an error) is said to be that: neither a
    # file that is not there, nor one of a folder without a record.
    try:
        if _of_a_package_that_is_not_ready(base, relative.parts):
            raise HTTPException(status_code=404, detail="File not found")
        found = stat.S_ISREG(os.stat(candidate).st_mode)
    except NOT_THERE:
        found = False
    except OSError as e:
        # A name too long to be any file's and a link that leads round in a circle: no file, at any time.
        if e.errno not in (errno.ENAMETOOLONG, errno.ELOOP):
            logger.warning("A file could not be looked at just now (%s)", type(e).__name__)     # type only
            raise HTTPException(status_code=503, detail=CANNOT_READ) from None
        found = False
    if not found:
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path=candidate, filename=candidate.name)
