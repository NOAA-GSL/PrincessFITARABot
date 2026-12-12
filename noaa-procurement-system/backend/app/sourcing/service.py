"""Sourcing as the routes use it: load the inputs, reconcile, start runs."""
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import BackgroundTasks

from app import json_file
from app.estimates import store as estimate_store
from app.estimates.quote_data import load_quote_extracted
from app.identity import NOT_THERE
from app.models.sourcing import Sourcing
from app.sourcing import runner, sam, store, suggest
from app.sourcing.reconcile import reconcile

logger = logging.getLogger(__name__)


def _intake_path(output_dir: Path, intake_id: str) -> Path:
    return Path(output_dir) / "sessions" / f"intake-{intake_id}.json"


def read_intake(output_dir: Path, intake_id: str) -> dict | None:
    """The stored intake, or None when the filesystem says there is none or the file holds no record.

    Raises the ``OSError`` when the file is there and cannot be read just
    now: that is not an intake that does not exist.
    """
    try:
        data = json.loads(_intake_path(output_dir, intake_id).read_text())
    except (*NOT_THERE, IsADirectoryError):     # a folder under the name is no intake, now or later
        return None
    except ValueError:                          # not JSON, or not text
        return None
    return data if isinstance(data, dict) else None


def _quote_id(intake: dict, estimate) -> str | None:
    """The intake's quote, else the one its estimate was seeded from.

    Both flows seed the estimate before the intake's quote_id is set.
    """
    quote_id = intake.get("quote_id")
    if quote_id:
        return quote_id
    return estimate.seeded_from_quote_id if estimate is not None else None


def _vendor(output_dir: Path, quote_id: str | None) -> str | None:
    vendor = (load_quote_extracted(output_dir, quote_id) or {}).get("vendor_name")
    return vendor if isinstance(vendor, str) else None


def _load_estimate(output_dir: Path, intake_id: str):
    try:
        return estimate_store.load(output_dir, intake_id)
    except ValueError as e:
        logger.warning(
            "Unreadable estimate for intake %s, sourcing ignores it (%s)", intake_id, type(e).__name__
        )
        return None


def current_state(output_dir: Path, intake_id: str, intake: dict) -> Sourcing | None:
    """The stored results reconciled with ``intake`` and its estimate now, in memory.

    Writes nothing and starts nothing. An unreadable stored file reads as none.
    None when there is nothing to check and nothing stored.
    """
    try:
        current = store.load(output_dir, intake_id)
    except (OSError, ValueError) as e:  # ValueError covers pydantic, JSON and Unicode errors
        logger.warning("Unreadable sourcing results for %s: %s", intake_id, type(e).__name__)
        current = None
    estimate = _load_estimate(output_dir, intake_id)
    vendor = _vendor(output_dir, _quote_id(intake, estimate))
    reconciled = reconcile(current, intake, estimate, vendor, datetime.now(UTC).isoformat())
    if current is None and not reconciled.entries:
        return None
    return reconciled


def refresh(
    output_dir: Path, intake_id: str, *, force: bool = False, entry_ids: list[str] | None = None,
    intake: dict | None = None,
) -> tuple[Sourcing, list[runner.Target], str]:
    """Reconcile the stored results with the intake now and mark what should run.

    ``intake`` is the intake as the caller has just read it; without it the
    intake is read here. Writes only when something changed. Raises
    FileNotFoundError when the intake read here does not exist, and the
    ``OSError`` when it cannot be read just now: nothing has been written
    then. An ``OSError`` is also what a stored estimate or sourcing file
    that cannot be read raises, and a write that failed.
    """
    if intake is None:
        intake = read_intake(output_dir, intake_id)
    if intake is None:
        raise FileNotFoundError(intake_id)
    estimate = _load_estimate(output_dir, intake_id)
    vendor = _vendor(output_dir, _quote_id(intake, estimate))
    run_id = uuid4().hex[:12]
    targets: list[runner.Target] = []
    unchanged: list[Sourcing] = []

    class _NoChange(Exception):
        pass

    def apply(current: Sourcing | None) -> Sourcing:
        before = current.model_dump(exclude={"updated_at", "revision"}) if current else None
        updated = reconcile(current, intake, estimate, vendor, datetime.now(UTC).isoformat())
        targets.extend(runner.mark_running(updated, run_id, entry_ids=entry_ids, force=force))
        if before is not None and updated.model_dump(exclude={"updated_at", "revision"}) == before:
            unchanged.append(current)
            raise _NoChange
        return updated

    try:
        sourcing = store.mutate(output_dir, intake_id, apply)
    except _NoChange:
        sourcing = unchanged[0]
    return sourcing, targets, run_id


def schedule(
    background_tasks: BackgroundTasks,
    output_dir: Path,
    intake_id: str,
    *,
    force: bool = False,
    entry_ids: list[str] | None = None,
    intake: dict | None = None,
) -> Sourcing:
    """Refresh, and run whatever became due once the response has been sent.

    The caller must let nothing fail between this and its response: a run
    queued here is dropped with a response that became an error.
    """
    sourcing, targets, run_id = refresh(
        output_dir, intake_id, force=force, entry_ids=entry_ids, intake=intake
    )
    if targets:
        background_tasks.add_task(
            runner.run, output_dir, intake_id, targets, run_id, sam.get_client(), fresh=force
        )
    return sourcing


SUGGESTION_PENDING_FIELD = "sourcing_suggestion_started_at"
SUGGESTION_TIMEOUT_SECONDS = 120


def _write_intake(output_dir: Path, intake_id: str, data: dict) -> None:
    json_file.write_atomic(_intake_path(output_dir, intake_id), data)


def mark_suggestion_pending(output_dir: Path, intake_id: str) -> None:
    """Record that a code suggestion is in flight. Leaves updated_at alone.

    Shares the intake routes' unlocked read-modify-write.
    """
    intake = read_intake(output_dir, intake_id)
    if intake is None:
        return
    intake[SUGGESTION_PENDING_FIELD] = datetime.now(UTC).isoformat()
    _write_intake(output_dir, intake_id, intake)


def suggestion_pending(intake: dict) -> bool:
    """True while the marker is younger than the timeout (a crashed run expires)."""
    raw = intake.get(SUGGESTION_PENDING_FIELD)
    if not isinstance(raw, str):
        return False
    try:
        started = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return (datetime.now(UTC) - started).total_seconds() < SUGGESTION_TIMEOUT_SECONDS


def _clear_pending(output_dir: Path, intake_id: str) -> None:
    """Best effort: a marker left behind expires on its own."""
    # Shares the intake routes' unlocked read-modify-write.
    try:
        intake = read_intake(output_dir, intake_id)
        if intake is not None and intake.pop(SUGGESTION_PENDING_FIELD, None) is not None:
            _write_intake(output_dir, intake_id, intake)
    except Exception as e:
        logger.error("Could not clear the suggestion marker for %s: %s", intake_id, type(e).__name__)


async def suggest_and_store(output_dir: Path, intake_id: str) -> bool:
    """Suggest the sourcing fields and write them into the intake. True when it changed.

    Always clears the pending marker, whatever the outcome. Never raises: it
    runs as a background task, and an exception there would stop the tasks
    queued after it, price research among them.
    """
    wrote = False
    try:
        wrote = await _suggest_and_store(output_dir, intake_id)
    except Exception as e:
        # Type only: the error text could echo quote text.
        logger.error("Sourcing suggestion for %s failed: %s", intake_id, type(e).__name__)
    finally:
        if not wrote:
            _clear_pending(output_dir, intake_id)
    return wrote


async def _suggest_and_store(output_dir: Path, intake_id: str) -> bool:
    """Suggest the sourcing fields and write them into the intake. True when it changed."""
    provider = suggest.get_provider()
    intake = read_intake(output_dir, intake_id)
    if provider is None or intake is None:
        return False
    # Stamp the marker again now the call starts: it may have waited behind
    # other background tasks, and the timeout is for the call.
    intake[SUGGESTION_PENDING_FIELD] = datetime.now(UTC).isoformat()
    _write_intake(output_dir, intake_id, intake)
    try:
        estimate = estimate_store.load(output_dir, intake_id)
    except ValueError:
        estimate = None
    lines = [line.model_dump() for line in estimate.lines] if estimate else []
    extracted = load_quote_extracted(output_dir, _quote_id(intake, estimate)) or {}
    description = extracted.get("product_description") or extracted.get("product_name")
    suggestion = await suggest.suggest(
        provider, intake, description if isinstance(description, str) else None, lines
    )
    if suggestion is None:
        return False
    # Read again: the person may have edited the intake during the call.
    latest = read_intake(output_dir, intake_id)
    if latest is None or not suggest.apply_suggestion(latest, suggestion):
        return False
    latest["updated_at"] = datetime.now(UTC).isoformat()
    latest.pop(SUGGESTION_PENDING_FIELD, None)
    _write_intake(output_dir, intake_id, latest)
    return True
