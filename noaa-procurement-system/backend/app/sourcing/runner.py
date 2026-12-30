"""Run sourcing checks in the background and store what they find.

Same model as app.research.runner: a run stamps its ID on the checks it
starts, and only ever writes to a check that still carries that ID, is still
running, and whose entry still describes the same item. A run that was
superseded, or whose entry was edited or removed, changes nothing.
"""
import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from app.models.sourcing import CheckResult, SamFinding, Sourcing, SourcingEntry
from app.sourcing import sam, store
from app.sourcing.reconcile import NO_MANUFACTURER

logger = logging.getLogger(__name__)

MAX_CONCURRENT = 3
SAM_TIMEOUT_SECONDS: float = 30
TIMED_OUT = "SAM did not answer in time."
FAILED = "The SAM check failed."

Target = tuple[str, str]  # (entry id, check key)


class SamLookup(Protocol):
    async def lookup(self, name: str, *, fresh: bool = False) -> SamFinding: ...


class _Skip(Exception):
    """The check is gone, edited or owned by another run."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _is_target(check: CheckResult, *, force: bool) -> bool:
    if check.status == "idle":
        return True
    if check.status == "running":
        return check.is_stale()
    if check.status == "skipped" and check.note == NO_MANUFACTURER:
        return False
    return force


def mark_running(
    sourcing: Sourcing,
    run_id: str,
    *,
    entry_ids: list[str] | None = None,
    force: bool = False,
) -> list[Target]:
    """Mark the checks to run, in place, and return them. Call inside ``store.mutate``."""
    now = _now()
    started: list[Target] = []
    for entry in sourcing.entries:
        if entry_ids is not None and entry.id not in entry_ids:
            continue
        for key, check in entry.checks.items():
            if not _is_target(check, force=force):
                continue
            # A decision is kept, with the finding it was made on, until the
            # new finding shows whether it still fits (see keeps_decision).
            decided = check.decision is not None
            entry.checks[key] = CheckResult(
                status="running", run_id=run_id, started_at=now,
                decision=check.decision, sam=check.sam if decided else None,
            )
            started.append((entry.id, key))
    return started


def keeps_decision(previous: CheckResult, result: CheckResult) -> bool:
    """Whether the decision on ``previous`` still fits the new ``result``.

    Noted fits while the company is still not found; a pick of a registration
    while that registration is still a candidate; "none of these" while the
    finding is still ambiguous between the same registrations. A failed or
    skipped result has no finding to judge by; _finish keeps the decision then.
    """
    decision, before, after = previous.decision, previous.sam, result.sam
    if decision is None or result.status != "done" or after is None:
        return False
    if decision.kind == "noted":
        return after.match == "not_found"
    ueis = {c.uei for c in after.candidates}
    if decision.uei is not None:
        return decision.uei in ueis
    return (
        after.match == "ambiguous" and before is not None and before.match == "ambiguous"
        and ueis == {c.uei for c in before.candidates}
    )


def _lookup_name(entry: SourcingEntry, key: str) -> str:
    return entry.item[2] if key == "sam_manufacturer" else entry.item[0]


def _owned(sourcing: Sourcing | None, target: Target, run_id: str) -> SourcingEntry:
    entry = next((e for e in sourcing.entries if e.id == target[0]), None) if sourcing else None
    check = entry.checks.get(target[1]) if entry else None
    if check is None or check.status != "running" or check.run_id != run_id:
        raise _Skip
    return entry


def _write(output_dir: Path, intake_id: str, apply: Callable[[Sourcing | None], Sourcing]) -> None:
    # A missing file reaches ``apply`` as None, and _owned raises _Skip for it
    # before anything is returned, so a deleted store is never recreated.
    try:
        store.mutate(output_dir, intake_id, apply)
    except _Skip:
        pass


def _read(output_dir: Path, intake_id: str, target: Target, run_id: str) -> SourcingEntry | None:
    """Claim a check for its lookup: the entry as it is now, or None if it is not ours.

    Also restarts the stale clock of the run's other checks. They wait their
    turn for the semaphore, so the time since they were marked says nothing
    about whether the run is alive.
    """
    taken: list[SourcingEntry] = []

    def apply(current: Sourcing | None) -> Sourcing:
        entry = _owned(current, target, run_id)
        now = _now()
        for other in current.entries:
            for check in other.checks.values():
                if check.status == "running" and check.run_id == run_id:
                    check.started_at = now
        taken.append(entry.model_copy(deep=True))
        return current

    _write(output_dir, intake_id, apply)
    return taken[0] if taken else None


def _finish(
    output_dir: Path, intake_id: str, target: Target, run_id: str,
    item: list[str], result: CheckResult,
) -> None:
    def apply(current: Sourcing | None) -> Sourcing:
        entry = _owned(current, target, run_id)
        if entry.item != item:
            # Edited meanwhile, so the result is about a different item. Free
            # the check rather than leave it running until stale: the next read
            # starts it again.
            entry.checks[target[1]] = CheckResult()  # the next reconcile sets the right state (e.g. skipped if the manufacturer was cleared)
        else:
            previous = entry.checks[target[1]]
            if result.status != "done" and previous.decision is not None:
                # No new finding to judge the decision by: keep it, and the
                # finding it was made on, beside the failure's note.
                kept = {"decision": previous.decision, "sam": previous.sam}
            else:
                kept = {"decision": previous.decision if keeps_decision(previous, result) else None}
            entry.checks[target[1]] = result.model_copy(update=kept)
        return current

    _write(output_dir, intake_id, apply)


Lookups = dict[str, "asyncio.Task[SamFinding]"]


async def _lookup(client: SamLookup, name: str, fresh: bool) -> SamFinding:
    return await asyncio.wait_for(client.lookup(name, fresh=fresh), SAM_TIMEOUT_SECONDS)


def _shared_lookup(
    lookups: Lookups, client: SamLookup, name: str, fresh: bool
) -> "asyncio.Task[SamFinding]":
    """One lookup per normalised name in a run; later checks await the first."""
    key = sam.normalise(name)
    if key not in lookups:
        task = asyncio.create_task(_lookup(client, name, fresh))
        # Marks the exception retrieved if every waiter was cancelled; waiters
        # still see and report it.
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        lookups[key] = task
    return lookups[key]


async def _check(
    entry: SourcingEntry, key: str, run_id: str, client: SamLookup | None, lookups: Lookups,
    fresh: bool = False,
) -> CheckResult:
    """Run one check. Never raises: a failure is a result."""
    if client is None:
        return CheckResult(status="skipped", run_id=run_id, note=sam.NOT_CONFIGURED, checked_at=_now())
    name = _lookup_name(entry, key)
    if not sam.normalise(name):
        # Nothing to look up; the client would answer not_found.
        return CheckResult(status="done", run_id=run_id, sam=SamFinding(match="not_found"),
                           checked_at=_now())
    try:
        # shield: one waiter timing out or being cancelled must not cancel the
        # lookup the others share.
        finding = await asyncio.shield(_shared_lookup(lookups, client, name, fresh))
    except TimeoutError:
        return CheckResult(status="failed", run_id=run_id, note=TIMED_OUT, checked_at=_now())
    except sam.SamError as e:
        return CheckResult(status="failed", run_id=run_id, note=e.note, checked_at=_now())
    except Exception as e:
        # SamClient maps its own errors, so this is a bug in our code. Log only
        # the type, never exc_info: nothing request-derived may reach the log.
        logger.error("Sourcing check %s failed for entry %s: %s", key, entry.id, type(e).__name__,
                     exc_info=False)
        return CheckResult(status="failed", run_id=run_id, note=FAILED, checked_at=_now())
    return CheckResult(status="done", run_id=run_id, sam=finding, checked_at=_now())


async def run(
    output_dir: Path,
    intake_id: str,
    targets: list[Target],
    run_id: str,
    client: SamLookup | None,
    *,
    fresh: bool = False,
) -> None:
    """Run the given checks of one run, a few at a time, writing each result as it lands.

    ``fresh`` (a forced "check again") asks SAM rather than its cache.
    """
    semaphore = asyncio.Semaphore(MAX_CONCURRENT)
    lookups: Lookups = {}

    async def one(target: Target) -> None:
        async with semaphore:
            try:
                entry = await asyncio.to_thread(_read, output_dir, intake_id, target, run_id)
                if entry is None:
                    return
                result = await _check(entry, target[1], run_id, client, lookups, fresh)
                await asyncio.to_thread(
                    _finish, output_dir, intake_id, target, run_id, entry.item, result
                )
            except Exception as e:
                # A failed store write must not stop the run's other checks. Type
                # only, no exc_info: nothing request-derived may reach the log.
                logger.error("Sourcing check %s for entry %s could not be stored: %s",
                             target[1], target[0], type(e).__name__, exc_info=False)

    await asyncio.gather(*(one(t) for t in targets), return_exceptions=True)
