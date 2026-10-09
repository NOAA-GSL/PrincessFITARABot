"""Build the data the form filler consumes at generation time.

By default the estimate supplies every price. The linked quote contributes
descriptive fields only; its line items and total never reach the form
filler, and money amounts are removed from its free text. An estimate line
may itself carry the quote's unit price, applied by a person because research
found nothing for it; those lines are listed so the IGCE and the package can
say so.

A procurement opted out of the independent estimate (see app.estimates.basis)
is priced from the quote instead: its line items and total are used as they
are, its free text is left alone, and the IGCE says so.
"""
import re
from pathlib import Path
from typing import Any

from app.estimates import basis, store
from app.estimates.quote_data import load_quote_extracted
from app.models.estimate import EstimateResponse

# Quote fields that may be merged into generation data. Deliberately excludes
# ``line_items`` and ``total_amount``; the opted-out path sets those itself. ``raw_text`` is kept because the
# narrative prompts use it for product context.
QUOTE_MERGE_FIELDS = (
    "vendor_name",
    "product_name",
    "product_description",
    "quote_number",
    "quote_date",
    "period_start",
    "period_end",
    "raw_text",
)
# How much of a line's description the IGCE statement quotes, and how much of
# that must survive for the cut to fall at a word boundary rather than mid-word.
QUOTE_PRICED_DESCRIPTION_LENGTH = 80
QUOTE_PRICED_WORD_CUT = 40


# Free-text quote fields, and whether only amounts marked as currency are
# removed from them. ``product_description`` is printed on the forms as written,
# so a specification such as "9.40 GHz" or "1,000 nodes" must survive.
# ``raw_text`` only feeds narrative prompts, where a stray quote price does more
# harm than a lost number.
_QUOTE_FREE_TEXT_FIELDS = {"product_description": True, "raw_text": False}

_CURRENCY_AMOUNT = r"(?:US\$|\bUSD|\$)\s*\d+(?:,\d{3})*(?:\.\d+)?"  # $7,777.77  USD 15555  US$12
_CURRENCY_PRICE = re.compile(_CURRENCY_AMOUNT)
# The unmarked forms must not start inside a word or part number ("RS-900.10").
_ANY_PRICE = re.compile(
    _CURRENCY_AMOUNT
    + r"|(?<![\w.-])\d{1,3}(?:,\d{3})+\.\d{2}\b"  # 15,555.54
    + r"|(?<![\w.-])\d+\.\d{2}(?=\b|ea\b)"        # 7777.77   7777.77ea
)


def strip_prices(text: str, *, currency_only: bool = False) -> str:
    """Remove money amounts from quote free text.

    Best effort. With ``currency_only`` only amounts marked with ``$``, ``US$``
    or ``USD`` go. Otherwise any number written with cents goes too. A bare
    whole number ("7778", "1,000") is indistinguishable from a quantity or
    model number and is always left alone.
    """
    return (_CURRENCY_PRICE if currency_only else _ANY_PRICE).sub("", text)


def _listed_description(description: str) -> str:
    """A line's description as the IGCE statement lists it: cut, no trailing stop.

    A long description is cut at the last word boundary, unless that would
    leave too little of it, and ends with an ellipsis.
    """
    text = description.strip()
    if len(text) > QUOTE_PRICED_DESCRIPTION_LENGTH:
        head = text[: QUOTE_PRICED_DESCRIPTION_LENGTH - len(basis.ELLIPSIS)]
        space = head.rfind(" ")
        if space >= QUOTE_PRICED_WORD_CUT:
            head = head[:space]
        cut = head.rstrip(" .;,")
        return f"{cut}{basis.ELLIPSIS}" if cut else "Item"
    return text.rstrip(" .;") or "Item"


class EstimateNotReadyError(Exception):
    """Raised when a package is requested before its estimate is ready."""


def build_generation_data(
    intake_id: str, intake_data: dict[str, Any], output_dir: Path
) -> dict[str, Any]:
    """Return intake data merged with pricing and quote descriptions.

    ``price_basis`` in the result says where the prices came from.
    """
    data = dict(intake_data)
    if basis.effective_price_basis(data) == basis.VENDOR_QUOTE:
        return _from_quote(data, output_dir)

    estimate = store.load(output_dir, intake_id)
    if estimate is None:
        raise EstimateNotReadyError(
            "This procurement has no cost estimate yet. Complete the Estimate step first."
        )
    response = EstimateResponse.from_estimate(estimate)
    if not response.ready:
        raise EstimateNotReadyError(
            "The cost estimate is not ready: every line needs a cited source, "
            "or a price with a reason. Complete the Estimate step first."
        )

    extracted = load_quote_extracted(output_dir, data.get("quote_id")) or {}
    for key in QUOTE_MERGE_FIELDS:
        value = extracted.get(key)
        if value is not None and data.get(key) is None:
            if key in _QUOTE_FREE_TEXT_FIELDS and isinstance(value, str):
                value = strip_prices(value, currency_only=_QUOTE_FREE_TEXT_FIELDS[key])
            data[key] = value

    data["line_items"] = [
        {
            "description": line.description,
            "part_number": line.part_number,
            "quantity": line.quantity,
            "unit_price": line.selected_unit_price,
            "total": line.extended_price,
            "extended_price": line.extended_price,
        }
        for line in response.lines
    ]
    # Lines the person priced from the quote because research found nothing.
    # The IGCE and the package say which ones; everything else about this
    # path is unchanged.
    quote_priced = [ln for ln in response.lines if ln.price_basis == "vendor_quote"]
    data["quote_priced_lines"] = [_listed_description(ln.description) for ln in quote_priced]
    if quote_priced:
        # Cited as the quote the lines were seeded from, not the intake's
        # current quote, which may be a different one.
        seeded = load_quote_extracted(output_dir, estimate.seeded_from_quote_id) or {}
        reference = basis.quote_reference(seeded)
        # With no number, vendor or date, the bare phrase needs its article.
        data["quote_priced_reference"] = (
            reference if reference != "vendor quote" else "the vendor quote"
        )
    data["total_amount"] = response.base_year_total
    data["estimated_value"] = f"{response.base_year_total:.2f}"
    data["price_basis"] = basis.INDEPENDENT_ESTIMATE
    return data


def _from_quote(data: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """Generation data for a procurement priced from its vendor quote."""
    extracted = load_quote_extracted(output_dir, data.get("quote_id"))
    if extracted is None or not basis.quote_has_prices(extracted):
        raise EstimateNotReadyError(
            "This procurement is priced from its vendor quote, but the quote has no "
            "prices. Fix the quote's prices, or switch back to the independent "
            "estimate on the Estimate step."
        )
    # The quote is the basis now, so its prices stay in the free text.
    for key in QUOTE_MERGE_FIELDS:
        value = extracted.get(key)
        if value is not None and data.get(key) is None:
            data[key] = value
    data["line_items"] = [
        {
            "description": item.get("description"),
            "part_number": item.get("part_number"),
            "quantity": item.get("quantity", 1),
            "unit_price": item.get("unit_price"),
            "total": item.get("total"),
            "extended_price": item.get("total"),
        }
        for item in extracted.get("line_items") or []
    ]
    total = basis.quote_total(extracted)
    data["total_amount"] = total
    data["estimated_value"] = f"{total:.2f}"
    data["price_basis"] = basis.VENDOR_QUOTE
    return data
