"""Tests for what a procurement's package is priced from."""
import pytest

from app.estimates import basis
from app.models.intake import IntakeData, IntakeUpdate


def test_old_intake_files_read_as_independent_estimate() -> None:
    data = IntakeData(requisition_number="PR-1", procurement_name="X")
    assert data.price_basis == "independent_estimate"


def test_update_accepts_the_two_bases_only() -> None:
    assert IntakeUpdate(price_basis="vendor_quote").price_basis == "vendor_quote"
    with pytest.raises(ValueError):
        IntakeUpdate(price_basis="guess")


def test_opt_out_is_honoured_in_manual_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "manual")
    assert basis.effective_price_basis({"price_basis": "vendor_quote"}) == "vendor_quote"


def test_opt_out_is_ignored_in_agent_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "agent")
    assert basis.effective_price_basis({"price_basis": "vendor_quote"}) == "independent_estimate"


def test_default_is_the_independent_estimate() -> None:
    assert basis.effective_price_basis({}) == "independent_estimate"
    assert basis.effective_price_basis({"price_basis": None}) == "independent_estimate"


@pytest.mark.parametrize("extracted, expected", [
    (None, False),
    ({}, False),
    ({"line_items": [], "total_amount": None}, False),
    ({"line_items": [], "total_amount": 0}, False),
    ({"line_items": [], "total_amount": 12.5}, True),
    ({"line_items": [{"description": "A", "quantity": 1, "unit_price": 1.0, "total": 1.0}]}, True),
])
def test_quote_has_prices(extracted, expected) -> None:
    assert basis.quote_has_prices(extracted) is expected


def test_quote_total_prefers_the_stated_total() -> None:
    assert basis.quote_total({"total_amount": 100.0, "line_items": [{"total": 1.0}]}) == 100.0


def test_quote_total_sums_the_lines_otherwise() -> None:
    assert basis.quote_total({"line_items": [{"total": 1.5}, {"total": 2.0}]}) == 3.5
    assert basis.quote_total({"line_items": [{"total": 0.1}, {"total": 0.2}]}) == 0.3
    assert basis.quote_total({"line_items": []}) is None
    assert basis.quote_total(None) is None


def test_quote_without_a_positive_total_has_no_prices() -> None:
    assert basis.quote_total({"line_items": [{"total": 0}]}) is None
    assert basis.quote_total({"line_items": [{"description": "A"}]}) is None
    assert basis.quote_has_prices({"line_items": [{"total": 0}]}) is False
    assert basis.quote_total({"total_amount": 0, "line_items": [{"total": 2.0}]}) == 2.0


def test_statement_names_what_is_known() -> None:
    assert basis.vendor_quote_statement({
        "quote_number": "Q-77", "vendor_name": "Acme Reseller", "quote_date": "2026-09-01",
    }) == (
        "This estimate is based on vendor quote Q-77 from Acme Reseller, dated 2026-09-01. "
        "Independent market research was not performed."
    )


def test_statement_leaves_out_what_is_unknown() -> None:
    assert basis.vendor_quote_statement({"vendor_name": "Acme Reseller"}) == (
        "This estimate is based on vendor quote from Acme Reseller. "
        "Independent market research was not performed."
    )
    assert basis.vendor_quote_statement({}) == (
        "This estimate is based on vendor quote. Independent market research was not performed."
    )


# --- lines priced from the quote ---------------------------------------------

REFERENCE = "vendor quote Q-77 from Acme Reseller, dated 2026-09-01"


def test_quote_reference_leaves_out_what_is_not_known() -> None:
    full = {"quote_number": "Q-77", "vendor_name": "Acme Reseller", "quote_date": "2026-09-01"}
    assert basis.quote_reference(full) == REFERENCE
    assert basis.quote_reference({"vendor_name": "Acme Reseller"}) == "vendor quote from Acme Reseller"
    assert basis.quote_reference({}) == "vendor quote"


def test_the_whole_procurement_statement_still_reads_the_same() -> None:
    data = {"quote_number": "Q-77", "vendor_name": "Acme Reseller", "quote_date": "2026-09-01"}
    assert basis.vendor_quote_statement(data) == (
        f"This estimate is based on {REFERENCE}. Independent market research was not performed."
    )


def test_statement_for_some_lines() -> None:
    assert basis.quote_priced_statement(["Rail kit", "Patch cable"], 5, REFERENCE) == (
        f"2 of 5 lines are priced from {REFERENCE}, because independent market research "
        "found no published price for them: Rail kit; Patch cable."
    )


def test_statement_for_one_of_several_lines() -> None:
    assert basis.quote_priced_statement(["Rail kit"], 5, REFERENCE) == (
        f"1 of 5 lines is priced from {REFERENCE}, because independent market research "
        "found no published price for it: Rail kit."
    )


def test_statement_for_every_line() -> None:
    assert basis.quote_priced_statement(["Rail kit", "Patch cable"], 2, REFERENCE) == (
        f"Every line is priced from {REFERENCE}, because independent market research "
        "found no published price for them."
    )


def test_statement_for_the_only_line() -> None:
    assert basis.quote_priced_statement(["Rail kit"], 1, REFERENCE) == (
        f"The one line is priced from {REFERENCE}, because independent market research "
        "found no published price for it."
    )


def test_statement_does_not_add_a_stop_after_a_cut_description() -> None:
    one = basis.quote_priced_statement(["Rail kit, sliding, for..."], 5, REFERENCE)
    assert one.endswith("found no published price for it: Rail kit, sliding, for...")
    # A cut description that is not last leaves the sentence its stop.
    more = basis.quote_priced_statement(["Rail kit, sliding, for...", "Patch cable"], 5, REFERENCE)
    assert more.endswith(": Rail kit, sliding, for...; Patch cable.")


def test_statement_lists_at_most_ten_lines() -> None:
    names = [f"Item {n}" for n in range(1, 13)]
    ten = basis.quote_priced_statement(names[:10], 20, REFERENCE)
    assert ten.endswith(": Item 1; Item 2; Item 3; Item 4; Item 5; Item 6; Item 7; Item 8; Item 9; Item 10.")
    twelve = basis.quote_priced_statement(names, 20, REFERENCE)
    assert twelve.startswith(f"12 of 20 lines are priced from {REFERENCE}")
    assert twelve.endswith("; Item 9; Item 10; and 2 more.")


@pytest.mark.parametrize("quote_priced, lines, expected", [
    ([], 2, "independent_estimate"),
    (["A"], 2, "partly_vendor_quote"),
    (["A", "B"], 2, "vendor_quote"),
])
def test_package_price_basis(quote_priced: list[str], lines: int, expected: str) -> None:
    data = {
        "price_basis": "independent_estimate",
        "quote_priced_lines": quote_priced,
        "line_items": [{}] * lines,
    }
    assert basis.package_price_basis(data) == expected


def test_package_price_basis_of_an_opted_out_procurement_is_unchanged() -> None:
    assert basis.package_price_basis({"price_basis": "vendor_quote"}) == "vendor_quote"


def test_quote_priced_warnings() -> None:
    assert basis.quote_priced_warnings({}) == []
    assert basis.quote_priced_warnings({"quote_priced_lines": ["A"]}) == [
        "1 line is priced from the vendor quote because research found no independent price."
    ]
    assert basis.quote_priced_warnings({"quote_priced_lines": ["A", "B"]}) == [
        "2 lines are priced from the vendor quote because research found no independent price."
    ]
