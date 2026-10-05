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
