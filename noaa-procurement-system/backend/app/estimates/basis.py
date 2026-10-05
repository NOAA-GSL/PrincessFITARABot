"""What a procurement's package is priced from.

The independent estimate is the default. A procurement can opt out and be
priced from its vendor quote, clearly labelled, but only where price research
is manual: where the agent runs, every line can be priced independently, so
the opt-out is not honoured and generation asks for an estimate again.
"""
from typing import Any

from app.models.intake import IntakePriceBasis
from app.research import mode

INDEPENDENT_ESTIMATE: IntakePriceBasis = "independent_estimate"
VENDOR_QUOTE: IntakePriceBasis = "vendor_quote"


def effective_price_basis(intake_data: dict[str, Any]) -> IntakePriceBasis:
    """The basis generation honours: the opt-out counts only in manual mode."""
    opted_out = intake_data.get("price_basis") == VENDOR_QUOTE
    if opted_out and mode.effective_research_mode() == "manual":
        return VENDOR_QUOTE
    return INDEPENDENT_ESTIMATE


def quote_has_prices(extracted: dict[str, Any] | None) -> bool:
    """True when an analysed quote has a positive total, stated or summed."""
    return quote_total(extracted) is not None


def quote_total(extracted: dict[str, Any] | None) -> float | None:
    """The quote's positive total as stated, or the sum of its line items."""
    if not extracted:
        return None
    if extracted.get("total_amount"):
        total = float(extracted["total_amount"])
    else:
        items = extracted.get("line_items") or []
        total = float(sum(item.get("total") or 0 for item in items))
    # Summed line totals can carry float noise; the estimate path works in cents too.
    total = round(total, 2)
    return total if total > 0 else None


def vendor_quote_statement(data: dict[str, Any]) -> str:
    """The sentence an IGCE priced from the quote opens with.

    Parts that are not known are left out of the sentence.
    """
    quote = "vendor quote"
    if data.get("quote_number"):
        quote += f" {data['quote_number']}"
    if data.get("vendor_name"):
        quote += f" from {data['vendor_name']}"
    if data.get("quote_date"):
        quote += f", dated {data['quote_date']}"
    return f"This estimate is based on {quote}. Independent market research was not performed."
