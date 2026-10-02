"""Run price research for estimate lines and store what it finds.

Research runs in the background on the replica that took the request. Every
write goes through the estimate store's lock, one line at a time, so it never
overwrites a user's edit made in the meantime.
"""
import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from app.estimates import store
from app.estimates.quote_data import load_quote_extracted
from app.llm.base import LLMProvider
from app.models.estimate import Estimate, EstimateLine, PriceSource, ResearchStatus
from app.research.findings import ResearchContext, UnreadableReply, build_sources
from app.research.prompt import build_prompt

logger = logging.getLogger(__name__)

MAX_CONCURRENT_LINES = 3
LINE_TIMEOUT_SECONDS: float = 90
# Google's search-suggestions element is small. Anything much larger is not it.
MAX_SUGGESTIONS_LENGTH = 20_000
NOTHING_FOUND = "No independent pricing found"


class _Skip(Exception):
    """The line or estimate is gone; there is nothing to write."""


def _priced_by_user(line: EstimateLine) -> bool:
    return line.manual_unit_price is not None or any(s.found_by == "user" for s in line.sources)


def is_target(line: EstimateLine, *, force: bool = False) -> bool:
    """Whether research may run on ``line``.

    Never on a line the user priced, or one already being researched. A line
    with agent-found sources is only researched again when ``force`` is set.
    """
    if line.research_status == "running" and not line.research_is_stale():
        return False
    if _priced_by_user(line):
        return False
    return force or not line.sources


def mark_running(
    lines: list[EstimateLine], *, line_ids: list[str] | None = None, force: bool = False
) -> list[str]:
    """Mark the lines research should run on, in place, and return their IDs.

    Call inside ``store.mutate`` so the marks are saved with the estimate.
    """
    now = datetime.now(UTC).isoformat()
    started: list[str] = []
    for line in lines:
        if line_ids is not None and line.id not in line_ids:
            continue
        if not is_target(line, force=force):
            continue
        line.research_status = "running"
        line.research_started_at = now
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


def _finish(
    output_dir: Path,
    intake_id: str,
    line_id: str,
    status: ResearchStatus,
    note: str | None = None,
    sources: list[PriceSource] | None = None,
    suggestions: str | None = None,
) -> None:
    def apply(current: Estimate | None) -> Estimate:
        line = next((ln for ln in current.lines if ln.id == line_id), None) if current else None
        if current is None or line is None:
            raise _Skip
        line.research_status = status
        line.research_note = note
        if status == "done" and _priced_by_user(line):
            # The user priced the line while research ran. Their entry wins.
            line.research_note = None
        elif status == "done":
            found = sources or []
            line.sources = [s for s in line.sources if s.found_by != "agent"] + found
            line.research_note = None if found else NOTHING_FOUND
            line.research_search_suggestions = suggestions if found else None
        return current

    if not store.exists(output_dir, intake_id):
        return
    try:
        store.mutate(output_dir, intake_id, apply)
    except _Skip:
        pass


async def _research_line(
    output_dir: Path, intake_id: str, line_id: str, provider: LLMProvider, context: ResearchContext
) -> None:
    estimate = store.load(output_dir, intake_id) if store.exists(output_dir, intake_id) else None
    line = next((ln for ln in estimate.lines if ln.id == line_id), None) if estimate else None
    if line is None:
        return
    # _finish takes the store's file lock, which blocks; keep it off the loop.
    async def record(status: ResearchStatus, note: str | None = None, **found: object) -> None:
        await asyncio.to_thread(_finish, output_dir, intake_id, line_id, status, note, **found)

    try:
        result = await asyncio.wait_for(
            provider.search(build_prompt(line, context)), LINE_TIMEOUT_SECONDS
        )
        # build_sources may look up a redirect over HTTP; keep it off the loop.
        sources = await asyncio.to_thread(build_sources, result, context)
    except TimeoutError:
        await record("failed", "Research timed out")
    except UnreadableReply:
        await record("failed", "The research reply could not be read")
    except Exception:
        # A background task has nowhere to raise to: record the failure on the
        # line so the user sees it and can retry.
        logger.exception("Research failed for intake %s line %s", intake_id, line_id)
        await record("failed", "Research failed")
    else:
        html = result.search_suggestions_html
        await record(
            "done",
            sources=sources,
            suggestions=html if html and len(html) <= MAX_SUGGESTIONS_LENGTH else None,
        )


async def run(
    output_dir: Path,
    intake_id: str,
    line_ids: list[str],
    provider: LLMProvider,
    context: ResearchContext,
) -> None:
    """Research the given lines, a few at a time, writing each result as it lands."""
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_LINES)

    async def one(line_id: str) -> None:
        async with semaphore:
            await _research_line(output_dir, intake_id, line_id, provider, context)

    await asyncio.gather(*(one(line_id) for line_id in line_ids))
