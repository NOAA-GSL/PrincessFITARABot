"""Tests for estimate price selection and totals."""
import pytest
from pydantic import ValidationError

from app.models.estimate import (
    Estimate,
    EstimateLine,
    EstimateResponse,
    PriceSource,
    PriceSourceInput,
)


def _source(price: float, source_id: str = "s1") -> PriceSource:
    return PriceSource(
        id=source_id,
        source_type="gsa_advantage",
        name="GSA Advantage",
        reference="https://www.gsaadvantage.gov/item/123",
        unit_price=price,
        as_of_date="2026-09-30",
    )


def _estimate(lines: list[EstimateLine]) -> Estimate:
    return Estimate(
        intake_id="PR-1",
        lines=lines,
        created_at="2026-10-01T00:00:00+00:00",
        updated_at="2026-10-01T00:00:00+00:00",
    )


def test_median_of_odd_number_of_sources() -> None:
    line = EstimateLine(
        id="l1", description="Widget",
        sources=[_source(100, "a"), _source(300, "b"), _source(120, "c")],
    )
    assert line.resolve_unit_price() == 120
    assert line.resolve_basis() == "median"


def test_median_of_even_number_of_sources_is_mean_of_middle_two() -> None:
    line = EstimateLine(
        id="l1", description="Widget",
        sources=[_source(100, "a"), _source(110.01, "b")],
    )
    # (100 + 110.01) / 2 = 105.005, rounded to cents
    assert line.resolve_unit_price() == pytest.approx(105.0, abs=0.01)


def test_single_source_is_its_own_median() -> None:
    line = EstimateLine(id="l1", description="Widget", sources=[_source(42.5)])
    assert line.resolve_unit_price() == 42.5
    assert line.resolve_basis() == "median"


def test_override_takes_precedence_over_sources() -> None:
    line = EstimateLine(
        id="l1", description="Widget", sources=[_source(100)],
        manual_unit_price=90, manual_note="GSA price excludes required rack kit",
    )
    assert line.resolve_unit_price() == 90
    assert line.resolve_basis() == "override"


def test_unsourced_line_uses_manual_price() -> None:
    line = EstimateLine(
        id="l1", description="Custom bracket",
        manual_unit_price=15, manual_note="Custom fabricated part, no catalog listing",
    )
    assert line.resolve_unit_price() == 15
    assert line.resolve_basis() == "unsourced"


def test_line_with_no_sources_and_no_manual_price_is_unpriced() -> None:
    line = EstimateLine(id="l1", description="Widget")
    assert line.resolve_unit_price() is None
    assert line.resolve_basis() is None
    assert line.resolve_extended_price() is None


def test_manual_price_without_note_is_rejected() -> None:
    with pytest.raises(ValidationError, match="manual_note is required"):
        EstimateLine(id="l1", description="Widget", manual_unit_price=10)


def test_manual_price_with_blank_note_is_rejected() -> None:
    with pytest.raises(ValidationError, match="manual_note is required"):
        EstimateLine(id="l1", description="Widget", manual_unit_price=10, manual_note="   ")


def test_extended_price_multiplies_quantity() -> None:
    line = EstimateLine(id="l1", description="Widget", quantity=3, sources=[_source(19.99)])
    assert line.resolve_extended_price() == 59.97


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "  "},
        {"reference": ""},
        {"unit_price": 0},
        {"unit_price": -5},
        {"as_of_date": "09/30/2026"},
    ],
)
def test_source_input_rejects_bad_values(overrides: dict) -> None:
    payload = {
        "source_type": "gsa_advantage",
        "name": "GSA Advantage",
        "reference": "https://www.gsaadvantage.gov/item/123",
        "unit_price": 10.0,
        "as_of_date": "2026-09-30",
        **overrides,
    }
    with pytest.raises(ValidationError):
        PriceSourceInput(**payload)


def test_response_totals_and_readiness() -> None:
    estimate = _estimate([
        EstimateLine(id="l1", description="Widget", quantity=2, sources=[_source(100)]),
        EstimateLine(
            id="l2", description="Bracket", quantity=4,
            manual_unit_price=2.5, manual_note="No catalog listing",
        ),
    ])
    response = EstimateResponse.from_estimate(estimate)
    assert response.base_year_total == 210.0
    assert response.ready is True
    assert [ln.price_basis for ln in response.lines] == ["median", "unsourced"]
    assert [ln.extended_price for ln in response.lines] == [200.0, 10.0]
    assert all(ln.priced for ln in response.lines)


def test_response_not_ready_when_any_line_is_unpriced() -> None:
    estimate = _estimate([
        EstimateLine(id="l1", description="Widget", sources=[_source(100)]),
        EstimateLine(id="l2", description="Bracket"),
    ])
    response = EstimateResponse.from_estimate(estimate)
    assert response.ready is False
    assert response.base_year_total == 100.0
    assert response.lines[1].priced is False


def test_response_not_ready_when_there_are_no_lines() -> None:
    response = EstimateResponse.from_estimate(_estimate([]))
    assert response.ready is False
    assert response.base_year_total == 0.0
