"""File-backed preparation storage, one per intake.

``{OUTPUT_DIR}/preparations/prep-{intake_id}.json``, written whole or not at
all (app.json_file) under an exclusive ``flock`` on a sidecar lock file, as
the estimate and sourcing stores do: the backend runs with more than one
replica, so an in-process lock would not be enough.
"""
import fcntl
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

from pydantic import ValidationError

from app import json_file
from app.identity import NOT_THERE
from app.preparation.models import Preparation

logger = logging.getLogger(__name__)
T = TypeVar("T")


def _dir(output_dir: Path) -> Path:
    path = Path(output_dir) / "preparations"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(output_dir: Path, intake_id: str) -> Path:
    return _dir(output_dir) / f"prep-{intake_id}.json"


def _lock_path(output_dir: Path, intake_id: str) -> Path:
    return _dir(output_dir) / f"prep-{intake_id}.lock"


@contextmanager
def _locked(output_dir: Path, intake_id: str) -> Iterator[None]:
    with open(_lock_path(output_dir, intake_id), "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


@contextmanager
def asking(output_dir: Path, intake_id: str) -> Iterator[None]:
    """Hold the reference for one request for a preparation, from its first look to its last write.

    A request looks whether a preparation is under way, may make the
    intake (which removes a preparation left under the reference), and
    stores its own: two for one reference go through that one after the
    other, in whichever replica each arrives, so the second finds what the
    first stored. A lock file of its own (``ask-{intake_id}.lock``), since
    the steps in between take the preparation's lock themselves.

    Blocks: never on the event loop. Taken before every other lock (see
    :func:`held` for their order), and by nothing that holds one.
    """
    with open(_dir(output_dir) / f"ask-{intake_id}.lock", "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _may_be_there(path: Path) -> bool:
    """False only when the filesystem says that nothing is under the path; True when it cannot be told.

    Asked with ``os.stat``: ``Path.exists()`` answers False to every error
    from Python 3.13 on, and raises some of them before.
    """
    try:
        os.stat(path)
    except NOT_THERE:
        return False
    except OSError:
        return True
    return True


def load(output_dir: Path, intake_id: str) -> Preparation | None:
    """The stored preparation, or None when there is none or it cannot be read.

    Builds the path without creating the directory: reading never writes.
    """
    path = Path(output_dir) / "preparations" / f"prep-{intake_id}.json"
    try:
        stored = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        # From the bytes: a file that is not UTF-8 is unreadable like any other.
        return Preparation.model_validate_json(stored)
    except (ValidationError, ValueError) as e:
        logger.warning("Unreadable preparation for intake %s (%s)", intake_id, type(e).__name__)
        return None


def mutate(
    output_dir: Path, intake_id: str, fn: Callable[[Preparation | None], Preparation]
) -> Preparation:
    """Apply ``fn`` to the current preparation (None if absent) and persist the result.

    ``fn`` may raise to abort; nothing is written in that case.
    """
    with _locked(output_dir, intake_id):
        current = load(output_dir, intake_id)
        # Read before fn runs: fn may change ``current`` in place or replace it.
        revision = current.revision if current else 0
        updated = fn(current)
        updated.revision = revision + 1
        json_file.write_atomic(_path(output_dir, intake_id), updated.model_dump(mode="json"))
        return updated


class NotCurrentError(Exception):
    """The preparation is not the run's own: it is gone, or belongs to a newer request.

    The package code raises it too for a run that has ended as failed
    (app.api.routes.packages._for_its_preparation).
    """


@contextmanager
def held(output_dir: Path, intake_id: str) -> Iterator[Preparation | None]:
    """Hold the preparation's lock, and give the preparation as it is stored (None when there is none).

    While it is held the preparation is neither replaced by a newer request
    nor removed: :func:`mutate` and :func:`delete` wait. So what is done
    inside is done for the preparation that was found, with no moment in
    between. Do not call :func:`mutate` or :func:`delete` inside: they
    would wait for this very lock.

    Order of locks, wherever more than one is held: the one a request for
    a preparation holds throughout (:func:`asking`), then a package's
    (app.api.routes.packages.package_lock), then this one, then an
    estimate's. Deleting a package removes its preparation with the
    package's lock held, so this lock is never held while a package's is
    asked for.
    """
    base = Path(output_dir) / "preparations"
    # Nothing stored and no lock file: no write has ever started, and none is made to wait.
    # A name that cannot be looked at just now is not "nothing stored": the lock is
    # taken and the preparation read, which says what is there or raises.
    if not _may_be_there(base / f"prep-{intake_id}.json") and not _may_be_there(base / f"prep-{intake_id}.lock"):
        yield None
        return
    with _locked(output_dir, intake_id):
        yield load(output_dir, intake_id)


def if_current(output_dir: Path, intake_id: str, run_id: str, fn: Callable[[], T]) -> T:
    """Call ``fn`` while the preparation is still ``run_id``'s, and for as long as it runs it stays so.

    The check and what ``fn`` writes are one step: a newer request, or the
    removal of the preparation, comes wholly before (then ``fn`` is not
    called, and NotCurrentError is raised) or wholly after. See :func:`held`
    for what ``fn`` must not do.
    """
    with held(output_dir, intake_id) as current:
        if current is None or current.run_id != run_id:
            raise NotCurrentError
        return fn()


def delete(output_dir: Path, intake_id: str) -> None:
    """Remove an intake's preparation, if any.

    Takes the same lock as :func:`mutate`, so a write in flight finishes first
    and cannot resurrect the file afterwards. The lock file stays, as in the
    estimate store.
    """
    base = Path(output_dir) / "preparations"
    # As in ``held``: only the filesystem saying that neither is there leaves the lock untaken.
    if not _may_be_there(base / f"prep-{intake_id}.json") and not _may_be_there(base / f"prep-{intake_id}.lock"):
        return
    with _locked(output_dir, intake_id):
        _path(output_dir, intake_id).unlink(missing_ok=True)
