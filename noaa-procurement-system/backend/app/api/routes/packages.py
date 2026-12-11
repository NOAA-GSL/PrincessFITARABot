"""Package generation API endpoints."""
import errno
import fcntl
import itertools
import json
import logging
import os
import re
import shutil
import stat
import time
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from app import identity, json_file, package_rules
from app.config import Settings, get_settings
from app.estimates import basis
from app.estimates import store as estimate_store
from app.estimates.merge import EstimateNotReadyError, build_generation_data
from app.estimates.quote_data import load_quote_extracted
from app.intake_migration import migrate_intake
from app.log_detail import error_detail
from app.models import (
    PackageGenerateRequest,
    PackageListResponse,
    PackageResponse,
    PackageStatus,
    SuccessResponse,
)
from app.models.checklist import ChecklistEntry
from app.preparation import store as preparation_store
from app.sourcing import rules as sourcing_rules
from app.sourcing import service as sourcing_service
from app.sourcing import store as sourcing_store

logger = logging.getLogger(__name__)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _sourcing_warnings(base_dir: Path, intake_data: dict) -> list[str]:
    """Sourcing warnings as things stand at generation. Never fails generation.

    Reconciled with the estimate now, in memory: a line added since the
    Sourcing section was last shown still counts, and nothing is written.
    """
    try:
        intake_id = str(intake_data.get("id", ""))
        sourcing = sourcing_service.current_state(base_dir, intake_id, intake_data)
        return sourcing_rules.warnings(intake_data, sourcing)
    except Exception as e:
        # Type only: nothing request-derived may reach the log.
        logger.error("Sourcing warnings unavailable for %s: %s", intake_data.get("id"), type(e).__name__)
        return []

router = APIRouter()

# Kept beside the packages, never served as one (see identity.package_name).
# .building holds a generation until every document has been made. .replaced
# holds packages that were in the way of another person's generation: only an
# administrator can reach them. Of each package only the copy moved there last
# is kept (see prune_replaced).
BUILDING = ".building"
REPLACED = ".replaced"
# How _move_aside names a package's copy: its id, the time, and a count when that name was taken.
# The digits are the ten a time is written in here: no other name is a copy's, whatever else counts as a digit.
ASIDE_NAME = re.compile(r"(?P<id>.+)-(?P<time>[0-9]{8}T[0-9]{12}Z)(?:-(?P<count>[0-9]+))?", re.DOTALL)
# Kept in a package's folder, beside its record, from the moment a generation
# is asked for until it has ended: which generation the package is waiting for
# (a token), for whom, and since when. The record itself is not touched while
# a package that is ready is generated again, so it stays ready until then.
# A generation a preparation asked for ("Prepare this purchase") also says under
# ``preparation`` which run of it that was (see _for_its_preparation).
# Once every document has been made the note also says ``publishing``, and under
# ``before`` what stood in the folder, just before the first move, under each
# name about to be moved in (see _fingerprint): from then on the note itself
# tells a publish that has moved nothing yet from one that has.
PENDING = ".pending.json"
# A package that can be used as it is: it stays the package while it is generated again.
READY = (PackageStatus.COMPLETED.value, PackageStatus.VALIDATED.value)
# Nothing takes this long to build: a generation asked for this long ago and
# still not ended, and a folder under .building this old, were left by a process that died.
STALE_BUILD_SECONDS = 60 * 60
DID_NOT_FINISH = "The generation did not finish."
# What a record that failed still says about the package: what it is, not what was made.
KEPT_WHEN_FAILED = (
    "id", "intake_id", "requisition_number", "procurement_name", "created_at", "total_amount", "price_basis",
    "purchase_path", "checklist", "owner_email",
)
# What a generation found out about its package, reported with it until the next one has ended.
FOUND_AT_GENERATION = ("validation_issues", "validation_warnings")
# The two answers of the filesystem that say there is nothing under a name. Every
# other error says only that the name could not be looked at just now (the disk
# or the network share answered with an error): what is there is then not known.
# Asked with os.stat / os.lstat and never with Path.exists(), is_file() or
# is_dir(), which from Python 3.13 on answer False to every error.
NOT_THERE = identity.NOT_THERE
# How often the note of a generation is read before the generation gives up on it, and the pause in between.
NOTE_READINGS = 3
NOTE_PAUSE_SECONDS = 0.05
CANNOT_READ = "The package could not be read just now. Try again shortly."
PREPARATION_MOVED_ON = ("The preparation that asked for these documents was replaced or removed before they were "
                        "ready, so they were not kept.")
PREPARATION_FAILED = ("The preparation that asked for these documents ended without a result before they were "
                      "ready, so they were not kept.")
INTAKE_CANNOT_READ = "The intake could not be read just now. Try again shortly."
# What a record says of a generation that failed, for any error whose words are not the application's own.
GENERATION_FAILED = "The documents could not be made ({kind})."


def _is_there(path: Path) -> bool:
    """Whether there is something under the path, links followed. Raises the ``OSError`` when that cannot be told."""
    try:
        os.stat(path)
    except NOT_THERE:
        return False
    return True


def cannot_read(package_id: str, error: OSError) -> HTTPException:
    """The answer when a package's folder cannot be looked at just now: an error, and no word on the package."""
    logger.warning("Package %s could not be read just now (%s)", package_id, type(error).__name__)
    return HTTPException(status_code=503, detail=CANNOT_READ)


@contextmanager
def package_lock(base: Path, package_id: str) -> Iterator[None]:
    """Hold the package's lock: one change to its folder and record at a time.

    Starting a generation, publishing one and removing the package each read
    the record and then act on it. Without the lock a generation could find
    that it is still the latest, and publish after another had started. A
    ``flock`` on a file kept under .building, as the stores do: the backend
    runs with more than one replica. Never taken twice by one caller.
    """
    folder = base / "packages" / BUILDING
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{package_id}.lock", "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


@contextmanager
def _for_its_preparation(base: Path, intake_id: str, run_id: str | None) -> Iterator[None]:
    """Let a generation that a preparation asked for go on only while that run is still the preparation's own.

    ``run_id`` is the run that asked (None when no preparation did: then
    nothing is held and nothing is asked). The preparation's lock is held
    for as long as the block runs, so a newer request for the preparation,
    or its removal, comes wholly before the block (which then does not run:
    ``NotCurrentError``, with nothing changed) or wholly after it. A
    generation is so started, and published, only for the run that is
    current at that moment: one whose preparation has moved on is overtaken
    like one whose package was asked for again (see ``_still_latest``).

    Nor does the block run for a run that has ended as failed (it ran out
    of time, or stopped, with its forms still being made): it gave no
    answers, so its forms would be a package beside a preparation that says
    there is none. A run that ended ready is still served: its forms were
    not waited for, and it says they may be ready shortly.

    A run still stored as pending past the preparation's time limit is
    taken as failed too, as a reader of the preparation is told it is
    (``Preparation.is_stale``): the run has not stored yet that its time
    ran out, or it was stopped and never will.

    Entered with the package's lock already held, never the other way
    round: removing a package removes its preparation under the package's lock.
    """
    if run_id is None:
        yield
        return
    with preparation_store.held(base, intake_id) as current:
        if current is None or current.run_id != run_id:
            raise preparation_store.NotCurrentError(PREPARATION_MOVED_ON)
        if current.status == "failed" or current.is_stale(get_settings().PREPARATION_TIMEOUT_SECONDS):
            raise preparation_store.NotCurrentError(PREPARATION_FAILED)
        yield


def real_path(path: Path) -> Path | None:
    """Where the path really leads, every link followed, or None when the filesystem says nothing is there.

    Any other error is raised as the ``OSError`` it is, a link that leads
    round in a circle included. ``Path.resolve()`` hides the errors it
    meets on the way (what it could not look at stays in the result as it
    was written, and then matches nothing), and before Python 3.13 it
    raises ``RuntimeError`` for such a link.
    """
    try:
        return Path(os.path.realpath(path, strict=True))
    except NOT_THERE:
        return None


def _raise(error: OSError) -> None:
    """For ``os.walk``: a folder that has gone since it was listed is passed over, any other error is raised."""
    if isinstance(error, NOT_THERE):
        return
    raise error


def _newest_change(folder: Path) -> float:
    """When the folder, or anything inside it, was last written. Links are not followed.

    A folder in it that cannot be listed raises the ``OSError``: left out,
    as ``os.walk`` leaves it out by itself, what is newest could be in it.
    One that has gone since it was listed (a PDF conversion removes its own
    as it ends) holds nothing any more, like a file that has gone.
    """
    newest = folder.stat().st_mtime
    for root, dirs, files in os.walk(folder, onerror=_raise):
        for name in dirs + files:
            try:
                newest = max(newest, os.lstat(os.path.join(root, name)).st_mtime)
            except NOT_THERE:           # gone since it was listed; one that cannot be looked at may be new
                continue
    return newest


def sweep_building(base: Path) -> int:
    """Remove what generations that never finished left under packages/.building. Returns how many folders went.

    Called at startup. A generation's folder is removed by the generation
    itself, whatever its outcome; one that is still there long after was left
    by a process that died. A recent one may belong to a generation running
    in another replica and is left alone: its age is that of the newest thing
    in it, since writing a document into it does not change the folder's own
    time. Lock files stay, as in the stores.
    """
    building = base / "packages" / BUILDING
    removed = 0
    try:
        entries = list(building.iterdir())
    except OSError:
        return 0
    cutoff = datetime.now(UTC).timestamp() - STALE_BUILD_SECONDS
    for entry in entries:
        try:
            if entry.is_symlink() or not entry.is_dir() or _newest_change(entry) > cutoff:
                continue
            shutil.rmtree(entry)
            removed += 1
        except OSError as e:
            logger.warning("Could not remove a folder left under %s (%s)", BUILDING, type(e).__name__)
    return removed


def _is_package_dir(base: Path, package_id: str) -> bool:
    """Whether the id names a real directory sitting directly under packages/.

    Asked before anything is removed: the id must be one plain name, and the
    directory must not be "..", one of the dot-folders kept beside the packages,
    or a link that leads somewhere else. Raises the ``OSError`` when the
    place cannot be looked at: that does not say that nothing is there.
    """
    if not identity.package_name(package_id):
        return False
    package_dir = base / "packages" / package_id
    try:
        found = os.lstat(package_dir)       # the name itself: a link is no directory, wherever it leads
    except NOT_THERE:
        return False
    if not stat.S_ISDIR(found.st_mode):
        return False
    real, packages_dir = real_path(package_dir), real_path(base / "packages")
    return real is not None and packages_dir is not None and real.parent == packages_dir


@router.post("/packages/generate", response_model=PackageResponse)
def generate_package(
    request: PackageGenerateRequest,
    background_tasks: BackgroundTasks,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> PackageResponse:
    """Generate a procurement package from intake data, for someone who may see the intake.

    Only FastAPI calls this. Code that starts a generation calls ``start_package``.
    """
    identity.guard_intake(request.intake_id, user, settings, f"Intake not found: {request.intake_id}")
    return start_package(request, background_tasks, settings)


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _move_aside(base: Path, package_id: str) -> None:
    """Move a package out of the way to packages/.replaced/{id}-{time}, whole and unread.

    Called holding the package's lock. The copies of this package moved
    there before are then removed: only the one moved now is kept, whatever
    time the names of the others give (a clock that was ahead once, or
    another replica's, names an earlier copy for a later time).

    The copy is named for a later time than every copy of the package
    already there: the time it is now, or else the time of the latest of
    them with the next count. The order of the names is so the order the
    copies were moved in, and a process that dies between the move and
    the removal leaves start-up (``sweep_replaced``, which goes by the
    names alone) the copy moved last to keep.

    A name that cannot be looked at just now raises
    ``identity.CannotReadError``, before anything has been moved: it is
    not taken to be free. So does a place aside that cannot be listed:
    which name is later than all of them is then not known.
    """
    aside = base / "packages" / REPLACED
    aside.mkdir(parents=True, exist_ok=True)
    try:
        there = _copies_aside(aside, package_id).get(package_id, [])
    except OSError as e:
        raise identity.cannot_read(e) from None
    stamp, first = _stamp(), 0
    if there:
        latest = ASIDE_NAME.fullmatch(there[-1])
        if (latest["time"], int(latest["count"] or 0)) >= (stamp, first):
            stamp, first = latest["time"], int(latest["count"] or 0) + 1
    for count in itertools.count(first):
        target = aside / (f"{package_id}-{stamp}" + (f"-{count}" if count else ""))
        if not identity.is_taken(target):     # never onto a copy moved here before
            break
    os.rename(base / "packages" / package_id, target)
    logger.info("Package %s was made for another owner; moved aside before generating", package_id)
    prune_replaced(base, package_id, keep=target.name)


def _copies_aside(aside: Path, package_id: str | None = None) -> dict[str, list[str]]:
    """The names under .replaced that are a package's copies, by package, each list from the oldest to the latest.

    A copy's name is as ``_move_aside`` made it (``ASIDE_NAME``); anything
    else there is nobody's copy. Ordered by what the name says, not by the
    folder's own times, which a copy or a restore of the output directory
    changes. With ``package_id``, that package's copies only: "pkg-A-B"
    moved aside is no copy of "pkg-A".
    """
    found: dict[str, list[tuple[str, int, str]]] = {}
    for name in os.listdir(aside):
        named = ASIDE_NAME.fullmatch(name)
        if named is None or not identity.package_name(named["id"]):
            continue
        if package_id is not None and named["id"] != package_id:
            continue
        found.setdefault(named["id"], []).append((named["time"], int(named["count"] or 0), name))
    return {of: [name for _, _, name in sorted(copies)] for of, copies in found.items()}


def prune_replaced(base: Path, package_id: str, *, keep: str | None = None) -> int:
    """Remove every copy of the package kept under packages/.replaced but the latest. Returns how many went.

    ``keep`` names the copy that was moved there just now: that one is the
    latest, and is never removed, whatever the other names say. (Should it
    not be among the copies, nothing shows which is the latest, and
    nothing is removed.) Without it, the latest is the one whose name
    gives the latest time.

    Call holding the package's lock: nothing is then being moved there for
    this package. Only real folders directly inside a real ``.replaced``
    are removed, named as this package's copies are: never the package's
    own folder, and never through a link (a link under ``.replaced``'s
    name, or under a copy's, is left as it is; one inside a copy goes with
    the copy, and what it points at stays). A copy that cannot be removed
    is logged and left: it is tried again the next time.
    """
    aside = base / "packages" / REPLACED
    removed = 0
    try:
        if not stat.S_ISDIR(os.lstat(aside).st_mode):
            return 0
        copies = _copies_aside(aside, package_id).get(package_id, [])
    except NOT_THERE:
        return 0
    except OSError as e:
        logger.warning("The copies kept under %s could not be listed (%s)", REPLACED, type(e).__name__)
        return 0
    if keep is None:
        earlier = copies[:-1]
    else:
        earlier = [name for name in copies if name != keep] if keep in copies else []
    for name in earlier:
        try:
            if not stat.S_ISDIR(os.lstat(aside / name).st_mode):
                logger.warning("Under %s, an earlier copy of %s is no folder; it is left", REPLACED, package_id)
                continue
            shutil.rmtree(aside / name)
            removed += 1
        except OSError as e:
            logger.warning("An earlier copy of %s under %s could not be removed (%s)", package_id, REPLACED,
                           type(e).__name__)
    if removed:
        logger.info("Removed %d earlier cop%s of %s from %s", removed, "y" if removed == 1 else "ies", package_id,
                    REPLACED)
    return removed


def sweep_replaced(base: Path) -> int:
    """Leave of each package only its latest copy under packages/.replaced. Returns how many copies went.

    Called at startup, for what was moved there before the rule was kept
    at every move, and for a copy that could not be removed then. Each
    package's lock is taken for its own copies, and only for a package
    that has more than one.
    """
    aside = base / "packages" / REPLACED
    try:
        if not stat.S_ISDIR(os.lstat(aside).st_mode):
            return 0
        several = [of for of, copies in _copies_aside(aside).items() if len(copies) > 1]
    except NOT_THERE:
        return 0
    except OSError as e:
        logger.warning("The copies kept under %s could not be listed (%s)", REPLACED, type(e).__name__)
        return 0
    removed = 0
    for package_id in sorted(several):
        try:
            with package_lock(base, package_id):
                removed += prune_replaced(base, package_id)
        except OSError as e:
            logger.warning("The copies of %s under %s could not be looked through (%s)", package_id, REPLACED,
                           type(e).__name__)
    return removed


def _to_publish(staging: Path) -> list[Path]:
    """What a generation built that goes into the package's folder, the record apart.

    Everything in the folder it was built in, but for a folder whose name
    starts with a dot: the form filler makes one for each PDF conversion
    (``.pdf-…``) and removes it, and one it could not remove is no
    document. Moved in, it would be a folder in the package that no record
    lists. It goes with the rest of what was built and not moved. A file
    is moved in whatever its name: a requisition number may start with a dot.

    Raises the ``OSError`` when an entry cannot be looked at: what it is,
    is then not known, and nothing has been moved yet.
    """
    found = []
    for entry in staging.iterdir():
        if entry.name == "package.json":
            continue
        if entry.name.startswith("."):
            try:
                if stat.S_ISDIR(os.lstat(entry).st_mode):
                    continue
            except NOT_THERE:               # gone since it was listed
                continue
        found.append(entry)
    return found


def _publish(staging: Path, package_dir: Path, moved: list[str]) -> None:
    """Make the package's folder hold what was built, and nothing else.

    Called once every document has been made and the completed record has
    been written beside them, by the generation that is still the package's
    latest. The documents are moved in first and the record last: until that
    last move the record in the folder is not this generation's, and once it
    has happened the package is this generation's whatever follows. What an
    earlier generation left that this one did not make (a form the package no
    longer has, the note of this generation) is then removed; a file that
    cannot be removed is in no record, and is only logged.

    Each name is added to ``moved`` once it is in the folder, so that a
    caller whose publish failed knows whether the folder was changed at all.
    """
    made = {"package.json"}
    for entry in _to_publish(staging):
        os.replace(entry, package_dir / entry.name)
        moved.append(entry.name)
        made.add(entry.name)
    os.replace(staging / "package.json", package_dir / "package.json")
    moved.append("package.json")
    try:
        leftovers = [entry for entry in package_dir.iterdir() if entry.name not in made]
    except OSError as e:
        logger.warning("Package %s: could not look for files to clear (%s)", package_dir.name, type(e).__name__)
        return
    for entry in leftovers:
        try:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        except OSError as e:
            logger.warning("Package %s: could not clear a file an earlier generation left (%s)",
                           package_dir.name, type(e).__name__)


def _read(path: Path) -> dict | None:
    """The record in the file, or None when there is no file or it holds no record.

    A file that is there and cannot be read just now raises the ``OSError``:
    "no record" would say that there is no package, or that no generation
    has left a note, and neither is known then.
    """
    try:
        data = json.loads(path.read_text())
    except (*NOT_THERE, IsADirectoryError):     # a folder under the name is no file, now or later
        return None
    except ValueError:                          # not JSON, or not text
        return None
    return data if isinstance(data, dict) else None


def _record_of(package_dir: Path) -> dict | None:
    """The record in the folder as it is now, or None when there is none that can be read."""
    return _read(package_dir / "package.json")


def _pending_of(package_dir: Path) -> dict | None:
    """The note of the generation the package is waiting for, or None when there is no note.

    None is said only when the filesystem says that nothing is under the
    note's name. A note that is there and cannot be used (it is empty or cut
    short, as a host that went down while it was written can leave it; it is
    no JSON object; it does not say which generation it is of) is not "no
    note": a publish may have begun to move its files in, and that note was
    all that said so. It reads as a publish that says nothing about itself
    (``_unusable_note``). One that cannot be read just now raises the
    ``OSError``, as in ``_read``.
    """
    path = package_dir / PENDING
    try:
        pending = json.loads(path.read_text())
    except (*NOT_THERE, IsADirectoryError):     # a folder under the name is no note, now or later
        return None
    except (ValueError, RecursionError):        # not JSON, or not text
        return _unusable_note(package_dir)
    if not isinstance(pending, dict) or not isinstance(pending.get("generation"), str):
        return _unusable_note(package_dir)
    return pending


def _unusable_note(package_dir: Path) -> dict:
    """What a note that is there and cannot be used is read as: a publish that says nothing about itself.

    ``publishing`` with nothing said of what stood in the folder counts as
    moved (``_moved_in``), and with no time of asking nothing vouches for a
    generation still running (``_is_stale``): a record that says ready is
    not the package, and the generation did not finish. It names no
    generation, so it is no generation's own note either.
    """
    logger.warning("Package %s: the note of its generation is there and cannot be used", package_dir.name)
    return {"publishing": True}


def _is_ready(record: dict) -> bool:
    status = record.get("status")
    return isinstance(status, str) and status in READY


def _fingerprint(path: Path) -> list[int] | None:
    """What tells the file under that name from any other put in its place, or None when there is no such file.

    A file moved in by ``os.replace`` is another file: it has another inode,
    whatever its bytes and times. Size and time of writing are kept as well,
    for a filesystem whose inode numbers say less. A name that cannot be
    looked at raises the ``OSError``: nothing is known about it then.
    """
    try:
        found = os.lstat(path)
    except NOT_THERE:
        return None
    return [found.st_ino, found.st_size, found.st_mtime_ns]


def _moved_in(package_dir: Path, pending: dict) -> bool:
    """Whether the publish this note speaks of has put a file of its own into the folder.

    No publish, no move. A publish wrote down, before its first move, what
    stood under every name it was about to move in; while each of those is
    still what it was, nothing has been moved, however the publish ended and
    whether or not anything was heard from it again. Neither has anything
    been moved when the folder is a copy of the one the note was written in
    (see ``_is_a_copy``). Anything else counts as moved: a name that is not
    as it was, one that could be no file's, and a note that says
    ``publishing`` without saying what was there.

    A name that cannot be looked at just now raises the ``OSError``: whether
    anything was moved is then not known, and "moved" would make a package
    that is whole a failed one, in its record too once start-up settles it.
    """
    if pending.get("publishing") is not True:
        return False
    before = pending.get("before")
    if not isinstance(before, dict):
        return True
    try:
        found = {name: _fingerprint(package_dir / name) for name in before}
    except ValueError:                      # a NUL in the note
        return True
    except OSError as e:
        if e.errno != errno.ENAMETOOLONG:   # an over-long name in the note is no file's name
            raise
        return True
    if all(found[name] == was for name, was in before.items()):
        return False
    return not _is_a_copy(before, found, pending.get("started_at"))


def _is_a_fingerprint(value: object) -> bool:
    return (isinstance(value, list) and len(value) == 3
            and all(isinstance(part, int) and not isinstance(part, bool) for part in value))


def _is_a_copy(before: dict, found: dict, started_at: object) -> bool:
    """Whether the files found are the ones the note describes, written out again by a copy of the folder.

    Copying the data folder, or restoring it from a backup, gives every file
    another inode, so by inode alone each one looks moved in. The files are
    taken to be the same ones only when that happened to EVERY one of them
    and each still has the size and the time of writing the note gives it: a
    file a publish moved in was written during that publish, and cannot
    carry the time of the file it took the place of. A name under which
    there was no file, and is none, has had nothing moved under it. One file
    that kept its inode, one whose size or time is not as it was, one that
    appeared or went, and one the note does not describe as a publish does
    (three numbers): not a copy. So a copy that did not keep the times of
    writing is not taken for the package either, which is the safe side.

    The time of writing is all that is left to go by once every inode
    differs, so it must also be one the earlier package can have: every file
    found was written before the generation of this note was asked for
    (``started_at``). What that generation made, it wrote later. A note
    whose time cannot be read vouches for no file.
    """
    started = _when(started_at)
    if started is None:
        return False
    asked_for = (started - EPOCH) // timedelta(microseconds=1) * 1000      # in nanoseconds, as the times of writing
    files = [(was, found[name]) for name, was in before.items() if was is not None or found[name] is not None]
    return bool(files) and all(
        _is_a_fingerprint(was) and now is not None and now[0] != was[0] and now[1:] == was[1:] and now[2] < asked_for
        for was, now in files
    )


def _when(stamp: object) -> datetime | None:
    """The time a record gives, or None when it gives none that can be read."""
    try:
        then = datetime.fromisoformat(stamp) if isinstance(stamp, str) else None
    except ValueError:
        return None
    if then is not None and then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return then


def _is_stale(stamp: object) -> bool:
    """Whether a time is longer ago than any generation takes. One that cannot be read is: nothing vouches for it."""
    then = _when(stamp)
    return then is None or (datetime.now(UTC) - then).total_seconds() > STALE_BUILD_SECONDS


def _as_failed(record: dict, error: str) -> dict:
    """The record of a package whose generation failed with nothing ready to fall back on: no documents."""
    failed = {key: record[key] for key in KEPT_WHEN_FAILED if key in record}
    failed.update(status=PackageStatus.FAILED.value, documents=[], error=error)
    try:  # nothing was recorded, so generated items are missing, not pending
        stored = [ChecklistEntry(**c) for c in failed.get("checklist") or []]
        if stored:
            failed["checklist"] = [c.model_dump() for c in package_rules.finalize_checklist(stored, [])]
    except (ValidationError, TypeError):
        pass
    return failed


def _as_it_stands(record: dict, pending: dict | None, package_dir: Path) -> dict:
    """What the package is now, from its record and the note of the generation it is waiting for.

    - No note: the record. (A record still ``generating`` long after it was
      made, with no note beside it, was left by a process that died: failed.)
    - A ready record and a generation under way: the record, ``regenerating``.
    - A ready record and a generation that should long have ended (its
      process died): the record, with ``last_attempt_failed``.
    - Nothing ready: ``generating`` while the generation may be running
      (``regenerating`` too when it is moving its files in over a package
      that was ready), ``failed`` once it cannot be.
    A generation that had begun to move its files in when it died leaves a
    ready record over files that are not all that record's: nothing ready.
    One that had not moved any (``_moved_in``) has changed nothing, whatever
    its note says: the ready record is the package, as in the lines above.
    Never written from here except by ``settle_unfinished``.
    """
    ready = _is_ready(record)
    of = pending.get("generation") if pending is not None else None
    if ready and isinstance(of, str) and record.get("generation") == of:
        pending = None      # the generation that made this record; its note could not be removed
    if pending is None:
        if record.get("status") == PackageStatus.GENERATING.value and _is_stale(record.get("created_at")):
            return _as_failed(record, DID_NOT_FINISH)
        return record
    started = pending.get("started_at")
    stale = _is_stale(started)
    if ready and not _moved_in(package_dir, pending):
        if not stale:
            return {**record, "regenerating": True}
        return {**record, "last_attempt_failed": True, "last_attempt_at": started if isinstance(started, str) else None,
                "last_attempt_error": DID_NOT_FINISH}
    if stale:
        return _as_failed(record, DID_NOT_FINISH)
    if record.get("status") == PackageStatus.GENERATING.value:
        return record
    under_way = {key: record[key] for key in KEPT_WHEN_FAILED if key in record}
    under_way.update(status=PackageStatus.GENERATING.value, documents=[])
    if ready:
        # A publish under way over a package that was ready: that package being
        # generated again, as it was a moment ago, and with what was found then.
        under_way.update({key: record[key] for key in FOUND_AT_GENERATION if key in record}, regenerating=True)
    return under_way


def current_record(package_dir: Path) -> dict | None:
    """The package as it stands for anyone who asks (the wizard, the workflow app), or None without a record.

    Reads only. The note is read before the record: a generation that ends
    in between has then either left the record this note was waiting on, or
    put its own in place, which names the note as done.

    Raises the ``OSError`` when the record, the note or a file the note
    speaks of cannot be read just now. The caller then knows nothing about
    the package, and must not answer as if there were none, or none ready.
    """
    pending = _pending_of(package_dir)
    record = _record_of(package_dir)
    return None if record is None else _as_it_stands(record, pending, package_dir)


def _still_latest(package_dir: Path, generation: str, owner: str | None) -> dict | None:
    """The package's note when this generation is still the one it is waiting for, otherwise None.

    A generation takes a while. Meanwhile the package may have been removed,
    moved aside for another owner or asked for again; the number may even be
    someone else's by now, with a package of their own in this very folder.
    The note then carries another generation's token, or another owner, or
    is gone, and what this generation built is nobody's: it is thrown away.
    So it is when the note cannot be read: nothing then shows that the
    package is still waiting for this generation, which publishes nothing
    and records nothing. One reading that met an error of the disk or the
    share does not decide that: it is taken again after a short pause, and
    again, before a generation that worked is thrown away for it (the note
    would stay, and the package read as not ready until it is old).
    Called holding the package's lock.
    """
    for reading in range(NOTE_READINGS):
        if reading:
            time.sleep(NOTE_PAUSE_SECONDS)
        try:
            pending = _pending_of(package_dir)
            break
        except OSError as e:
            logger.warning("Package %s: the note of its generation could not be read (%s)", package_dir.name,
                           type(e).__name__)
    else:
        return None
    if pending is None or pending.get("generation") != generation or identity.owner_of(pending) != owner:
        return None
    return pending


def _to_settle(package_dir: Path) -> dict | None:
    """The record to write for a package whose generation is over without having said so, else None."""
    pending, record = _pending_of(package_dir), _record_of(package_dir)
    if record is None:
        return None
    stands = _as_it_stands(record, pending, package_dir)
    if stands.get("regenerating") or stands.get("status") == PackageStatus.GENERATING.value:
        return None         # may be running, here or in another replica
    return None if pending is None and stands == record else stands


def settle_unfinished(base: Path) -> int:
    """Write down what generations whose process died left unsaid. Returns how many packages that was.

    Called at startup. Reading a package already tells it as it stands (see
    ``_as_it_stands``); here the record is made to say so and the note is
    removed. A generation recent enough to be running in another replica is
    left alone. Decided again under each package's lock.
    """
    settled = 0
    try:
        folders = list((base / "packages").iterdir())
    except OSError:
        return 0
    for package_dir in folders:
        try:
            if not _is_package_dir(base, package_dir.name) or _to_settle(package_dir) is None:
                continue    # nothing to do for most: no lock file is made for them
            with package_lock(base, package_dir.name):
                stands = _to_settle(package_dir)
                if stands is None:
                    continue
                if stands != _record_of(package_dir):
                    json_file.write_atomic(package_dir / "package.json", stands)
                    settled += 1
                (package_dir / PENDING).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Could not settle the package %s (%s)", package_dir.name, type(e).__name__)
    return settled


def start_package(
    request: PackageGenerateRequest, background_tasks: BackgroundTasks, settings: Settings,
    *, preparation_run: str | None = None,
) -> PackageResponse:
    """Record a new package for the intake and queue its documents.

    A plain function with no ``Depends`` defaults, for callers inside the app.
    It does NOT check who is asking: the route above does that, and any other
    caller must have settled it already (the service API has its own token).

    ``preparation_run`` is given by a preparation that asks for its forms:
    the generation is started only while that run is the preparation's
    current one (otherwise ``NotCurrentError``, and nothing is written), and
    it publishes only while it still is (see ``generate_package_documents``).
    """
    # The id becomes a file name and a directory name: one plain name or nothing.
    if not identity.plain_name(request.intake_id):
        raise HTTPException(status_code=404, detail="Intake not found")
    # Load intake data
    sessions_dir = Path(settings.OUTPUT_DIR) / "sessions"
    intake_file = sessions_dir / f"intake-{request.intake_id}.json"

    try:
        with open(intake_file, "r") as f:
            intake_data = json.load(f)
    except NOT_THERE:
        raise HTTPException(status_code=404, detail=f"Intake not found: {request.intake_id}") from None
    except OSError as e:                    # there, and cannot be read just now: not an intake that is gone
        logger.warning("Intake %s could not be read just now (%s)", request.intake_id, type(e).__name__)
        raise HTTPException(status_code=503, detail=INTAKE_CANNOT_READ) from None
    migrate_intake(intake_data)

    # Prices come from the independent estimate, some of whose lines a person
    # may have priced from the quote where research found nothing; the linked
    # quote itself contributes descriptive fields only (see app.estimates.merge).
    try:
        intake_data = build_generation_data(
            request.intake_id, intake_data, Path(settings.OUTPUT_DIR)
        )
    except EstimateNotReadyError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e

    # Create package ID
    package_id = f"pkg-{request.intake_id}"
    now = datetime.now(UTC).isoformat()

    # Create package output directory
    base = Path(settings.OUTPUT_DIR)
    output_dir = base / "packages" / package_id
    owner = identity.owner_of(intake_data)
    # Told apart from every other generation of this package, before and after
    # it: only the one whose token the package's note carries may publish into it.
    generation = uuid.uuid4().hex

    # Create initial package record
    package_data = {
        "id": package_id,
        "intake_id": request.intake_id,
        "requisition_number": intake_data["requisition_number"],
        "procurement_name": intake_data["procurement_name"],
        "status": PackageStatus.GENERATING.value,
        "documents": [],
        "created_at": now,
        # Snapshot of the estimate total these documents are generated from.
        # Later edits to the estimate must not relabel an existing package.
        "total_amount": intake_data["total_amount"],
        "price_basis": basis.package_price_basis(intake_data),
        # The purchase path these documents are generated for (None = no limit).
        "purchase_path": intake_data.get("purchase_path"),
        # Which checklist items apply, decided now so later intake edits do not
        # change what this package says about itself. Statuses are filled in
        # by the background task.
        "checklist": [e.model_dump() for e in package_rules.build_checklist(intake_data)],
    }
    # The package belongs to the intake's owner from now on, whoever asked for
    # it and whoever holds the requisition number later.
    if owner:
        package_data["owner_email"] = owner
    pending = {"generation": generation, "intake_id": request.intake_id, "started_at": now}
    if owner:
        pending["owner_email"] = owner
    if preparation_run is not None:
        pending["preparation"] = preparation_run

    with package_lock(base, package_id), _for_its_preparation(base, request.intake_id, preparation_run):
        # Whose number this is, is settled now, with the lock held. The intake
        # was read a while ago: it may have gone since, or be someone else's,
        # who may have a package here that must not be moved aside for this.
        current = identity.intake_record(request.intake_id, settings)
        if current is None or identity.owner_of(current) != owner:
            raise HTTPException(status_code=404, detail=f"Intake not found: {request.intake_id}")
        # What an earlier generation left under this id is never removed here:
        # nothing new exists yet. The files stay where they are until this
        # generation has made its own (see _publish), and if it fails.
        prior = identity.package_record(package_id, settings)
        earlier_owner = identity.owner_of(prior)
        if owner and earlier_owner and earlier_owner != owner:
            # Another person's package (the number was theirs once), and perhaps
            # their only copy. It is moved aside, where only an administrator can
            # reach it, and this generation starts in a fresh folder.
            _move_aside(base, package_id)
            prior = None
        output_dir.mkdir(parents=True, exist_ok=True)
        # The same holds for the record: a package that is ready stays as it
        # is, record and all, and is served as before until this generation
        # has put its own in place. Only when nothing here is ready does the
        # record say "generating".
        # A note, or a file it speaks of, that cannot be read just now leaves
        # that open: nothing is written, and nothing is started.
        try:
            stays = prior is not None and _is_ready(_as_it_stands(prior, _pending_of(output_dir), output_dir))
        except OSError as e:
            raise cannot_read(package_id, e) from None
        if not stays:
            json_file.write_atomic(output_dir / "package.json", package_data)
        # From here the package waits for this generation and for no other.
        # On the disk before anything is done on the strength of it (durable):
        # a note a host going down left half-written says nothing any more.
        json_file.write_atomic(output_dir / PENDING, pending, durable=True)

    # Queue background generation
    background_tasks.add_task(
        generate_package_documents,
        package_id,
        intake_data,
        output_dir,
        request.convert_to_pdf,
        settings,
        generation,
        package_data,
        preparation_run,
    )

    return PackageResponse(**package_data)


def generate_package_documents(
    package_id: str,
    intake_data: dict,
    output_dir: Path,
    convert_to_pdf: bool,
    settings: Settings,
    generation: str,
    package_data: dict,
    preparation_run: str | None = None,
) -> None:
    """Background task to generate all package documents.

    Deliberately synchronous: everything here (form filling, LibreOffice
    conversion, file I/O) blocks, so Starlette runs it in a worker thread
    instead of on the event loop.

    The documents, the ZIP and the completed record are built in a folder of
    their own beside the packages and moved into ``output_dir`` only when all
    of them exist, the record last. Until then, and when generation fails,
    whatever an earlier generation left in ``output_dir`` is untouched, and so
    is its record: a package that was ready is ready still, and says that the
    last attempt failed.

    ``generation`` is the token ``start_package`` wrote into the package's
    note, and ``package_data`` the record it began. By the time the documents
    exist the folder may be another generation's, or another person's: this
    one then publishes nothing and records nothing (see ``_still_latest``),
    whether it worked or not.

    ``preparation_run`` is the run of a preparation that asked for this
    generation, if one did. When that run is no longer the preparation's
    own by the time the documents exist (it was asked for again, or
    removed), they were made for answers that no longer stand: nothing is
    published, and the generation is recorded as a failed attempt, unless
    the package is already waiting for another.
    """
    from app.processors.form_filler import NOAAFormFiller

    base = output_dir.parent.parent
    owner = identity.owner_of(intake_data)
    staging = output_dir.parent / BUILDING / f"{package_id}-{uuid.uuid4().hex}"
    # What this generation has put into the package's folder so far.
    moved: list[str] = []
    try:
        staging.mkdir(parents=True)
        # Initialize form filler
        filler = NOAAFormFiller(
            intake_data=intake_data,
            output_dir=staging,
            templates_dir=Path(settings.TEMPLATES_DIR),
        )

        documents = []
        # A sentence for each Word document that is in the package in place of its PDF.
        not_converted: list[str] = []

        def wants(name: str) -> bool:
            # A purchase path may limit the package to some of the documents, and
            # the checklist rules decide the sole-source and Section 508 forms.
            # The Package Summary lists its contents by the same decision.
            return package_rules.generates(intake_data, name)

        # Generate IGCE
        if wants("IGCE"):
            igce_path = filler.fill_igce()
            if igce_path:
                documents.append(create_document_record(igce_path, "IGCE", settings))

        # Generate Statement of Need (Word source kept for editing + PDF)
        if wants("Statement of Need"):
            son_path = filler.fill_statement_of_need()
            add_document_with_word_source(documents, son_path, "Statement of Need", settings)
            not_converted += word_in_place_of_pdf(son_path, "Statement of Need")

        # Generate IAA Attachment B (Word source kept for editing + PDF)
        if wants("IAA Attachment B"):
            iaa_path = filler.fill_iaa_attachment_b()
            add_document_with_word_source(documents, iaa_path, "IAA Attachment B", settings)
            not_converted += word_in_place_of_pdf(iaa_path, "IAA Attachment B")

        # Generate Brand/Sole Source (when the checklist rules say so; Word source kept for editing + PDF)
        if wants("Brand/Sole Source"):
            bss_path = filler.fill_brand_sole_source()
            add_document_with_word_source(documents, bss_path, "Brand/Sole Source", settings)
            not_converted += word_in_place_of_pdf(bss_path, "Brand/Sole Source")

        # Generate Section 508 Checklist (IT purchases only, per the checklist rules)
        if wants("Section 508"):
            s508_path = filler.fill_section_508()
            if s508_path:
                documents.append(create_document_record(s508_path, "Section 508", settings))

        # Generate NOAALink Worksheet
        if wants("NOAALink"):
            noaalink_path = filler.fill_noaalink()
            if noaalink_path:
                documents.append(create_document_record(noaalink_path, "NOAALink", settings))

        # Generate FITARA Checklist
        if wants("FITARA Checklist"):
            fitara_path = filler.fill_fitara()
            if fitara_path:
                documents.append(create_document_record(fitara_path, "FITARA Checklist", settings))

        # Generate IT Compliance in Acquisition Checklist
        if wants("IT Compliance Checklist"):
            it_compliance_path = filler.fill_it_compliance_checklist()
            if it_compliance_path:
                documents.append(create_document_record(it_compliance_path, "IT Compliance Checklist", settings))

        # Create package summary
        if wants("Package Summary"):
            summary_path = filler.create_package_summary()
            if summary_path:
                documents.append(create_document_record(summary_path, "Package Summary", settings))

        # Create ZIP file — final-submission set only. Editable .docx originals
        # are downloadable individually but excluded here (see documents_for_zip).
        zip_path = staging / f"{package_id}.zip"
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for doc in documents_for_zip(documents):
                doc_path = staging / doc["filename"]
                if _is_there(doc_path):
                    zf.write(doc_path, doc["filename"])

        # The records were made where the files were built; they are served from the package's folder.
        for doc in documents:
            doc["download_url"] = f"/api/files/{(output_dir / doc['filename']).relative_to(settings.OUTPUT_DIR)}"
        # Built from this task's intake, not re-read from the file, so it always
        # matches the applies() calls that picked the documents above.
        checklist = package_rules.finalize_checklist(package_rules.build_checklist(intake_data), documents)
        issues = [f"{e.title} was not generated." for e in checklist if e.status == "missing"]
        warnings = (
            package_rules.validation_warnings(intake_data)
            + basis.quote_priced_warnings(intake_data)
            + _sourcing_warnings(Path(settings.OUTPUT_DIR), intake_data)
            + not_converted
        )

        # Everything has been made: only now does the package's folder change,
        # and only if it is still waiting for this generation. Asked and done
        # under the package's lock, so nothing can start in between.
        with package_lock(base, package_id), _for_its_preparation(base, package_data["intake_id"], preparation_run):
            pending = _still_latest(output_dir, generation, owner)
            if pending is None:
                logger.info("Package %s: a generation that was overtaken is discarded", package_id)
                return
            # The completed record is made beside the documents and goes in with
            # them, last. If it cannot be written, nothing has been moved.
            record = dict(package_data)
            record["status"] = PackageStatus.COMPLETED.value
            record["documents"] = documents
            record["checklist"] = [e.model_dump() for e in checklist]
            record["validation_issues"] = issues
            record["validation_warnings"] = warnings
            record["validation_passed"] = not issues
            record["completed_at"] = datetime.now(UTC).isoformat()
            record["download_url"] = f"/api/packages/{package_id}/download"
            record["generation"] = generation
            json_file.write_atomic(staging / "package.json", record)
            # Said before the first file moves, with what stands under each name
            # now: should this process die, or fail and be unable to say so, the
            # note tells whether the earlier record is sitting over files that
            # are not its own, or over its own files, none of them touched.
            before = {entry.name: _fingerprint(output_dir / entry.name) for entry in _to_publish(staging)}
            json_file.write_atomic(output_dir / PENDING, {**pending, "publishing": True, "before": before},
                                   durable=True)
            _publish(staging, output_dir, moved)

    except Exception as e:
        # Only a publish that had moved something in has changed the package:
        # one that failed at its first move leaves the earlier package whole.
        _record_failure(base, package_id, output_dir, generation, owner, e, package_data, bool(moved))
    finally:
        # Whatever was built and not moved in. The folder it was built under stays:
        # another generation may be about to make its own there.
        shutil.rmtree(staging, ignore_errors=True)


def _said_of(error: Exception) -> str:
    """What is stored of the error a generation failed with: the application's own sentence, else its type.

    The text of any other error is not kept: it can repeat what the
    documents were being made from (a validation error quotes the value it
    refused, an error of the disk the path) or what something outside was
    sent. Its type says what kind of failure it was; the log, which no
    person who asked reads, has what more of the cause can hold nothing
    typed (app.log_detail).
    """
    if isinstance(error, preparation_store.NotCurrentError) and str(error) in (PREPARATION_MOVED_ON, PREPARATION_FAILED):
        return str(error)
    return GENERATION_FAILED.format(kind=type(error).__name__)


def _record_failure(
    base: Path, package_id: str, output_dir: Path, generation: str, owner: str | None, error: Exception,
    package_data: dict, moved_in: bool,
) -> None:
    """Record that a generation failed, for the package that is still waiting for it and for no other.

    A package that was ready before stays the package: its record, which was
    never touched, gains a note that the last attempt failed. When there was
    nothing ready the record says ``failed``. So it does when the failure came
    after this generation had moved a file of its own in (``moved_in``): the
    earlier record no longer describes what is in the folder, and is never
    put back over it. A publish that failed before its first file had moved
    has changed nothing, and is a failed attempt like any other.
    """
    # By its type in the record (see _said_of). The log has the cause as far as it is safe to
    # say: the number of an error of the disk, the places of a validation error, never a text.
    logger.warning("Package %s: its generation failed (%s)", package_id, error_detail(error))
    with package_lock(base, package_id):
        if _still_latest(output_dir, generation, owner) is None:
            logger.info("Package %s: a generation that was overtaken failed; nothing is recorded", package_id)
            return
        try:
            earlier = None if moved_in else _record_of(output_dir)
        except OSError as e:
            # Whether a package was ready here is not known: "failed" is not
            # written over it. The note stays, and tells the attempt as one
            # that did not finish once it is old (see _as_it_stands).
            logger.warning("Package %s: its record could not be read, a failed generation is not recorded (%s)",
                           package_id, error_detail(e))
            return
        if earlier is not None and _is_ready(earlier):
            record = {**earlier, "last_attempt_failed": True, "last_attempt_at": datetime.now(UTC).isoformat(),
                      "last_attempt_error": _said_of(error)}
        else:
            record = _as_failed(package_data, _said_of(error))
        json_file.write_atomic(output_dir / "package.json", record)
        try:
            (output_dir / PENDING).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Package %s: could not remove the note of a failed generation (%s)",
                           package_id, error_detail(e))


def create_document_record(file_path: Path, name: str, settings: Settings) -> dict:
    """Create a document record for the response."""
    try:
        size = os.stat(file_path).st_size
    except NOT_THERE:
        size = 0
    return {
        "name": name,
        "filename": file_path.name,
        "file_type": file_path.suffix[1:],
        "file_size": size,
        "download_url": f"/api/files/{file_path.relative_to(settings.OUTPUT_DIR)}",
        "generated_at": datetime.now(UTC).isoformat(),
    }


def add_document_with_word_source(
    documents: list,
    primary_path: Path | None,
    name: str,
    settings: Settings,
) -> None:
    """Record a generated document, plus its editable Word original when present.

    The three Word-based documents (Statement of Need, IAA Attachment B,
    Brand/Sole Source) are filled as .docx, then converted to a PDF that lands
    next to the .docx on disk. When the primary record is the PDF and the
    sibling .docx exists, add a second '<name> (Word)' record so the editable
    original is downloadable. If conversion failed the primary is already the
    .docx, so the .pdf guard avoids a duplicate row.
    """
    if not primary_path:
        return
    documents.append(create_document_record(primary_path, name, settings))
    if primary_path.suffix.lower() == ".pdf":
        docx_path = primary_path.with_suffix(".docx")
        if _is_there(docx_path):
            documents.append(
                create_document_record(docx_path, f"{name} (Word)", settings)
            )


# Said of a document that is handed on as the Word file it was filled in as: the conversion to
# PDF could not be run, failed, or ended without a PDF.
WORD_IN_PLACE_OF_PDF = ("{name} is in the package as a Word document (.docx) and not as a PDF: "
                        "the conversion to PDF produced none.")


def word_in_place_of_pdf(primary_path: Path | None, name: str) -> list[str]:
    """The warning for a Word-based document whose package copy is the .docx, as a list; empty otherwise."""
    if primary_path is not None and primary_path.suffix.lower() == ".docx":
        return [WORD_IN_PLACE_OF_PDF.format(name=name)]
    return []


def documents_for_zip(documents: list) -> list:
    """Return the document records to include in the package ZIP.

    Excludes editable .docx originals that have a sibling .pdf record so the ZIP
    stays the final-submission set. A .docx with no sibling .pdf (e.g. PDF
    conversion failed) is kept so the document isn't lost.
    """
    pdf_stems = {
        Path(d["filename"]).stem
        for d in documents
        if Path(d["filename"]).suffix.lower() == ".pdf"
    }
    included = []
    for d in documents:
        path = Path(d["filename"])
        if path.suffix.lower() == ".docx" and path.stem in pdf_stems:
            continue
        included.append(d)
    return included


def _read_intake(pkg_data: dict, output_dir: Path) -> dict | None:
    """The package's intake as it is stored now, or None when it is gone, unreadable or no longer its own.

    The intake's id is its requisition number, which can come to be held by
    someone else while this package stays with the person it was made for.
    When both records name an owner and the two differ, the intake found under
    the number is another person's: nothing of it is shown with this package.
    """
    intake_file = output_dir / "sessions" / f"intake-{pkg_data['intake_id']}.json"
    # Read without asking first whether it is there: what that look would say
    # of a disk that answered with an error differs from one Python to the next.
    try:
        intake = json.loads(intake_file.read_text())
    except NOT_THERE:
        return None
    except (OSError, ValueError) as e:
        logger.warning("Couldn't read intake %s (%s)", pkg_data["intake_id"], type(e).__name__)
        return None
    if not isinstance(intake, dict):
        logger.warning("Intake %s is not a JSON object", pkg_data["intake_id"])
        return None
    package_owner, intake_owner = identity.owner_of(pkg_data), identity.owner_of(intake)
    if package_owner and intake_owner and package_owner != intake_owner:
        return None
    return intake


def _package_summary(
    pkg_data: dict, intake: dict | None, output_dir: Path
) -> tuple[str | None, float | None]:
    """Look up the vendor name and total for a package.

    The vendor comes from the linked quote. The total is the estimate total
    recorded when the package was generated; packages generated before
    estimates existed have none recorded and fall back to the quote total they
    were built from.
    """
    extracted: dict = {}
    if intake is not None:
        extracted = load_quote_extracted(output_dir, intake.get("quote_id")) or {}

    total = pkg_data["total_amount"] if "total_amount" in pkg_data else extracted.get("total_amount")
    return extracted.get("vendor_name"), total


def _merge_checklist(pkg_data: dict, intake: dict | None) -> None:
    """Fold the intake's current ticks into the package's stored checklist.

    Packages generated before the checklist existed stay ``None``, and a stored
    snapshot that no longer validates reads as ``None``. When the intake is gone
    or cannot be read, the stored snapshot is returned unchanged.
    """
    stored = pkg_data.get("checklist")
    if stored is None:
        return
    try:
        if not isinstance(stored, list):
            raise TypeError(f"checklist is a {type(stored).__name__}, not a list")
        entries = [ChecklistEntry(**c) for c in stored]
    except (ValidationError, TypeError) as exc:
        # Type only: a validation error's text repeats what the record holds.
        logger.warning("Ignoring unreadable checklist on package %s (%s)", pkg_data.get("id"), type(exc).__name__)
        pkg_data["checklist"] = None
        return
    if intake is None:
        return
    pkg_data["checklist"] = [e.model_dump() for e in package_rules.merge_ticks(entries, intake)]


@router.get("/packages", response_model=PackageListResponse)
def list_packages(
    page: int = 1,
    per_page: int = 20,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> PackageListResponse:
    """List all generated packages with vendor and estimated-total summary fields.

    A plain function: it reads every package's files, which must not be done on the event loop.
    """
    base = Path(settings.OUTPUT_DIR)
    packages_dir = base / "packages"
    packages_dir.mkdir(parents=True, exist_ok=True)

    packages: list[PackageResponse] = []
    for pkg_dir in packages_dir.iterdir():
        if not identity.package_name(pkg_dir.name):
            continue
        try:
            # A folder that cannot be looked at just now is passed over, as any
            # package that cannot be read is below: the list is of the others.
            if not stat.S_ISDIR(os.stat(pkg_dir).st_mode) or not _is_there(pkg_dir / "package.json"):
                continue
        except NOT_THERE:
            continue
        except OSError as e:
            logger.warning("Skipping unreadable package %s (%s)", pkg_dir.name, type(e).__name__)
            continue
        try:
            if not identity.package_allowed(pkg_dir.name, user, settings):
                continue
        except identity.CannotReadError:    # whose it is cannot be read just now: passed over as well
            logger.warning("Skipping unreadable package %s", pkg_dir.name)
            continue
        try:
            try:
                pkg_data = current_record(pkg_dir)
            except OSError:
                pkg_data = None             # cannot be read just now: passed over as well
            if pkg_data is None:
                raise KeyError("no record that can be read")  # noqa: TRY301 - skipped and logged as the others are
            intake = _read_intake(pkg_data, base)
            vendor, total = _package_summary(pkg_data, intake, base)
            pkg_data["vendor_name"] = vendor
            pkg_data["total_amount"] = total
            _merge_checklist(pkg_data, intake)
            package = PackageResponse(**pkg_data)
            # One record that cannot be sent (text that is not valid Unicode,
            # stored before bodies were checked for it) must not fail the list.
            package.model_dump_json().encode()
            packages.append(package)
        except (json.JSONDecodeError, KeyError, ValidationError, UnicodeEncodeError, PydanticSerializationError) as e:
            # Type only, and the folder's name, which is the package's id.
            logger.warning("Skipping unreadable package %s (%s)", pkg_dir.name, type(e).__name__)
            continue

    packages.sort(key=lambda x: x.created_at, reverse=True)
    start = (page - 1) * per_page
    end = start + per_page
    return PackageListResponse(
        packages=packages[start:end],
        total=len(packages),
        page=page,
        per_page=per_page,
    )


@router.get("/packages/{package_id}", response_model=PackageResponse)
def get_package(
    package_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> PackageResponse:
    """Get package details."""
    # Not a plain name, or not this person's: the same answer as a package that is not there.
    identity.guard_package(package_id, user, settings, f"Package not found: {package_id}")
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    package_file = package_dir / "package.json"

    # A record that cannot be read just now is not a package that is not there.
    try:
        pkg_data = current_record(package_dir) if _is_there(package_file) else None
    except OSError as e:
        raise cannot_read(package_id, e) from None
    if pkg_data is None:
        raise HTTPException(status_code=404, detail=f"Package not found: {package_id}")

    intake = _read_intake(pkg_data, Path(settings.OUTPUT_DIR))
    vendor, total = _package_summary(pkg_data, intake, Path(settings.OUTPUT_DIR))
    pkg_data["vendor_name"] = vendor
    pkg_data["total_amount"] = total
    _merge_checklist(pkg_data, intake)

    return PackageResponse(**pkg_data)


@router.delete("/packages/{package_id}", response_model=SuccessResponse)
def delete_package(
    package_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> SuccessResponse:
    """Delete a completed package, its source intake, and the linked quote.

    Cascading cleanup is intentional — once a package is removed the intake
    and the quote it consumed have no other consumers, and leaving them
    behind shows up as ghost rows on the dashboard.

    The cleanup stops where the records stop belonging together: an intake
    that now belongs to someone other than the package's owner stays, and so
    does a quote that was uploaded for a different intake.

    A plain function: it waits for the package's lock, which must not be done
    on the event loop.
    """
    base = Path(settings.OUTPUT_DIR)
    package_dir = base / "packages" / package_id
    not_found = f"Package not found: {package_id}"

    # Everything below removes files. An id that could be no package's is not repeated.
    if not identity.package_name(package_id):
        raise HTTPException(status_code=404, detail="Package not found")

    def is_there() -> bool:
        try:
            return _is_package_dir(base, package_id)
        except OSError as e:                # not known just now: neither removed nor said to be gone
            raise cannot_read(package_id, e) from None

    if not is_there():
        raise HTTPException(status_code=404, detail=not_found)
    identity.guard_package(package_id, user, settings, not_found)

    with package_lock(base, package_id):
        # Asked again now that nothing can change under it: while this request
        # waited, the package may have been removed, or moved aside for someone
        # else whose package is the one in this folder now.
        if not is_there():
            raise HTTPException(status_code=404, detail=not_found)
        identity.guard_package(package_id, user, settings, not_found)

        # Read the package's metadata first to find the linked intake (and via it, the quote).
        # A record, or an intake, that cannot be read just now ends the request
        # here (identity.CannotReadError): nothing has been removed yet.
        pkg_data = identity.package_record(package_id, settings)
        try:
            no_record = pkg_data is None and _is_there(package_dir / "package.json")
        except OSError as e:
            raise cannot_read(package_id, e) from None
        if no_record:
            logger.warning("Couldn't read package.json for %s; deleting dir only", package_id)
        # What a record names becomes file names too: only a plain name is followed.
        intake_id = (pkg_data or {}).get("intake_id")
        if not identity.plain_name(intake_id):
            intake_id = None

        quote_id: str | None = None
        if intake_id:
            intake_data = identity.intake_record(intake_id, settings)
            if intake_data is not None:
                quote_id = intake_data.get("quote_id")
                package_owner, intake_owner = identity.owner_of(pkg_data), identity.owner_of(intake_data)
                if package_owner and intake_owner and package_owner != intake_owner:
                    intake_id = None            # the number has changed hands: not this package's intake
            if intake_id and user is not None and not identity.is_admin(user, settings) and (
                intake_data is None or not identity.can_access(intake_data, user, settings)
            ):
                intake_id = None                # not shown to be this person's

        # Remove package directory. A generation still running for it finds its note gone and publishes nothing.
        shutil.rmtree(package_dir)

        # What follows is done with the lock still held: a generation asked
        # for now waits, and then finds that its intake has gone.
        if intake_id:
            # The intake has no lock of its own, and was read a moment ago: it
            # is read again just before it goes. One that has since come to be
            # someone else's, or that was not there and now is, stays, with
            # everything that hangs on it.
            # One that cannot be read just now stays too: the package has gone,
            # and nothing shows that the intake is still the one it was made for.
            try:
                latest = identity.intake_record(intake_id, settings)
            except identity.CannotReadError:
                intake_id = None
            else:
                if (latest is None) != (intake_data is None) or (
                        identity.owner_of(latest) != identity.owner_of(intake_data)):
                    intake_id = None

        # Remove intake JSON and its estimate. The preparation goes first: a
        # run of it that is still current writes the intake and the estimate
        # only while it holds the preparation's lock and finds itself current
        # (preparation_store.if_current), so once the preparation has gone it
        # can put no estimate back for an intake that has been removed. (Its
        # lock is taken inside the package's, and let go before the
        # estimate's is asked for: the order of locks everywhere.)
        if intake_id:
            preparation_store.delete(base, intake_id)
            intake_file = base / "sessions" / f"intake-{intake_id}.json"
            intake_file.unlink(missing_ok=True)
            estimate_store.delete(base, intake_id)
            sourcing_store.delete(base, intake_id)

        # Remove linked quote metadata + the uploaded PDF. The intake's quote_id is
        # text a client can set, so the quote goes only when it is a real quote id
        # and the quote itself says it was uploaded for this intake.
        if intake_id and identity.quote_id_ok(quote_id):
            try:
                quote_data = identity.quote_record(quote_id, settings)
            except identity.CannotReadError:
                quote_data = None           # not shown to be this intake's: it stays
            if quote_data is not None and quote_data.get("intake_id") == intake_id:
                upload_path = quote_data.get("upload_path")
                if upload_path and isinstance(upload_path, str):
                    Path(upload_path).unlink(missing_ok=True)
                (base / "quote-analysis" / f"{quote_id}.json").unlink(missing_ok=True)

    return SuccessResponse(message=f"Package {package_id} and its source intake/quote deleted")


@router.get("/packages/{package_id}/download")
def download_package(
    package_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings)
) -> FileResponse:
    """Download package as ZIP file: that of a package that is ready as it stands.

    A ZIP is in the folder from the first generation that worked, but it is
    the package's only while the record says the package is ready: after a
    publish that failed or died part-way the files in the folder, the ZIP
    among them, are of two generations. Refused then, as a ZIP that is not
    there. While a ready package is generated again the ZIP is still the
    earlier one's, and is served. A folder with no record that can be read is
    an administrator's to look into (``identity.guard_package``), as before.

    A plain function: it reads the package's files, which must not be done on the event loop.
    """
    not_found = f"Package ZIP not found: {package_id}"
    identity.guard_package(package_id, user, settings, not_found)
    package_dir = Path(settings.OUTPUT_DIR) / "packages" / package_id
    zip_path = package_dir / f"{package_id}.zip"

    # What cannot be read just now is neither a ZIP that is not there nor a
    # package without a record, whose ZIP would be served.
    try:
        if not _is_there(zip_path):
            raise HTTPException(status_code=404, detail=not_found)
        record = current_record(package_dir)
    except OSError as e:
        raise cannot_read(package_id, e) from None
    if record is not None and not _is_ready(record):
        raise HTTPException(status_code=404, detail=not_found)

    return FileResponse(
        path=zip_path,
        filename=f"{package_id}.zip",
        media_type="application/zip"
    )
