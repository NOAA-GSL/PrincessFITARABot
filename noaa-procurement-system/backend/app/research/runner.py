"""Run price research for estimate lines and store what it finds.

Research runs in the background on the replica that took the request. Every
write goes through the estimate store's lock, one line at a time, so it never
overwrites a user's edit made in the meantime.

Each request to research is a run with its own ID, stamped on the lines it
marks. A run only ever writes to a line that still carries its ID and is still
``running``, so a run that was superseded, or whose line was deleted, changes
nothing.
"""
import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.estimates import store
from app.estimates.quote_data import load_quote_extracted
from app.llm.base import LLMProvider
from app.models.estimate import Estimate, EstimateLine, PriceSource, ResearchStatus
from app.research.findings import ResearchContext, UnreadableReply, build_sources, described_only
from app.research.prompt import build_prompt

logger = logging.getLogger(__name__)

MAX_CONCURRENT_LINES = 3
LINE_TIMEOUT_SECONDS: float = 90
# Google's search-suggestions element is small. Anything much larger is not it.
MAX_SUGGESTIONS_LENGTH = 20_000
NOTHING_FOUND = "No independent pricing found"
NOTHING_NEW = "Searched again and found nothing new"
TIMED_OUT = "Research timed out"
# A miss is often the model's variance, not the market's, so a line is
# searched this many times before the miss is reported: the same search of
# one item has found a price on one try and nothing, or a reply that could
# not be read, on the next. A timeout is not searched again: it is the
# provider's problem, and another wait would only double it.
SEARCH_ATTEMPTS = 3


class _Skip(Exception):
    """The line is gone or belongs to another run; there is nothing to write."""


@dataclass
class _Outcome:
    """What one search for one line produced."""
    status: ResearchStatus
    note: str | None = None
    sources: list[PriceSource] = field(default_factory=list)
    suggestions: str | None = None

    def worth_another_search(self) -> bool:
        """Nothing found, or a failure that is not a timeout."""
        if self.status == "done":
            return not self.sources
        return self.note != TIMED_OUT


def _now() -> datetime:
    return datetime.now(UTC)


def _item(line: EstimateLine) -> tuple[str, str, str]:
    """The fields that say what a line is. Findings belong to these."""
    return (line.description, line.part_number or "", line.manufacturer or "")


def _priced_by_user(line: EstimateLine) -> bool:
    return line.manual_unit_price is not None or any(s.found_by == "user" for s in line.sources)


def is_target(line: EstimateLine, *, force: bool = False) -> bool:
    """Whether research may run on ``line``.

    Never on a line the user priced, or one already being researched. A line
    with agent-found sources, or one priced from the vendor quote, is only
    researched again when ``force`` is set.
    """
    if line.research_status == "running" and not line.research_is_stale():
        return False
    if _priced_by_user(line):
        return False
    if force:
        return True
    # A line the person settled with the quote's price is left alone unless
    # they ask for another search.
    return not line.sources and line.quote_unit_price is None


def mark_running(
    lines: list[EstimateLine],
    run_id: str,
    *,
    line_ids: list[str] | None = None,
    force: bool = False,
) -> list[str]:
    """Mark the lines research should run on, in place, and return their IDs.

    Call inside ``store.mutate`` so the marks are saved with the estimate.
    """
    now = _now().isoformat()
    started: list[str] = []
    for line in lines:
        if line_ids is not None and line.id not in line_ids:
            continue
        if not is_target(line, force=force):
            continue
        line.research_status = "running"
        line.research_started_at = now
        line.research_run_id = run_id
        line.research_note = None
        started.append(line.id)
    return started


def _intake_quote_id(output_dir: Path, intake_id: str) -> str | None:
    """The quote an intake is linked to now, or None."""
    try:
        data = json.loads((Path(output_dir) / "sessions" / f"intake-{intake_id}.json").read_text())
    except (OSError, ValueError):
        return None
    quote_id = data.get("quote_id") if isinstance(data, dict) else None
    return quote_id if isinstance(quote_id, str) else None


def context_for(output_dir: Path, intake_id: str, estimate: Estimate) -> ResearchContext:
    """Research context for an intake's estimate.

    Names the vendor of the intake's current quote and of the quote the
    estimate was seeded from. They can differ, and an estimate started empty
    still belongs to a procurement with a quoting vendor.
    """
    vendors: list[str] = []
    for quote_id in (_intake_quote_id(output_dir, intake_id), estimate.seeded_from_quote_id):
        vendor = (load_quote_extracted(output_dir, quote_id) or {}).get("vendor_name")
        vendor = vendor.strip() if isinstance(vendor, str) else ""
        if vendor and vendor not in vendors:
            vendors.append(vendor)
    return ResearchContext(vendor_names=vendors)


def _heartbeat(estimate: Estimate, run_id: str) -> None:
    """Restart the stale clock for every line the run has yet to finish.

    Lines wait their turn, so the time since a line was marked says nothing
    about whether its run is alive. The time since the run last did something
    does.
    """
    now = _now().isoformat()
    for line in estimate.lines:
        if line.research_status == "running" and line.research_run_id == run_id:
            line.research_started_at = now


def _owned(
    estimate: Estimate | None, line_id: str, run_id: str
) -> tuple[Estimate, EstimateLine]:
    """The estimate and the stored line, if ``run_id`` is still the run researching it."""
    line = next((ln for ln in estimate.lines if ln.id == line_id), None) if estimate else None
    if estimate is None or line is None:
        raise _Skip
    if line.research_status != "running" or line.research_run_id != run_id:
        raise _Skip
    return estimate, line


def _write(
    output_dir: Path, intake_id: str, apply: Callable[[Estimate | None], Estimate]
) -> None:
    """Apply a change to the estimate unless it is gone or ``apply`` skips."""
    # Only an estimate the filesystem says is gone is passed over. One that cannot
    # be looked at just now is read under its lock, and ``apply`` skips if it is gone.
    if not store.may_exist(output_dir, intake_id):
        return
    try:
        store.mutate(output_dir, intake_id, apply)
    except _Skip:
        pass


def _take(output_dir: Path, intake_id: str, line_id: str, run_id: str) -> EstimateLine | None:
    """Claim a line for a search: off the queue, and again before a second attempt.

    Shows the run is alive, settles a line the user priced meanwhile as done,
    and returns the line as it is now, or None when there is nothing to search.
    """
    taken: list[EstimateLine] = []

    def apply(current: Estimate | None) -> Estimate:
        estimate, line = _owned(current, line_id, run_id)
        _heartbeat(estimate, run_id)
        if _priced_by_user(line):
            # Priced by the user while it waited its turn, or while the first
            # search was out: nothing to search for.
            line.research_status = "done"
            line.research_note = None
        else:
            taken.append(line.model_copy(deep=True))
        return estimate

    _write(output_dir, intake_id, apply)
    return taken[0] if taken else None


def _finish(
    output_dir: Path,
    intake_id: str,
    line_id: str,
    run_id: str,
    item: tuple[str, str, str],
    outcome: _Outcome,
    *,
    last_try: bool,
) -> EstimateLine | None:
    """Store the outcome of researching ``item`` on its line.

    Returns the line as it is now when it was edited meanwhile and should be
    researched again; otherwise None.
    """
    again: list[EstimateLine] = []

    def apply(current: Estimate | None) -> Estimate:
        estimate, line = _owned(current, line_id, run_id)
        if _priced_by_user(line):
            # The user priced the line while research ran. Their entry wins,
            # whatever became of the search.
            line.research_status = "done"
            line.research_note = None
        elif _item(line) != item:
            # The line was edited while research ran, so the outcome is about
            # a different item. Research it once more as it is now; if it has
            # changed again by then, leave it for the user to start.
            if last_try:
                line.research_status = "idle"
                line.research_note = None
            else:
                _heartbeat(estimate, run_id)
                again.append(line.model_copy(deep=True))
        elif outcome.status == "done":
            if outcome.sources:
                line.sources = [s for s in line.sources if s.found_by != "agent"] + outcome.sources
                line.research_search_suggestions = outcome.suggestions
                line.research_note = None
                # Independent evidence replaces a price taken from the quote.
                line.quote_unit_price = None
            elif line.sources:
                # Nothing found this time. What an earlier search found stands.
                line.research_note = NOTHING_NEW
            else:
                line.research_note = NOTHING_FOUND
                line.research_search_suggestions = None
            line.research_status = "done"
        else:
            line.research_status = outcome.status
            line.research_note = outcome.note
        return estimate

    _write(output_dir, intake_id, apply)
    return again[0] if again else None


async def _search(line: EstimateLine, provider: LLMProvider, context: ResearchContext) -> _Outcome:
    """Research one line. Never raises: a failure is an outcome."""
    try:
        result = await asyncio.wait_for(
            provider.search(build_prompt(line, context)), LINE_TIMEOUT_SECONDS
        )
        # build_sources may look up a redirect over HTTP; keep it off the loop.
        sources = await asyncio.to_thread(build_sources, result, context, line=line, naming=described_only(line))
        if not sources:
            # Its length only: the reply is a model's text, and can echo the
            # item or a page it read. A reply of some length that gave no
            # source is one whose prices the search did not vouch for.
            logger.info("No sources for line %s from a reply of %d characters", line.id, len(result.text))
    except TimeoutError:
        return _Outcome("failed", TIMED_OUT)
    except UnreadableReply:
        return _Outcome("failed", "The research reply could not be read")
    except Exception as e:
        # A background task has nowhere to raise to: record the failure on the
        # line so the user sees it and can retry. Logged by type, without the
        # traceback: a provider's error can quote the prompt, which names the
        # item and the vendor.
        logger.error("Research failed for line %s (%s)", line.id, type(e).__name__)
        return _Outcome("failed", "Research failed")
    html = result.search_suggestions_html
    return _Outcome(
        "done",
        sources=sources,
        suggestions=html if html and len(html) <= MAX_SUGGESTIONS_LENGTH else None,
    )


async def _research_line(
    output_dir: Path,
    intake_id: str,
    line_id: str,
    run_id: str,
    provider: LLMProvider,
    context: ResearchContext,
) -> None:
    # The store reads files and takes a file lock, which blocks; every use of
    # it here runs in a worker thread, off the event loop.
    line = await asyncio.to_thread(_take, output_dir, intake_id, line_id, run_id)
    for last_try in (False, True):
        if line is None:
            return
        outcome = await _search(line, provider, context)
        for _ in range(SEARCH_ATTEMPTS - 1):
            if not outcome.worth_another_search():
                break
            current = await asyncio.to_thread(_take, output_dir, intake_id, line_id, run_id)
            if current is None:
                return
            if _item(current) != _item(line):
                # Edited meanwhile. _finish sees that and researches the new
                # item; searching the old one again would be wasted.
                break
            logger.info(
                "Searching line %s again: %s", line_id, outcome.note or "nothing found"
            )
            line = current
            outcome = await _search(line, provider, context)
        line = await asyncio.to_thread(
            _finish, output_dir, intake_id, line_id, run_id, _item(line), outcome,
            last_try=last_try,
        )


async def run(
    output_dir: Path,
    intake_id: str,
    line_ids: list[str],
    run_id: str,
    provider: LLMProvider,
    context: ResearchContext,
) -> None:
    """Research the given lines of one run, a few at a time, writing each result as it lands."""
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_LINES)

    async def one(line_id: str) -> None:
        async with semaphore:
            await _research_line(output_dir, intake_id, line_id, run_id, provider, context)

    await asyncio.gather(*(one(line_id) for line_id in line_ids))
