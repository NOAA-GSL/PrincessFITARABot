"""File-backed estimate storage.

One JSON file per intake at ``{OUTPUT_DIR}/estimates/estimate-{intake_id}.json``.
All writes go through :func:`mutate`, which holds an exclusive ``flock`` on a
sidecar lock file for the whole read-modify-write. The backend runs with more
than one replica, so an in-process lock would not be enough.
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
from app.models.estimate import Estimate, EstimateResponse

logger = logging.getLogger(__name__)


def _estimates_dir(output_dir: Path) -> Path:
    path = Path(output_dir) / "estimates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def estimate_path(output_dir: Path, intake_id: str) -> Path:
    return _estimates_dir(output_dir) / f"estimate-{intake_id}.json"


def _lock_path(output_dir: Path, intake_id: str) -> Path:
    return _estimates_dir(output_dir) / f"estimate-{intake_id}.lock"


@contextmanager
def _locked(output_dir: Path, intake_id: str) -> Iterator[None]:
    with open(_lock_path(output_dir, intake_id), "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _is_there(path: Path) -> bool:
    """Whether something is under the path. Raises the ``OSError`` when that cannot be told.

    Asked with ``os.stat``: ``Path.exists()`` answers False to every error
    from Python 3.13 on, and raises some of them before.
    """
    try:
        os.stat(path)
    except NOT_THERE:
        return False
    return True


def _may_be_there(path: Path) -> bool:
    """False only when the filesystem says that nothing is under the path; True when it cannot be told."""
    try:
        return _is_there(path)
    except OSError:
        return True


def exists(output_dir: Path, intake_id: str) -> bool:
    """True when the intake has a stored estimate.

    False only when the filesystem says that there is none. Raises the
    ``OSError`` when the file cannot be looked at just now: whether there
    is an estimate is then not known.
    """
    return _is_there(estimate_path(output_dir, intake_id))


def may_exist(output_dir: Path, intake_id: str) -> bool:
    """False only when the filesystem says that the intake has no stored estimate.

    For a caller that goes on to :func:`mutate` and only wants to leave no
    lock file behind for an estimate that is not there: when the file
    cannot be looked at just now the answer is True, and the estimate is
    then read under its lock, which says what is there or raises.
    """
    return _may_be_there(estimate_path(output_dir, intake_id))


def load(output_dir: Path, intake_id: str) -> Estimate | None:
    """Return the stored estimate, or None when the intake has none."""
    try:
        text = estimate_path(output_dir, intake_id).read_text()
    except FileNotFoundError:
        return None
    return Estimate.model_validate_json(text)


def mutate(
    output_dir: Path,
    intake_id: str,
    fn: Callable[[Estimate | None], Estimate],
) -> Estimate:
    """Apply ``fn`` to the current estimate (None if absent) and persist the result.

    ``fn`` may raise to abort; nothing is written in that case.
    """
    with _locked(output_dir, intake_id):
        current = load(output_dir, intake_id)
        # Read before fn runs: fn may change ``current`` in place or replace it.
        revision = current.revision if current else 0
        updated = fn(current)
        updated.updated_at = datetime.now(UTC).isoformat()
        updated.revision = revision + 1
        path = estimate_path(output_dir, intake_id)
        tmp = path.with_suffix(".json.tmp")
        # allow_nan=False: never write Infinity/NaN, which is not valid JSON.
        tmp.write_text(json.dumps(updated.model_dump(mode="json"), indent=2, allow_nan=False))
        os.replace(tmp, path)
        return updated


def delete(output_dir: Path, intake_id: str) -> None:
    """Remove an intake's estimate, if any.

    Takes the same lock as :func:`mutate`, so a write in flight finishes first
    and cannot resurrect the file afterwards. The lock file itself is left in
    place: unlinking it while another process holds it would let a third
    process lock a fresh inode and write concurrently.
    """
    # Nothing stored and no lock file means no write has ever started, so
    # there is nothing to wait for and no reason to create a lock file. A
    # name that cannot be looked at just now is not "nothing stored": the
    # lock is taken, and the file removed if it is there.
    if not may_exist(output_dir, intake_id) and not _may_be_there(_lock_path(output_dir, intake_id)):
        return
    with _locked(output_dir, intake_id):
        estimate_path(output_dir, intake_id).unlink(missing_ok=True)


def derived_estimated_value(output_dir: Path, intake_id: str) -> tuple[bool, str | None]:
    """Return ``(has_estimate, value)`` for an intake's ``estimated_value``.

    When an estimate exists it is the only source of the estimated value: the
    base-year total once every line is priced, otherwise None. When there is no
    estimate the caller keeps whatever the intake already stores.
    """
    try:
        estimate = load(output_dir, intake_id)
    except (ValidationError, ValueError) as e:
        # An unreadable estimate must not hide its intake from lists. Report it
        # as present but not ready so nothing can be generated from it.
        logger.warning("Unreadable estimate for intake %s (%s)", intake_id, type(e).__name__)
        return True, None
    if estimate is None:
        return False, None
    try:
        response = EstimateResponse.from_estimate(estimate)
    except ArithmeticError as e:
        # Amounts too large to total (a file edited by hand). Same treatment.
        logger.warning("Estimate for intake %s cannot be totalled (%s)", intake_id, type(e).__name__)
        return True, None
    return True, f"{response.base_year_total:.2f}" if response.ready else None
