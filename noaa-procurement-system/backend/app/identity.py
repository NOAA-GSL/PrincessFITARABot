"""Sign-in awareness for a shared deployment. With IDENTITY_HEADER unset nothing here restricts anything."""
import errno
import json
import logging
import os
import re
import unicodedata
from pathlib import Path

from fastapi import Depends, HTTPException, Request

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

# The two answers of the filesystem that say there is nothing under a name. Every
# other error says only that the name could not be looked at just now (the disk
# or the network share answered with an error): what is there is then not known.
NOT_THERE = (FileNotFoundError, NotADirectoryError)
# Errors that no later look will clear: a name too long to be any file's, a link that leads round in a circle.
NO_FILE_EVER = (errno.ENAMETOOLONG, errno.ELOOP)
CANNOT_READ = "What is stored could not be read just now. Try again shortly."


class CannotReadError(HTTPException):
    """A stored record could not be read just now: whose it is, and whether it is there, is not known.

    An HTTP 503 for whichever route asked. Nobody is told "not found" for
    a record that is there, nothing is decided as if it were not, and
    nothing is written: the route ends here.
    """

    def __init__(self) -> None:
        super().__init__(status_code=503, detail=CANNOT_READ)


def cannot_read(error: OSError) -> CannotReadError:
    """The answer to an error of the disk or the share, for a route to raise. The error's type is logged, only that."""
    logger.warning("A stored record could not be read just now (%s)", type(error).__name__)     # type only
    return CannotReadError()


_cannot_read = cannot_read


def is_there(path: Path) -> bool:
    """Whether there is something under the path, links followed.

    Only the filesystem saying that nothing is there makes it False (a
    link that leads nowhere, or round in a circle, leads to nothing):
    ``Path.exists()`` answers False to every error from Python 3.13 on,
    and raises some of them before. A path that cannot be looked at just
    now raises ``CannotReadError``.
    """
    try:
        os.stat(path)
    except NOT_THERE:
        return False
    except OSError as e:
        if e.errno in NO_FILE_EVER:
            return False
        raise cannot_read(e) from None
    return True


def is_taken(path: Path) -> bool:
    """Whether the name is taken, by a file, a folder or a link, wherever a link leads.

    Only the filesystem saying that nothing is under the name makes it
    free: ``os.path.lexists`` answers False to every error. A name that
    cannot be looked at just now raises ``CannotReadError``.
    """
    try:
        os.lstat(path)
    except NOT_THERE:
        return False
    except OSError as e:
        if e.errno == errno.ENAMETOOLONG:
            return False
        raise _cannot_read(e) from None
    return True


def current_user(request: Request, settings: Settings = Depends(get_settings)) -> str | None:
    """The signed-in email, or None when identity is off."""
    if not settings.IDENTITY_HEADER:
        return None
    email = (request.headers.get(settings.IDENTITY_HEADER) or "").strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="Not signed in")
    return email


def is_admin(user: str | None, settings: Settings) -> bool:
    return user is not None and user in {a.strip().lower() for a in settings.ADMIN_EMAILS}


def owner_of(record: dict | None) -> str | None:
    """A record's owner as ``current_user`` would give it, or None when it has none.

    Not every owner was written from a sign-in header (the service API writes
    them too), so the stored text is trimmed and lower-cased before it is compared.
    """
    owner = record.get("owner_email") if isinstance(record, dict) else None
    return (owner.strip().lower() or None) if isinstance(owner, str) else None


SERVICE_MADE = "service"


def made_by_service(record: dict | None) -> bool:
    """Whether the workflow app made this intake (through /api/service).

    The stamp is written only there. An intake without it - one made in the
    wizard, or written before the stamp existed - is not the workflow app's.
    """
    return isinstance(record, dict) and record.get("source") == SERVICE_MADE


RESERVED = "That number is reserved for purchase requests made in the workflow app."


def reserved_for_service(intake_id: object, settings: Settings) -> bool:
    """Whether the id begins as the workflow app's references do (SERVICE_REFERENCE_PREFIX; unset = none do).

    The wizard starts nothing new under such a number: the workflow app hands
    them out in sequence, so the next one could otherwise be taken in advance.
    Letter case is ignored, as a file name's may be.
    """
    prefix = (settings.SERVICE_REFERENCE_PREFIX or "").strip().lower()
    return bool(prefix) and isinstance(intake_id, str) and intake_id.lower().startswith(prefix)


def can_access(record: dict | None, user: str | None, settings: Settings) -> bool:
    """Identity off: everyone. Otherwise the owner and admins; a record with no owner is admins-only."""
    if user is None or is_admin(user, settings):
        return True
    return owner_of(record) == user


# Quote ids are made here (a UUID's 32 hex digits; earlier ones are its first 8); nothing else is one.
_QUOTE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

# An id is the middle of longer file names (intake-{id}.json and the temporary
# file it is written through, estimate-{id}.lock, pkg-{id}.zip), and a file
# name holds 255 bytes. Longer than this and no record can be stored under it.
MAX_NAME_BYTES = 200


def _separators(sep: str, altsep: str | None) -> frozenset[str]:
    """What splits a path here, and NUL. "/" always: ids also travel in URLs."""
    return frozenset({"/", "\x00", sep, altsep or sep})


# A backslash is an ordinary character in a file name where it does not split
# a path, and records made with one in their number must stay reachable. Where
# it does split a path it is refused like "/".
_SEPARATORS = _separators(os.sep, os.altsep)


def plain_name(value: object) -> bool:
    """Whether an id can safely be one file or directory name: a record could be stored under it.

    Ids arrive in URLs, request bodies and stored records. One that is empty,
    is ``.`` or ``..``, or holds a path separator or a NUL would name something
    other than the record it claims to be; one that is too long, or is not
    text that can be written down, names nothing at all. Requisition numbers
    are free text and become intake and package ids, so anything else is
    allowed here. A NEW number is held to more: see ``new_intake_id_ok``.
    """
    if not isinstance(value, str) or value in ("", ".", "..") or any(c in value for c in _SEPARATORS):
        return False
    try:
        return len(value.encode()) <= MAX_NAME_BYTES
    except UnicodeEncodeError:              # half of a surrogate pair, from a JSON escape
        return False


def new_intake_id_ok(value: object) -> bool:
    """Whether a new intake may be given this id (its requisition number, made into one name).

    More than ``plain_name`` asks of an id that already exists: no backslash
    (a path separator on some systems), no control character (the number is
    printed in documents, file names and logs), and short enough that its
    package's id is a plain name too.
    """
    return (plain_name(value) and plain_name(f"pkg-{value}") and "\\" not in value
            and not any(unicodedata.category(c) == "Cc" for c in value))


def package_name(value: object) -> bool:
    """Whether an id can be a package's: one plain name that does not start with a dot.

    Package ids are made here as ``pkg-{intake id}``. The folders kept beside
    the packages (what generation is building, and packages moved aside for an
    administrator) start with a dot, and are nobody's package whatever they hold.
    """
    return plain_name(value) and not value.startswith(".")


def quote_id_ok(value: object) -> bool:
    return isinstance(value, str) and _QUOTE_ID.fullmatch(value) is not None


def _read(path: Path) -> dict | None:
    """The record in the file, or None when there is no file or it holds no record.

    "No file" is taken only from the filesystem saying so. A file that is
    there and cannot be read just now raises ``CannotReadError``: read as
    "no record", its owner was told that it does not exist, and whatever
    was decided next was decided as if nothing were there.
    """
    try:
        text = path.read_text()
    except (*NOT_THERE, IsADirectoryError):     # a folder under the name is no file, now or later
        return None
    except OSError as e:
        if e.errno in NO_FILE_EVER:
            return None
        raise _cannot_read(e) from None
    except ValueError:                          # not text, or a NUL in the name
        return None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def intake_record(intake_id: str, settings: Settings) -> dict | None:
    if not plain_name(intake_id):
        return None
    return _read(Path(settings.OUTPUT_DIR) / "sessions" / f"intake-{intake_id}.json")


def package_record(package_id: str, settings: Settings) -> dict | None:
    if not package_name(package_id):
        return None
    return _read(Path(settings.OUTPUT_DIR) / "packages" / package_id / "package.json")


def quote_record(quote_id: str, settings: Settings) -> dict | None:
    if not quote_id_ok(quote_id):
        return None
    return _read(Path(settings.OUTPUT_DIR) / "quote-analysis" / f"{quote_id}.json")


def without_id(detail: str, value: object) -> str:
    """A route's "not found" with the id taken off its end, for an id that failed the rules for one.

    Such an id names nothing that could exist, so repeating it tells the
    person nothing, and it may be text that cannot be sent back at all.
    """
    return detail.removesuffix(f": {value}") if isinstance(value, str) else detail


def guard_intake(intake_id: str, user: str | None, settings: Settings, detail: str) -> None:
    """Stop with the route's own "not found" unless this person may see the intake.

    Called by the route itself, after the request has been validated, with the
    ``detail`` that route gives for an intake that does not exist. Someone
    else's intake and a missing one then answer the same in every case - same
    status, same body, same validation errors first - so nothing tells which
    requisition numbers are in use. Identity off: nothing is checked.
    """
    # An id that cannot be a file name is no intake's, sign-in or not: the same
    # answer, before anything tries to open a file by it, and without the id.
    if not plain_name(intake_id):
        raise HTTPException(status_code=404, detail=without_id(detail, intake_id))
    if not intake_allowed(intake_id, user, settings):
        raise HTTPException(status_code=404, detail=detail)


def package_allowed(package_id: str, user: str | None, settings: Settings) -> bool:
    if not package_name(package_id):
        return False
    if user is None or is_admin(user, settings):
        return True
    pkg = package_record(package_id, settings)
    if pkg is None:
        # Nothing says whose it is. A package that is not there at all is left to
        # the route's own 404; a directory without a readable record is for
        # administrators.
        return not is_taken(Path(settings.OUTPUT_DIR) / "packages" / package_id)
    # The owner written at generation decides. The intake's id is its requisition
    # number, which can be freed and used again by someone else; the package made
    # for the earlier intake stays with the person it was made for.
    stamped = owner_of(pkg)
    if stamped:
        return stamped == user
    # No owner on the package: it follows its intake. One that names no intake
    # is for administrators, whoever owns an intake with an empty id.
    intake_id = pkg.get("intake_id")
    if not intake_id or not isinstance(intake_id, str):
        return False
    return can_access(intake_record(intake_id, settings), user, settings)


def intake_allowed(intake_id: str, user: str | None, settings: Settings) -> bool:
    """Whether this person may be shown what belongs to the intake: it must exist and be theirs.

    Identity off and administrators: always.
    """
    if user is None or is_admin(user, settings):
        return True
    record = intake_record(intake_id, settings)
    return record is not None and can_access(record, user, settings)


def left_behind_by_another(intake_id: str, user: str, settings: Settings) -> bool:
    """Whether a package or a quote made for an earlier intake of this id is not provably this person's.

    Deleting an intake leaves its package and quotes. Whoever then creates an
    intake with the same number would be handed them.
    """
    base = Path(settings.OUTPUT_DIR)
    package_id = f"pkg-{intake_id}"
    if is_taken(base / "packages" / package_id) and owner_of(package_record(package_id, settings)) != user:
        return True
    # Listed by asking the filesystem: a listing that failed is not a folder with no quotes in it.
    try:
        names = sorted(os.listdir(base / "quote-analysis"))
    except NOT_THERE:
        names = []
    except OSError as e:
        raise _cannot_read(e) from None
    for name in names:
        if not name.endswith(".json"):
            continue
        quote = _read(base / "quote-analysis" / name)
        if quote is not None and quote.get("intake_id") == intake_id and owner_of(quote) != user:
            return True
    return False


def guard_package(package_id: str, user: str | None, settings: Settings, detail: str) -> None:
    """As ``guard_intake``, for a package."""
    if not package_name(package_id):
        raise HTTPException(status_code=404, detail=without_id(detail, package_id))
    if not package_allowed(package_id, user, settings):
        raise HTTPException(status_code=404, detail=detail)


def guard_quote(quote_id: str, user: str | None, settings: Settings, detail: str) -> None:
    """As ``guard_intake``, for a quote: it must exist and be this person's."""
    if not quote_id_ok(quote_id):           # no quote's id, sign-in or not: not repeated either
        raise HTTPException(status_code=404, detail=without_id(detail, quote_id))
    if user is None or is_admin(user, settings):
        return
    record = quote_record(quote_id, settings)
    if record is None or not can_access(record, user, settings):
        raise HTTPException(status_code=404, detail=detail)


def require_admin(user: str | None = Depends(current_user), settings: Settings = Depends(get_settings)) -> None:
    if user is not None and not is_admin(user, settings):
        raise HTTPException(status_code=403, detail="Only an administrator can change this")
