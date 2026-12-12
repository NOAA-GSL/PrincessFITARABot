"""Independent cost estimate API endpoints."""
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import ValidationError

from app import identity
from app.config import Settings, get_settings
from app.estimates import quote_price, store
from app.estimates.merge import strip_prices
from app.estimates.quote_data import load_quote_extracted
from app.llm.factory import get_cached_llm_provider
from app.models.estimate import (
    Estimate,
    EstimateLine,
    EstimateLineCreate,
    EstimateLineUpdate,
    EstimateResponse,
    EstimateSeedRequest,
    PriceSource,
    PriceSourceInput,
    PriceSourceUpdate,
    QuotePriceRequest,
    ResearchRequest,
)
from app.research import mode, runner
from app.sourcing import service as sourcing_service

logger = logging.getLogger(__name__)
router = APIRouter()


def _new_id() -> str:
    return uuid4().hex[:12]


def _require_intake(intake_id: str, output_dir: Path) -> None:
    """Stop with "not found" when the filesystem says there is no such intake; 503 when it cannot be looked at."""
    if not identity.is_there(output_dir / "sessions" / f"intake-{intake_id}.json"):
        raise HTTPException(status_code=404, detail=f"Intake session not found: {intake_id}")


def _has_estimate(output_dir: Path, intake_id: str) -> bool:
    """Whether the intake has a stored estimate. 503 when that cannot be told just now: it is not "none"."""
    try:
        return store.exists(output_dir, intake_id)
    except OSError as e:
        raise identity.cannot_read(e) from None


def _require_estimate(estimate: Estimate | None, intake_id: str) -> Estimate:
    if estimate is None:
        raise HTTPException(status_code=404, detail=f"Estimate not found: {intake_id}")
    return estimate


def _respond(estimate: Estimate, output_dir: Path) -> EstimateResponse:
    """The estimate as clients see it, with the quote prices on offer."""
    return EstimateResponse.from_estimate(estimate, quote_price.offers(estimate, output_dir))


def _guard(intake_id: str, user: str | None, settings: Settings) -> None:
    """Someone else's intake answers exactly as one with no estimate (see identity.guard_intake)."""
    identity.guard_intake(intake_id, user, settings, f"Estimate not found: {intake_id}")


def _mutate_existing(
    settings: Settings, user: str | None, intake_id: str, apply: Callable[[Estimate | None], Estimate]
) -> EstimateResponse:
    """Apply a change to an estimate that must already exist, for someone who may see its intake.

    Checks existence before taking the lock so a request for an unknown intake
    is a plain 404 and leaves no lock file behind.
    """
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    if not _has_estimate(output_dir, intake_id):
        raise HTTPException(status_code=404, detail=f"Estimate not found: {intake_id}")
    return _respond(store.mutate(output_dir, intake_id, apply), output_dir)


def _find_line(estimate: Estimate, line_id: str) -> EstimateLine:
    for line in estimate.lines:
        if line.id == line_id:
            return line
    raise HTTPException(status_code=404, detail=f"Estimate line not found: {line_id}")


def _find_source(line: EstimateLine, source_id: str) -> PriceSource:
    for source in line.sources:
        if source.id == source_id:
            return source
    raise HTTPException(status_code=404, detail=f"Price source not found: {source_id}")


def _validation_detail(error: ValidationError) -> str:
    return "; ".join(e["msg"] for e in error.errors())


def _schedule_research(
    background_tasks: BackgroundTasks,
    output_dir: Path,
    estimate: Estimate,
    line_ids: list[str],
    run_id: str,
) -> None:
    """Research the lines marked for run ``run_id`` once the response has been sent."""
    if not line_ids:
        return
    background_tasks.add_task(
        runner.run,
        output_dir,
        estimate.intake_id,
        line_ids,
        run_id,
        get_cached_llm_provider(),
        runner.context_for(output_dir, estimate.intake_id, estimate),
    )


def _forget_agent_findings(line: EstimateLine, *, keep_manual_price: bool) -> None:
    """Drop what the agent found for a line whose part number has changed.

    Its sources are evidence for a different item. Sources the user entered
    stay: the user is the one who changed the part number.
    """
    agent_sources = [s for s in line.sources if s.found_by == "agent"]
    line.sources = [s for s in line.sources if s.found_by != "agent"]
    line.research_search_suggestions = None
    line.research_note = None
    # A run in flight keeps the line: it will see the change and research the
    # new part number instead of storing what it found for the old one.
    if line.research_status != "running" or line.research_is_stale():
        line.research_status = "idle"
    if agent_sources and not line.sources and not keep_manual_price:
        # Same rule as removing the last source: an override of a median that
        # no longer exists must not turn into an "unsourced" price.
        line.clear_manual_price()


def _lines_from_quote(quote_id: str, output_dir: Path) -> list[EstimateLine]:
    """Build estimate lines from a quote's items. Prices are never copied."""
    extracted = load_quote_extracted(output_dir, quote_id)
    if extracted is None:
        raise HTTPException(
            status_code=404, detail=f"Quote not found or not yet analyzed: {quote_id}"
        )

    lines: list[EstimateLine] = []
    for index, item in enumerate(extracted.get("line_items") or [], start=1):
        description = str(item.get("description") or "").strip() or f"Item {index}"
        try:
            quantity = max(1, int(item.get("quantity") or 1))
        except (TypeError, ValueError):
            quantity = 1
        part_number = item.get("part_number")
        manufacturer = item.get("manufacturer")
        lines.append(EstimateLine(
            id=_new_id(),
            description=description,
            part_number=str(part_number) if part_number not in (None, "") else None,
            manufacturer=(
                manufacturer.strip() if isinstance(manufacturer, str) and manufacturer.strip() else None
            ),
            quantity=quantity,
            quote_item_index=index - 1,
        ))

    # A quote with no itemized list still names what is being bought.
    if not lines:
        description = strip_prices(
            str(extracted.get("product_description") or extracted.get("product_name") or ""),
            currency_only=True,
        ).strip()
        if description:
            lines.append(EstimateLine(id=_new_id(), description=description))
    return lines


@router.get("/estimates/{intake_id}", response_model=EstimateResponse)
def get_estimate(
    intake_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Get an intake's estimate with computed totals."""
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    estimate = _require_estimate(store.load(output_dir, intake_id), intake_id)
    return _respond(estimate, output_dir)


@router.post("/estimates/{intake_id}/seed", response_model=EstimateResponse)
def seed_estimate(
    intake_id: str,
    request: EstimateSeedRequest,
    background_tasks: BackgroundTasks,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Create an estimate, from a quote's items or empty.

    In agent mode an estimate seeded from a quote is researched straight away.
    """
    output_dir = Path(settings.OUTPUT_DIR)
    identity.guard_intake(intake_id, user, settings, f"Intake session not found: {intake_id}")
    _require_intake(intake_id, output_dir)
    if request.quote_id:
        # The lines are copied from the quote: it must be one this person may see.
        identity.guard_quote(
            request.quote_id, user, settings, f"Quote not found or not yet analyzed: {request.quote_id}"
        )
    lines = _lines_from_quote(request.quote_id, output_dir) if request.quote_id else []
    research = bool(request.quote_id) and mode.effective_research_mode() == "agent"
    run_id = _new_id()
    started: list[str] = []

    def apply(current: Estimate | None) -> Estimate:
        if current is not None and not request.replace:
            raise HTTPException(
                status_code=409,
                detail="An estimate already exists for this intake. Pass replace=true to reset it.",
            )
        now = datetime.now(UTC).isoformat()
        if research:
            started.extend(runner.mark_running(lines, run_id))
        return Estimate(
            intake_id=intake_id,
            lines=lines,
            seeded_from_quote_id=request.quote_id,
            created_at=now,
            updated_at=now,
        )

    estimate = store.mutate(output_dir, intake_id, apply)
    # Sourcing works from the lines, so start it now rather than when the
    # Compliance step is first shown. It is secondary to the estimate: nothing
    # here may fail the seed. Background tasks run one after another, so the
    # short ones (SAM lookups, one suggestion call) go before price research,
    # which can take minutes in agent mode.
    try:
        sourcing_service.schedule(background_tasks, output_dir, intake_id)
    except FileNotFoundError:
        pass
    except Exception as exc:
        logger.warning("Could not start sourcing for %s: %s", intake_id, type(exc).__name__)
    if request.quote_id:
        try:
            sourcing_service.mark_suggestion_pending(output_dir, intake_id)
        except Exception as exc:
            logger.warning("Could not mark suggestion pending for %s: %s", intake_id, type(exc).__name__)
        background_tasks.add_task(sourcing_service.suggest_and_store, output_dir, intake_id)
    _schedule_research(background_tasks, output_dir, estimate, started, run_id)
    return _respond(estimate, output_dir)


@router.post("/estimates/{intake_id}/research", response_model=EstimateResponse)
def start_research(
    intake_id: str,
    request: ResearchRequest,
    background_tasks: BackgroundTasks,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Start agent research on the estimate's unpriced lines, or on given lines."""
    if mode.effective_research_mode() != "agent":
        raise HTTPException(
            status_code=409,
            detail="Price research is not available with the configured LLM provider.",
        )
    # After the mode check, where an intake with no estimate is turned away too.
    _guard(intake_id, user, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    if not _has_estimate(output_dir, intake_id):
        raise HTTPException(status_code=404, detail=f"Estimate not found: {intake_id}")
    run_id = _new_id()
    started: list[str] = []

    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        started.extend(runner.mark_running(
            estimate.lines, run_id, line_ids=request.line_ids, force=request.force
        ))
        return estimate

    estimate = store.mutate(output_dir, intake_id, apply)
    _schedule_research(background_tasks, output_dir, estimate, started, run_id)
    return _respond(estimate, output_dir)


@router.post("/estimates/{intake_id}/quote-prices", response_model=EstimateResponse)
def apply_quote_prices(
    intake_id: str,
    request: QuotePriceRequest,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Price lines research could not price from the vendor quote.

    Without ``line_ids``, every line with a quote price on offer.
    """
    output_dir = Path(settings.OUTPUT_DIR)

    def price_from_quote(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        for line_id in request.line_ids or []:
            _find_line(estimate, line_id)
        try:
            priced = quote_price.apply(estimate, output_dir, request.line_ids)
        except quote_price.NoQuotePriceError as e:
            description = _find_line(estimate, e.line_id).description
            raise HTTPException(
                status_code=409,
                detail=(
                    f'No quote price is on offer for "{description}". Research must have '
                    "finished without finding a price, and the quote must price the item."
                ),
            ) from e
        if not priced:
            raise HTTPException(status_code=409, detail="No line is waiting for a quote price.")
        return estimate

    return _mutate_existing(settings, user, intake_id, price_from_quote)


@router.delete(
    "/estimates/{intake_id}/lines/{line_id}/quote-price", response_model=EstimateResponse
)
def remove_quote_price(
    intake_id: str,
    line_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Stop pricing a line from the vendor quote."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        _find_line(estimate, line_id).quote_unit_price = None
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)


@router.post("/estimates/{intake_id}/lines", response_model=EstimateResponse)
def add_line(
    intake_id: str,
    request: EstimateLineCreate,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Add a line to the estimate."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        estimate.lines.append(EstimateLine(id=_new_id(), **request.model_dump()))
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)


@router.patch("/estimates/{intake_id}/lines/{line_id}", response_model=EstimateResponse)
def update_line(
    intake_id: str,
    line_id: str,
    request: EstimateLineUpdate,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Edit a line, including its manual price and note."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        line = _find_line(estimate, line_id)
        changes = request.model_dump(exclude_unset=True)
        merged = {**line.model_dump(), **changes}
        try:
            updated = EstimateLine.model_validate(merged)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=_validation_detail(e)) from e
        if (updated.part_number or "").strip() != (line.part_number or "").strip():
            _forget_agent_findings(updated, keep_manual_price="manual_unit_price" in changes)
            # The quote price stood because research found nothing for the
            # item; with a new part number this is no longer that item.
            updated.quote_unit_price = None
        if updated.manual_unit_price is not None:
            # A price the person entered replaces one taken from the quote.
            updated.quote_unit_price = None
        estimate.lines[estimate.lines.index(line)] = updated
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)


@router.delete("/estimates/{intake_id}/lines/{line_id}", response_model=EstimateResponse)
def delete_line(
    intake_id: str,
    line_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Remove a line from the estimate."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        estimate.lines.remove(_find_line(estimate, line_id))
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)


@router.post(
    "/estimates/{intake_id}/lines/{line_id}/sources", response_model=EstimateResponse
)
def add_source(
    intake_id: str,
    line_id: str,
    request: PriceSourceInput,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Add a cited price source to a line."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        line = _find_line(estimate, line_id)
        if not line.sources and line.manual_unit_price is not None:
            # A price entered because no source could be found is superseded by
            # the first real source; its reason is no longer true.
            line.clear_manual_price()
        # Independent evidence replaces a price taken from the quote.
        line.quote_unit_price = None
        line.sources.append(PriceSource(id=_new_id(), found_by="user", **request.model_dump()))
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)


@router.patch(
    "/estimates/{intake_id}/lines/{line_id}/sources/{source_id}",
    response_model=EstimateResponse,
)
def update_source(
    intake_id: str,
    line_id: str,
    source_id: str,
    request: PriceSourceUpdate,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Edit a price source."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        line = _find_line(estimate, line_id)
        source = _find_source(line, source_id)
        merged = {**source.model_dump(), **request.model_dump(exclude_unset=True)}
        try:
            updated = PriceSource.model_validate(merged)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=_validation_detail(e)) from e
        if (updated.unit_price, updated.reference) != (source.unit_price, source.reference):
            # Whoever changes the price or where it is cited now vouches for
            # it, so a later research run must not replace it.
            updated.found_by = "user"
        line.sources[line.sources.index(source)] = updated
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)


@router.delete(
    "/estimates/{intake_id}/lines/{line_id}/sources/{source_id}",
    response_model=EstimateResponse,
)
def delete_source(
    intake_id: str,
    line_id: str,
    source_id: str,
    user: str | None = Depends(identity.current_user),
    settings: Settings = Depends(get_settings),
) -> EstimateResponse:
    """Remove a price source from a line."""
    def apply(current: Estimate | None) -> Estimate:
        estimate = _require_estimate(current, intake_id)
        line = _find_line(estimate, line_id)
        line.sources.remove(_find_source(line, source_id))
        if not line.sources and line.manual_unit_price is not None:
            # An override of a median that no longer exists would otherwise turn
            # into an "unsourced" price carrying the override's note as its reason.
            line.clear_manual_price()
        return estimate

    return _mutate_existing(settings, user, intake_id, apply)
