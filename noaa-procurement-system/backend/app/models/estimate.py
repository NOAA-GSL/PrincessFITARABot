"""Independent cost estimate models.

The estimate is the price basis for the IGCE. It is stored separately from the
vendor quote: a quote may supply the items (description, part number,
quantity), and its prices are never copied on their own. A person may apply
the quote's unit price to a line research could not price; that is recorded
as its own basis, ``vendor_quote``, and stated on the documents.
"""
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from statistics import median
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.models.text import TextBody

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PriceBasis = Literal["median", "override", "unsourced", "vendor_quote"]
ResearchStatus = Literal["idle", "running", "done", "failed"]
# Sources whose highest price is more than this many times the lowest are
# probably not pricing the same thing (an accessory, a refurbished unit).
SOURCES_DISAGREE_RATIO = Decimal("1.5")
# A run with no result after this long was lost (its process died); nothing
# will ever finish it.
RESEARCH_STALE_AFTER = timedelta(minutes=5)
# A price is at least one cent and finite. Anything smaller would round to
# $0.00 and still count as "priced". The upper bounds keep every total well
# inside what the decimal arithmetic below can round.
MAX_UNIT_PRICE = 1_000_000_000
MAX_QUANTITY = 1_000_000
Price = Annotated[float, Field(ge=0.01, le=MAX_UNIT_PRICE, allow_inf_nan=False)]
Quantity = Annotated[int, Field(ge=1, le=MAX_QUANTITY)]

_CENT = Decimal("0.01")


def _dec(value: float) -> Decimal:
    """Exact decimal for a price as written (0.1 stays 0.1, not 0.1000000000000000055)."""
    return Decimal(str(value))


def _cents(value: Decimal) -> float:
    """Round half up to whole cents."""
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


class SourceType(str, Enum):
    GSA_ADVANTAGE = "gsa_advantage"
    MANUFACTURER_LIST = "manufacturer_list"
    MANUFACTURER_QUOTE = "manufacturer_quote"
    COMMERCIAL_CATALOG = "commercial_catalog"
    PRIOR_PURCHASE = "prior_purchase"
    OTHER = "other"


class PriceSourceInput(TextBody):
    """Request model for adding a price source to a line."""
    source_type: SourceType
    name: NonEmptyStr
    reference: NonEmptyStr = Field(..., description="URL or document reference")
    unit_price: Price
    as_of_date: str = Field(..., description="ISO date the price was observed")
    note: str | None = None

    @field_validator("as_of_date")
    @classmethod
    def _iso_date(cls, v: str) -> str:
        return date.fromisoformat(v).isoformat()


class PriceSourceUpdate(TextBody):
    """Request model for editing a price source. Unset fields are left alone."""
    source_type: SourceType | None = None
    name: str | None = None
    reference: str | None = None
    unit_price: float | None = None
    as_of_date: str | None = None
    note: str | None = None


class PriceSource(PriceSourceInput):
    """A cited, independent price for one line."""
    # Read from stored estimates too, some of them older than the rule for a body's text.
    refuse_unstorable_text: ClassVar[bool] = False
    id: str
    found_by: Literal["user", "agent"] = "user"
    # The product the price is of, as the research named it, when the item was described
    # without a manufacturer or a part number and the research chose a product to fit the
    # description. Nothing confirms that it is the item wanted. None for a price of the item
    # itself, and for a source a person entered.
    priced_product: str | None = None


class EstimateLineCreate(TextBody):
    """Request model for adding a line by hand."""
    description: NonEmptyStr
    part_number: str | None = None
    manufacturer: str | None = None
    quantity: Quantity = 1


class EstimateLineUpdate(TextBody):
    """Request model for editing a line. Unset fields are left alone; an
    explicit null clears ``manual_unit_price`` or ``manual_note``."""
    description: str | None = None
    part_number: str | None = None
    manufacturer: str | None = None
    quantity: int | None = None
    manual_unit_price: float | None = None
    manual_note: str | None = None


class EstimateLine(BaseModel):
    """One item being estimated, with its price evidence."""
    id: str
    description: NonEmptyStr
    part_number: str | None = None
    manufacturer: str | None = None
    quantity: Quantity = 1
    sources: list[PriceSource] = Field(default_factory=list)
    # With sources present this is an override of the median; with none it is
    # the price for a line where no independent pricing could be found. Either
    # way it must be explained in manual_note.
    manual_unit_price: Price | None = None
    manual_note: str | None = None
    # Agent research. Written by app.research.runner, never by request bodies.
    research_status: ResearchStatus = "idle"
    # When the line's run last showed it was alive; see research_is_stale.
    research_started_at: str | None = None
    # The run that marked the line. Only that run may write its result.
    research_run_id: str | None = None
    # Why a run ended with no new sources, or why it failed. On a finished
    # line the note is the evidence that a search was made and came up short;
    # a line finished without one was never searched or had its findings
    # removed (see app.estimates.quote_price.eligible).
    research_note: str | None = None
    # Google's "search suggestions" HTML, which must be shown with its results.
    research_search_suggestions: str | None = None
    # Position of the quote line item this line was seeded from, in
    # ``line_items`` of the quote the estimate was seeded from. Set when
    # seeding, never by a request body.
    quote_item_index: int | None = None
    # The quote's unit price, once the person applied it because research
    # found no independent price. Written by app.estimates.quote_price only.
    # It stands only on a line with no sources and no manual price; either of
    # those takes precedence.
    quote_unit_price: Price | None = None

    @model_validator(mode="after")
    def _manual_price_needs_note(self) -> "EstimateLine":
        if self.manual_unit_price is not None and not (self.manual_note or "").strip():
            raise ValueError("manual_note is required when manual_unit_price is set")
        return self

    def resolve_basis(self) -> PriceBasis | None:
        if self.sources:
            return "override" if self.manual_unit_price is not None else "median"
        if self.manual_unit_price is not None:
            return "unsourced"
        return "vendor_quote" if self.quote_unit_price is not None else None

    def resolve_suggested_price(self) -> float | None:
        """Median of the source prices, whether or not it has been overridden."""
        if not self.sources:
            return None
        return _cents(median(_dec(s.unit_price) for s in self.sources))

    def resolve_sources_disagree(self) -> bool:
        """True when the sources are too far apart to be prices for one item."""
        if len(self.sources) < 2:
            return False
        prices = [_dec(s.unit_price) for s in self.sources]
        return max(prices) > min(prices) * SOURCES_DISAGREE_RATIO

    def resolve_unit_price(self) -> float | None:
        if self.manual_unit_price is not None:
            return _cents(_dec(self.manual_unit_price))
        if self.sources:
            return self.resolve_suggested_price()
        if self.quote_unit_price is not None:
            return _cents(_dec(self.quote_unit_price))
        return None

    def clear_manual_price(self) -> None:
        self.manual_unit_price = None
        self.manual_note = None

    def research_is_stale(self, now: datetime | None = None) -> bool:
        """True for a line still marked running long after its run last did anything.

        ``research_started_at`` is refreshed for every waiting line each time
        the run starts on another one, so a long queue does not look stale.
        """
        if self.research_status != "running":
            return False
        if not self.research_started_at:
            return True
        try:
            started = datetime.fromisoformat(self.research_started_at)
        except ValueError:
            # Nothing can be learned from it, so nothing says the run is alive.
            return True
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        return (now or datetime.now(UTC)) - started > RESEARCH_STALE_AFTER

    def resolve_extended_price(self) -> float | None:
        unit = self.resolve_unit_price()
        return None if unit is None else _cents(_dec(unit) * self.quantity)


class Estimate(BaseModel):
    """Stored estimate record, one per intake."""
    intake_id: str
    lines: list[EstimateLine] = Field(default_factory=list)
    seeded_from_quote_id: str | None = None
    created_at: str
    updated_at: str
    # Counts writes; set by the store. Clients use it to order responses.
    revision: int = 0


class EstimateSeedRequest(TextBody):
    """Request model for creating (or re-creating) an estimate."""
    quote_id: str | None = None
    replace: bool = False


class ResearchRequest(TextBody):
    """Request model for starting agent research."""
    # None means every line that qualifies.
    line_ids: list[str] | None = None
    # Research again a line that already has agent-found sources, or one
    # priced from the vendor quote.
    force: bool = False


class QuotePriceRequest(TextBody):
    """Request model for pricing lines from the vendor quote."""
    # None means every line with a quote price on offer.
    line_ids: list[str] | None = None


class EstimateLineResponse(EstimateLine):
    """A line plus its computed pricing."""
    suggested_unit_price: float | None = None
    selected_unit_price: float | None = None
    price_basis: PriceBasis | None = None
    extended_price: float | None = None
    priced: bool = False
    # A prompt to look at the sources; it does not stop the line being priced.
    sources_disagree: bool = False
    # The quote's unit price, offered when research has finished without
    # finding a price for this line; None otherwise.
    quote_price_offer: float | None = None


def _line_fields(line: EstimateLine) -> dict:
    """A line's stored fields, with a lost research run reported as failed."""
    fields = line.model_dump()
    if line.research_is_stale():
        fields["research_status"] = "failed"
        fields["research_note"] = "Research timed out"
    return fields


class EstimateResponse(BaseModel):
    """An estimate plus computed totals and readiness."""
    intake_id: str
    lines: list[EstimateLineResponse]
    seeded_from_quote_id: str | None = None
    created_at: str
    updated_at: str
    revision: int = 0
    base_year_total: float
    ready: bool

    @classmethod
    def from_estimate(
        cls, estimate: Estimate, quote_offers: dict[str, float] | None = None
    ) -> "EstimateResponse":
        offers = quote_offers or {}
        lines = [
            EstimateLineResponse(
                **_line_fields(line),
                suggested_unit_price=line.resolve_suggested_price(),
                selected_unit_price=line.resolve_unit_price(),
                price_basis=line.resolve_basis(),
                extended_price=line.resolve_extended_price(),
                priced=line.resolve_unit_price() is not None,
                sources_disagree=line.resolve_sources_disagree(),
                quote_price_offer=offers.get(line.id),
            )
            for line in estimate.lines
        ]
        return cls(
            intake_id=estimate.intake_id,
            lines=lines,
            seeded_from_quote_id=estimate.seeded_from_quote_id,
            created_at=estimate.created_at,
            updated_at=estimate.updated_at,
            revision=estimate.revision,
            base_year_total=_cents(sum((_dec(ln.extended_price or 0.0) for ln in lines), Decimal(0))),
            # A line still being researched may be about to change price.
            ready=bool(lines) and all(
                ln.priced and ln.research_status != "running" for ln in lines
            ),
        )
