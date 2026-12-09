"""File-backed preparation storage, one per intake.

``{OUTPUT_DIR}/preparations/prep-{intake_id}.json``, written whole or not at
all (app.json_file) under an exclusive ``flock`` on a sidecar lock file, as
the estimate and sourcing stores do: the backend runs with more than one
replica, so an in-process lock would not be enough.
"""
import fcntl
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import ValidationError

from app import json_file
from app.preparation.models import Preparation

logger = logging.getLogger(__name__)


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


def delete(output_dir: Path, intake_id: str) -> None:
    """Remove an intake's preparation, if any.

    Takes the same lock as :func:`mutate`, so a write in flight finishes first
    and cannot resurrect the file afterwards. The lock file stays, as in the
    estimate store.
    """
    base = Path(output_dir) / "preparations"
    if not (base / f"prep-{intake_id}.json").exists() and not (base / f"prep-{intake_id}.lock").exists():
        return
    with _locked(output_dir, intake_id):
        _path(output_dir, intake_id).unlink(missing_ok=True)
