"""Build the data the form filler consumes at generation time.

The estimate supplies every price. The linked quote contributes descriptive
fields only; its line items and total never reach the form filler.
"""
import json
from pathlib import Path
from typing import Any

from app.estimates import store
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

    quote_id = data.get("quote_id")
    if quote_id:
        quote_file = Path(output_dir) / "quote-analysis" / f"{quote_id}.json"
        if quote_file.exists():
            extracted = json.loads(quote_file.read_text()).get("extracted_data") or {}
            for key in QUOTE_MERGE_FIELDS:
                value = extracted.get(key)
                if value is not None and data.get(key) is None:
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
