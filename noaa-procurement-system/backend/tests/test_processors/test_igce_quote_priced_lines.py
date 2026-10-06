"""The IGCE says which lines are priced from the vendor quote."""
import pytest

pytestmark = pytest.mark.usefixtures("aoml_defaults")

REFERENCE = "vendor quote Q-77 from Acme Reseller, dated 2026-09-01"


def _basis_cell(path) -> str:
    from openpyxl import load_workbook

    summary = load_workbook(path)["Summary"]
    for row in summary.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("BASIS FOR ESTIMATE"):
                return cell.value
    raise AssertionError("no BASIS FOR ESTIMATE cell")


def _item(description: str, unit_price: float) -> dict:
    return {
        "description": description, "part_number": None, "quantity": 2,
        "unit_price": unit_price, "total": unit_price * 2, "extended_price": unit_price * 2,
    }


def _data(**overrides) -> dict:
    data = {
        "requisition_number": "PR-IGCE-3",
        "procurement_name": "Rack servers",
        "requirement_kind": "supply", "is_it_purchase": True,
        "basis_of_estimate": "Two servers for the lab.",
        "line_items": [_item("Rack server", 6100.0), _item("Rail kit", 50.0)],
        "total_amount": 12300.0,
        "estimated_value": "12300.00",
        "price_basis": "independent_estimate",
        "quote_priced_lines": ["Rail kit"],
        "quote_priced_reference": REFERENCE,
    }
    data.update(overrides)
    return data


def test_the_basis_cell_opens_with_the_quote_priced_lines(filler_factory) -> None:
    out = filler_factory(_data()).fill_igce()
    assert out is not None
    assert _basis_cell(out) == (
        f"BASIS FOR ESTIMATE\n1 of 2 lines is priced from {REFERENCE}, because independent "
        "market research found no published price for it: Rail kit.\nTwo servers for the lab."
    )


def test_every_line_from_the_quote_does_not_claim_research_was_skipped(filler_factory) -> None:
    out = filler_factory(_data(quote_priced_lines=["Rack server", "Rail kit"])).fill_igce()
    cell = _basis_cell(out)
    assert cell.startswith(f"BASIS FOR ESTIMATE\nEvery line is priced from {REFERENCE}")
    assert "was not performed" not in cell


def test_a_missing_reference_still_reads_as_a_sentence(filler_factory) -> None:
    out = filler_factory(_data(quote_priced_reference=None)).fill_igce()
    assert "1 of 2 lines is priced from the vendor quote, because" in _basis_cell(out)


def test_quote_priced_lines_take_precedence_over_the_whole_quote_statement(
    filler_factory,
) -> None:
    out = filler_factory(_data(price_basis="vendor_quote")).fill_igce()
    cell = _basis_cell(out)
    assert cell.startswith(f"BASIS FOR ESTIMATE\n1 of 2 lines is priced from {REFERENCE}")
    assert "was not performed" not in cell


def test_a_vendor_name_in_a_quote_priced_line_is_redacted_when_competitive(
    filler_factory,
) -> None:
    # No is_sole_source: a competitive procurement, where the vendor's name
    # is kept off the requirement documents. The quote itself is still cited.
    data = _data(vendor_name="Acme Reseller", quote_priced_lines=["Acme Reseller rail kit"])
    cell = _basis_cell(filler_factory(data).fill_igce())
    assert "for it: the vendor rail kit." in cell
    assert "Acme Reseller rail kit" not in cell
    assert REFERENCE in cell


def test_a_vendor_name_in_a_quote_priced_line_stays_when_sole_source(filler_factory) -> None:
    data = _data(
        vendor_name="Acme Reseller", quote_priced_lines=["Acme Reseller rail kit"],
        is_sole_source=True, sole_source_rationale_type="3",
    )
    assert "for it: Acme Reseller rail kit." in _basis_cell(filler_factory(data).fill_igce())


def test_no_quote_priced_lines_means_no_sentence(filler_factory) -> None:
    out = filler_factory(_data(quote_priced_lines=[])).fill_igce()
    assert _basis_cell(out) == "BASIS FOR ESTIMATE\nTwo servers for the lab."
