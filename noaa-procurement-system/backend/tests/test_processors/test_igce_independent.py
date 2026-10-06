"""Regression: the generated IGCE is priced from the estimate, never the quote."""
import json
from pathlib import Path

import pytest

from app.estimates import store
from app.estimates.merge import build_generation_data
from app.models.estimate import Estimate, EstimateLine, PriceSource

pytestmark = pytest.mark.usefixtures("aoml_defaults")

QUOTE_UNIT_PRICE = 7777.77
QUOTE_TOTAL = 15555.54
ESTIMATE_UNIT_PRICE = 6100.0


def _all_cell_values(workbook) -> list:
    return [
        cell.value
        for sheet in workbook
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    ]


def test_quote_prices_never_reach_the_igce(tmp_path: Path, filler_factory) -> None:
    from openpyxl import load_workbook

    output_dir = tmp_path / "output"
    (output_dir / "quote-analysis").mkdir(parents=True)
    (output_dir / "quote-analysis" / "q-1.json").write_text(json.dumps({
        "quote_id": "q-1",
        "extracted_data": {
            "vendor_name": "Acme Reseller",
            "product_description": "Rack server",
            "total_amount": QUOTE_TOTAL,
            "line_items": [
                {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
                 "unit_price": QUOTE_UNIT_PRICE, "total": QUOTE_TOTAL},
            ],
        },
    }))
    store.mutate(output_dir, "PR-IGCE-1", lambda current: Estimate(
        intake_id="PR-IGCE-1",
        lines=[EstimateLine(
            id="l1", description="Rack server", part_number="RS-900", quantity=2,
            sources=[PriceSource(
                id="s1", source_type="gsa_advantage", name="GSA Advantage",
                reference="https://www.gsaadvantage.gov/item/123",
                unit_price=ESTIMATE_UNIT_PRICE, as_of_date="2026-09-30",
            )],
        )],
        created_at="2026-10-01T00:00:00+00:00",
        updated_at="2026-10-01T00:00:00+00:00",
    ))
    intake = {
        "id": "PR-IGCE-1",
        "requisition_number": "PR-IGCE-1",
        "procurement_name": "Rack servers",
        "requirement_kind": "supply", "is_it_purchase": True,
        "quote_id": "q-1",
    }

    data = build_generation_data("PR-IGCE-1", intake, output_dir)
    out = filler_factory(data).fill_igce()
    assert out is not None and out.exists()

    values = _all_cell_values(load_workbook(out, data_only=False))
    numbers = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    text = " ".join(str(v) for v in values)

    assert ESTIMATE_UNIT_PRICE in numbers
    assert QUOTE_UNIT_PRICE not in numbers
    assert QUOTE_TOTAL not in numbers
    assert "7777.77" not in text
    assert "15555.54" not in text
