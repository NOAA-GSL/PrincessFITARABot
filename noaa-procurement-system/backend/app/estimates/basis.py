"""What a procurement's package is priced from.

The independent estimate is the default. A procurement can opt out and be
priced from its vendor quote, clearly labelled, but only where price research
is manual: where the agent runs, research is tried on every line first, so the
opt-out is not honoured and generation asks for an estimate again. On the
estimate path a line research could not price may still take the quote's
price, one line at a time (see app.estimates.quote_price); the package then
records that some, or every, line was priced that way.
"""
from typing import Any

from app.models.intake import IntakePriceBasis
from app.models.package import PackagePriceBasis
from app.research import mode

INDEPENDENT_ESTIMATE: IntakePriceBasis = "independent_estimate"
VENDOR_QUOTE: IntakePriceBasis = "vendor_quote"
# A package record's basis when some, but not all, of its lines were priced
# from the quote because research found no independent price for them.
PARTLY_VENDOR_QUOTE: PackagePriceBasis = "partly_vendor_quote"
# How many quote-priced lines the IGCE sentence names before summing up.
LISTED_LINES = 10
# What a description cut short for the sentence ends with.
ELLIPSIS = "..."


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


def quote_reference(data: dict[str, Any]) -> str:
    """How a quote is cited: "vendor quote Q-1 from Acme, dated 2026-09-30".

    Parts that are not known are left out.
    """
    quote = "vendor quote"
    if data.get("quote_number"):
        quote += f" {data['quote_number']}"
    if data.get("vendor_name"):
        quote += f" from {data['vendor_name']}"
    if data.get("quote_date"):
        quote += f", dated {data['quote_date']}"
    return quote


def vendor_quote_statement(data: dict[str, Any]) -> str:
    """The sentence an IGCE priced from the quote opens with."""
    return (
        f"This estimate is based on {quote_reference(data)}. "
        "Independent market research was not performed."
    )


def quote_priced_statement(descriptions: list[str], total_lines: int, reference: str) -> str:
    """The sentence an IGCE opens with when lines are priced from the quote.

    ``descriptions`` are the quote-priced lines; ``reference`` cites the quote.
    Research was performed on these lines and found nothing, which is what the
    sentence says.
    """
    count = len(descriptions)
    reason = "because independent market research found no published price for"
    if total_lines <= 1:
        return f"The one line is priced from {reference}, {reason} it."
    if count >= total_lines:
        return f"Every line is priced from {reference}, {reason} them."
    listed = "; ".join(descriptions[:LISTED_LINES])
    if count > LISTED_LINES:
        listed += f"; and {count - LISTED_LINES} more"
    # A description cut short already ends with an ellipsis; a stop after it
    # would read as four dots.
    stop = "" if listed.endswith(ELLIPSIS) else "."
    if count == 1:
        return f"1 of {total_lines} lines is priced from {reference}, {reason} it: {listed}{stop}"
    return (
        f"{count} of {total_lines} lines are priced from {reference}, {reason} them: {listed}{stop}"
    )


def package_price_basis(data: dict[str, Any]) -> PackagePriceBasis:
    """What a package's record says it was priced from, given its generation data."""
    quote_priced = len(data.get("quote_priced_lines") or [])
    if not quote_priced:
        return data["price_basis"]
    all_lines = quote_priced >= len(data.get("line_items") or [])
    return VENDOR_QUOTE if all_lines else PARTLY_VENDOR_QUOTE


def quote_priced_warnings(data: dict[str, Any]) -> list[str]:
    """The package warning for lines priced from the quote, if there are any."""
    count = len(data.get("quote_priced_lines") or [])
    if not count:
        return []
    lines = "1 line is" if count == 1 else f"{count} lines are"
    return [f"{lines} priced from the vendor quote because research found no independent price."]
