"""Build the data the form filler consumes at generation time.

The estimate supplies every price. The linked quote contributes descriptive
fields only; its line items and total never reach the form filler, and money
amounts are removed from its free text.
"""
import re
from pathlib import Path
from typing import Any

from app.estimates import store
from app.estimates.quote_data import load_quote_extracted
from app.models.estimate import EstimateResponse

# Quote fields that may be merged into generation data. Deliberately excludes
# ``line_items`` and ``total_amount``. ``raw_text`` is kept because the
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


# Free-text quote fields. They are pasted into narrative prompts, so the
# quote's prices are removed from them first.
_QUOTE_FREE_TEXT_FIELDS = ("product_description", "raw_text")

_PRICE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?"            # $7,777.77   $ 12   $15555
    r"|\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b"  # 15,555.54   1,200
    r"|\b\d+\.\d{2}\b"                    # 7777.77
)


def strip_prices(text: str) -> str:
    """Remove money amounts from quote free text.

    Best effort: it catches amounts written with a dollar sign, thousands
    separators or cents. A bare whole number ("7778") is indistinguishable from
    a quantity or model number and is left alone.
    """
    return _PRICE.sub("", text)


class EstimateNotReadyError(Exception):
    """Raised when a package is requested before its estimate is ready."""


def build_generation_data(
    intake_id: str, intake_data: dict[str, Any], output_dir: Path
) -> dict[str, Any]:
    """Return intake data merged with estimate pricing and quote descriptions."""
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

    data = dict(intake_data)

    extracted = load_quote_extracted(output_dir, data.get("quote_id")) or {}
    for key in QUOTE_MERGE_FIELDS:
        value = extracted.get(key)
        if value is not None and data.get(key) is None:
            if key in _QUOTE_FREE_TEXT_FIELDS and isinstance(value, str):
                value = strip_prices(value)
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
    data["total_amount"] = response.base_year_total
    data["estimated_value"] = f"{response.base_year_total:.2f}"
    return data
