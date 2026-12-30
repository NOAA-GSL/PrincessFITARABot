"""The vendor quote's price for a line research could not price.

The estimate never copies quote prices on its own. A person may apply the
quote's unit price to a line, but only after research has been tried on it and
found nothing, and the package then says which lines are priced that way. This
module owns that rule and the lookup into the quote.
"""
import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from app.estimates.quote_data import load_quote_extracted
from app.models.estimate import MAX_UNIT_PRICE, Estimate, EstimateLine

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")


class NoQuotePriceError(Exception):
    """A line named for a quote price has none on offer."""

    def __init__(self, line_id: str) -> None:
        super().__init__(line_id)
        self.line_id = line_id


def eligible(line: EstimateLine) -> bool:
    """True when research was tried on a quote item and left it unpriced.

    The evidence of a miss is a failed or lost run, or a finished one that left
    a note. A line finished without a note was never searched (the user priced
    it while it waited) or was priced by its last search; deleting what that
    search found does not make it a miss. A later search that finds nothing
    new leaves a note, so a line the user then strips of its sources is one.
    """
    researched = (
        line.research_status == "failed"
        or line.research_is_stale()
        or (line.research_status == "done" and bool((line.research_note or "").strip()))
    )
    return (
        line.quote_item_index is not None
        and not line.sources
        and line.manual_unit_price is None
        and line.quote_unit_price is None
        and researched
    )


def _positive(value: object) -> Decimal | None:
    """``value`` as a positive, finite decimal, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        # str() refuses an int of thousands of digits.
        return None
    return number if number.is_finite() and number > 0 else None


def item_unit_price(item: object) -> float | None:
    """A quote line item's unit price in whole cents, or None when it has none.

    The stated unit price wins. Without one, the line total over the quantity.
    Never raises: a value the decimal arithmetic cannot handle has no price.
    """
    if not isinstance(item, dict):
        return None
    try:
        unit = _positive(item.get("unit_price"))
        if unit is None:
            total, quantity = _positive(item.get("total")), _positive(item.get("quantity"))
            if total is None or quantity is None:
                return None
            unit = total / quantity
        if unit > MAX_UNIT_PRICE:
            # Also keeps a number too wide for the context away from quantize.
            return None
        price = float(unit.quantize(_CENT, rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    return price if 0.01 <= price <= MAX_UNIT_PRICE else None


def offers(estimate: Estimate, output_dir: Path) -> dict[str, float]:
    """The quote's unit price for every eligible line whose quote item has one.

    Keyed by line ID. The quote is read only when some line is eligible; a
    quote that is missing or unreadable gives no offers. Never raises: an
    offer decorates a response and must not fail a read, or mask a write that
    has already been committed.
    """
    try:
        return _offers(estimate, output_dir)
    except Exception as e:
        # Type only, no traceback: an error's text can repeat what the quote holds.
        logger.warning(
            "Could not work out the quote prices on offer for %s (%s)", estimate.intake_id, type(e).__name__
        )
        return {}


def _offers(estimate: Estimate, output_dir: Path) -> dict[str, float]:
    waiting = [line for line in estimate.lines if eligible(line)]
    if not waiting:
        return {}
    extracted = load_quote_extracted(output_dir, estimate.seeded_from_quote_id) or {}
    items = extracted.get("line_items")
    if not isinstance(items, list):
        return {}
    found: dict[str, float] = {}
    for line in waiting:
        index = line.quote_item_index
        if index is None or not 0 <= index < len(items):
            continue
        price = item_unit_price(items[index])
        if price is not None:
            found[line.id] = price
    return found


def apply(estimate: Estimate, output_dir: Path, line_ids: list[str] | None) -> list[str]:
    """Price lines from the quote, in place. Returns the IDs of the lines priced.

    With ``line_ids`` every named line must have an offer; otherwise
    ``NoQuotePriceError`` names the first that does not and nothing is changed.
    Without, every line with an offer is priced.
    """
    on_offer = offers(estimate, output_dir)
    if line_ids is not None:
        for line_id in line_ids:
            if line_id not in on_offer:
                raise NoQuotePriceError(line_id)
        on_offer = {line_id: on_offer[line_id] for line_id in line_ids}
    for line in estimate.lines:
        if line.id in on_offer:
            line.quote_unit_price = on_offer[line.id]
    return list(on_offer)
