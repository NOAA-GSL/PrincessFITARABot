"""Sourcing as the routes use it: load the inputs, reconcile, start runs."""
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import BackgroundTasks

from app.estimates import store as estimate_store
from app.estimates.quote_data import load_quote_extracted
from app.models.sourcing import Sourcing
from app.sourcing import runner, sam, store, suggest
from app.sourcing.reconcile import reconcile

logger = logging.getLogger(__name__)


def _intake_path(output_dir: Path, intake_id: str) -> Path:
    return Path(output_dir) / "sessions" / f"intake-{intake_id}.json"


def read_intake(output_dir: Path, intake_id: str) -> dict | None:
    try:
        data = json.loads(_intake_path(output_dir, intake_id).read_text())
    except (OSError, ValueError):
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


def refresh(
    output_dir: Path, intake_id: str, *, force: bool = False, entry_ids: list[str] | None = None
) -> tuple[Sourcing, list[runner.Target], str]:
    """Reconcile the stored results with the intake now and mark what should run.

    Writes only when something changed. Raises FileNotFoundError when the
    intake does not exist.
    """
    intake = read_intake(output_dir, intake_id)
    if intake is None:
        raise FileNotFoundError(intake_id)
    try:
        estimate = estimate_store.load(output_dir, intake_id)
    except ValueError as e:
        logger.warning(
            "Unreadable estimate for intake %s, sourcing ignores it (%s)", intake_id, type(e).__name__
        )
        estimate = None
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
) -> Sourcing:
    """Refresh, and run whatever became due once the response has been sent."""
    sourcing, targets, run_id = refresh(output_dir, intake_id, force=force, entry_ids=entry_ids)
    if targets:
        background_tasks.add_task(runner.run, output_dir, intake_id, targets, run_id, sam.get_client())
    return sourcing


async def suggest_and_store(output_dir: Path, intake_id: str) -> bool:
    """Suggest the sourcing fields and write them into the intake. True when it changed."""
    provider = suggest.get_provider()
    intake = read_intake(output_dir, intake_id)
    if provider is None or intake is None:
        return False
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
    path = _intake_path(output_dir, intake_id)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(latest, indent=2))
    os.replace(tmp, path)
    return True
