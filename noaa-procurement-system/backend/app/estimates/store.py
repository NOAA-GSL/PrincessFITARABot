"""File-backed estimate storage.

One JSON file per intake at ``{OUTPUT_DIR}/estimates/estimate-{intake_id}.json``.
All writes go through :func:`mutate`, which holds an exclusive ``flock`` on a
sidecar lock file for the whole read-modify-write. The backend runs with more
than one replica, so an in-process lock would not be enough.
"""
import fcntl
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.models.estimate import Estimate, EstimateResponse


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


def load(output_dir: Path, intake_id: str) -> Estimate | None:
    """Return the stored estimate, or None when the intake has none."""
    path = estimate_path(output_dir, intake_id)
    if not path.exists():
        return None
    return Estimate.model_validate_json(path.read_text())


def mutate(
    output_dir: Path,
    intake_id: str,
    fn: Callable[[Estimate | None], Estimate],
) -> Estimate:
    """Apply ``fn`` to the current estimate (None if absent) and persist the result.

    ``fn`` may raise to abort; nothing is written in that case.
    """
    with _locked(output_dir, intake_id):
        updated = fn(load(output_dir, intake_id))
        updated.updated_at = datetime.now(UTC).isoformat()
        path = estimate_path(output_dir, intake_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(updated.model_dump(mode="json"), indent=2))
        os.replace(tmp, path)
        return updated


def delete(output_dir: Path, intake_id: str) -> None:
    """Remove an intake's estimate, if any."""
    estimate_path(output_dir, intake_id).unlink(missing_ok=True)
    _lock_path(output_dir, intake_id).unlink(missing_ok=True)


def derived_estimated_value(output_dir: Path, intake_id: str) -> tuple[bool, str | None]:
    """Return ``(has_estimate, value)`` for an intake's ``estimated_value``.

    When an estimate exists it is the only source of the estimated value: the
    base-year total once every line is priced, otherwise None. When there is no
    estimate the caller keeps whatever the intake already stores.
    """
    estimate = load(output_dir, intake_id)
    if estimate is None:
        return False, None
    response = EstimateResponse.from_estimate(estimate)
    return True, f"{response.base_year_total:.2f}" if response.ready else None
