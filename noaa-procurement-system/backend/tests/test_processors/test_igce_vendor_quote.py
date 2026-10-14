"""The IGCE says so when it is priced from the vendor quote."""
import pytest

pytestmark = pytest.mark.usefixtures("aoml_defaults")

STATEMENT = (
    "This estimate is based on vendor quote Q-77 from Acme Reseller, dated 2026-09-01. "
    "Independent market research was not performed."
)


def _basis_cell(path) -> str:
    from openpyxl import load_workbook

    summary = load_workbook(path)["Summary"]
    for row in summary.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("BASIS FOR ESTIMATE"):
                return cell.value
    raise AssertionError("no BASIS FOR ESTIMATE cell")


def _data(**overrides) -> dict:
    data = {
        "requisition_number": "PR-IGCE-2",
        "procurement_name": "Rack servers",
        "requirement_kind": "supply", "is_it_purchase": True,
        "basis_of_estimate": "Two servers for the lab.",
        "vendor_name": "Acme Reseller",
        "quote_number": "Q-77",
        "quote_date": "2026-09-01",
        "line_items": [
            {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
             "unit_price": 7777.77, "total": 15555.54, "extended_price": 15555.54},
        ],
        "total_amount": 15555.54,
        "estimated_value": "15555.54",
        "price_basis": "independent_estimate",
    }
    data.update(overrides)
    return data


def test_vendor_quote_statement_opens_the_basis_cell(filler_factory) -> None:
    out = filler_factory(_data(price_basis="vendor_quote")).fill_igce()
    assert out is not None
    assert _basis_cell(out) == f"BASIS FOR ESTIMATE\n{STATEMENT}\nTwo servers for the lab."


def test_vendor_quote_statement_stands_alone_without_user_text(filler_factory) -> None:
    out = filler_factory(_data(price_basis="vendor_quote", basis_of_estimate=None)).fill_igce()
    assert out is not None
    assert _basis_cell(out) == f"BASIS FOR ESTIMATE\n{STATEMENT}"


def test_independent_estimate_has_no_statement(filler_factory) -> None:
    out = filler_factory(_data()).fill_igce()
    assert out is not None
    assert _basis_cell(out) == "BASIS FOR ESTIMATE\nTwo servers for the lab."


def test_basis_cell_wraps_and_grows_with_the_statement(filler_factory) -> None:
    from openpyxl import load_workbook

    out = filler_factory(_data(price_basis="vendor_quote")).fill_igce()
    summary = load_workbook(out)["Summary"]
    assert summary["A29"].alignment.wrap_text is True
    # Heading, a statement that wraps once, and the user's line.
    assert summary.row_dimensions[29].height >= 15 * 4


def test_lines_height() -> None:
    from app.processors.form_filler import _lines_height

    assert _lines_height("", width_chars=95) == 15.0
    assert _lines_height("a" * 95, width_chars=95) == 30.0
    assert _lines_height("a" * 96, width_chars=95) == 45.0
    assert _lines_height("x\ny", width_chars=95) == 45.0
