"""File-backed sourcing storage.

One JSON file per intake at ``{OUTPUT_DIR}/sourcing/sourcing-{intake_id}.json``.
All writes go through :func:`mutate`, which holds an exclusive ``flock`` on a
sidecar lock file for the whole read-modify-write, as the estimate store does:
the backend runs with more than one replica, so an in-process lock would not
be enough.
"""
import fcntl
import json
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.identity import NOT_THERE
from app.models.sourcing import STALE_SECONDS, Sourcing

__all__ = ["STALE_SECONDS", "delete", "load", "mutate"]

logger = logging.getLogger(__name__)


def _dir(output_dir: Path) -> Path:
    path = Path(output_dir) / "sourcing"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(output_dir: Path, intake_id: str) -> Path:
    return _dir(output_dir) / f"sourcing-{intake_id}.json"


def _lock_path(output_dir: Path, intake_id: str) -> Path:
    return _dir(output_dir) / f"sourcing-{intake_id}.lock"


@contextmanager
def _locked(output_dir: Path, intake_id: str) -> Iterator[None]:
    with open(_lock_path(output_dir, intake_id), "w") as lock_file:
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


def load(output_dir: Path, intake_id: str) -> Sourcing | None:
    """The stored sourcing results, or None when there are none.

    Builds the path without creating the directory: reading never writes.
    """
    path = Path(output_dir) / "sourcing" / f"sourcing-{intake_id}.json"
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    return Sourcing.model_validate_json(text)


def mutate(
    output_dir: Path, intake_id: str, fn: Callable[[Sourcing | None], Sourcing]
) -> Sourcing:
    """Apply ``fn`` to the current results (None if absent) and persist them.

    ``fn`` may raise to abort; nothing is written in that case. An unreadable
    stored file is logged (exception type only) and treated as absent, so
    ``fn`` rebuilds it and the write replaces it.
    """
    with _locked(output_dir, intake_id):
        try:
            current = load(output_dir, intake_id)
        except (ValidationError, json.JSONDecodeError, UnicodeDecodeError) as e:
            logger.warning(
                "Unreadable sourcing file for intake %s (%s), rebuilding it",
                intake_id,
                type(e).__name__,
            )
            current = None
        # Read before fn runs: fn may change ``current`` in place or replace it.
        revision = current.revision if current else 0
        updated = fn(current)
        updated.updated_at = datetime.now(UTC).isoformat()
        updated.revision = revision + 1
        path = _path(output_dir, intake_id)
        tmp = path.with_suffix(".json.tmp")
        # allow_nan=False: never write Infinity/NaN, which is not valid JSON.
        tmp.write_text(json.dumps(updated.model_dump(mode="json"), indent=2, allow_nan=False))
        os.replace(tmp, path)
        return updated


def delete(output_dir: Path, intake_id: str) -> None:
    """Remove an intake's results, if any.

    Takes the same lock as :func:`mutate`, so a write in flight finishes first
    and cannot resurrect the file afterwards. The lock file itself is left in
    place: unlinking it while another process holds it would let a third
    process lock a fresh inode and write concurrently.
    """
    # Nothing stored and no lock file means no write has ever started, so
    # there is nothing to wait for and no reason to create a lock file. A
    # name that cannot be looked at just now is not "nothing stored": the
    # lock is taken, and the file removed if it is there.
    base = Path(output_dir) / "sourcing"
    if not _may_be_there(base / f"sourcing-{intake_id}.json") and not _may_be_there(
        base / f"sourcing-{intake_id}.lock"
    ):
        return
    with _locked(output_dir, intake_id):
        _path(output_dir, intake_id).unlink(missing_ok=True)
