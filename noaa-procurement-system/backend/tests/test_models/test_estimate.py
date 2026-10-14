"""Tests for estimate price selection and totals."""
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.models.estimate import (
    Estimate,
    EstimateLine,
    EstimateLineCreate,
    EstimateLineResponse,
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
        sources=[_source(100, "a"), _source(120, "b")],
    )
    assert line.resolve_unit_price() == 110.0


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (100, 110.01, 105.01),  # 105.005 rounds half up
        (1.10, 1.15, 1.13),     # 1.125 rounds half up
        (0.01, 0.02, 0.02),     # 0.015 rounds half up
        (0.03, 0.04, 0.04),     # 0.035 rounds half up
    ],
)
def test_median_rounds_half_up_to_cents(low: float, high: float, expected: float) -> None:
    line = EstimateLine(
        id="l1", description="Widget", sources=[_source(low, "a"), _source(high, "b")],
    )
    assert line.resolve_unit_price() == expected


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


def test_suggested_price_is_the_median_even_when_overridden() -> None:
    line = EstimateLine(
        id="l1", description="Widget", sources=[_source(100, "a"), _source(120, "b")],
        manual_unit_price=90, manual_note="why",
    )
    assert line.resolve_suggested_price() == 110.0
    response = EstimateResponse.from_estimate(_estimate([line]))
    assert response.lines[0].suggested_unit_price == 110.0
    assert response.lines[0].selected_unit_price == 90.0


def test_suggested_price_is_none_without_sources() -> None:
    line = EstimateLine(id="l1", description="Widget", manual_unit_price=5, manual_note="why")
    assert line.resolve_suggested_price() is None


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
        {"unit_price": 0.004},
        {"unit_price": float("inf")},
        {"unit_price": float("nan")},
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


def test_source_date_is_stored_in_canonical_iso_form() -> None:
    source = PriceSourceInput(
        source_type="gsa_advantage", name="GSA Advantage",
        reference="https://www.gsaadvantage.gov/item/123",
        unit_price=10.0, as_of_date="20260930",
    )
    assert source.as_of_date == "2026-09-30"


@pytest.mark.parametrize("price", [0.004, float("inf"), float("nan")])
def test_manual_price_rejects_sub_cent_and_non_finite_values(price: float) -> None:
    with pytest.raises(ValidationError):
        EstimateLine(id="l1", description="Widget", manual_unit_price=price, manual_note="why")


def test_totals_do_not_accumulate_float_error() -> None:
    estimate = _estimate([
        EstimateLine(id=f"l{i}", description="Widget", quantity=3, sources=[_source(0.1, f"s{i}")])
        for i in range(10)
    ])
    assert EstimateResponse.from_estimate(estimate).base_year_total == 3.0


@pytest.mark.parametrize("price", [1_000_000_000.01, 1e26])
def test_prices_above_the_cap_are_rejected(price: float) -> None:
    with pytest.raises(ValidationError):
        EstimateLine(id="l1", description="Widget", manual_unit_price=price, manual_note="why")
    with pytest.raises(ValidationError):
        _source(price)


def test_quantity_above_the_cap_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EstimateLine(id="l1", description="Widget", quantity=1_000_001)
    with pytest.raises(ValidationError):
        EstimateLineCreate(description="Widget", quantity=1_000_001)


def test_the_largest_allowed_line_still_totals() -> None:
    estimate = _estimate([
        EstimateLine(
            id="l1", description="Widget", quantity=1_000_000,
            sources=[_source(1_000_000_000)],
        ),
    ])
    assert EstimateResponse.from_estimate(estimate).base_year_total == 1e15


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


def test_a_line_starts_with_no_research() -> None:
    line = EstimateLine(id="l1", description="Widget")
    assert line.research_status == "idle"
    assert line.research_started_at is None
    assert line.research_note is None
    assert line.research_search_suggestions is None


def test_a_line_stored_before_research_existed_still_loads() -> None:
    line = EstimateLine.model_validate({"id": "l1", "description": "Widget", "quantity": 1})
    assert line.research_status == "idle"


def test_a_recent_run_is_not_stale() -> None:
    line = EstimateLine(
        id="l1", description="Widget", research_status="running",
        research_started_at=datetime.now(UTC).isoformat(),
    )
    assert line.research_is_stale() is False


def test_a_run_older_than_five_minutes_is_stale() -> None:
    started = datetime.now(UTC) - timedelta(minutes=6)
    line = EstimateLine(
        id="l1", description="Widget", research_status="running",
        research_started_at=started.isoformat(),
    )
    assert line.research_is_stale() is True
    # Only a running line can be stale.
    line.research_status = "done"
    assert line.research_is_stale() is False


def test_a_running_line_with_no_start_time_is_stale() -> None:
    line = EstimateLine(id="l1", description="Widget", research_status="running")
    assert line.research_is_stale() is True


def test_the_response_reports_a_stale_run_as_failed() -> None:
    started = datetime.now(UTC) - timedelta(minutes=6)
    estimate = _estimate([
        EstimateLine(
            id="l1", description="Widget", research_status="running",
            research_started_at=started.isoformat(),
        ),
        EstimateLine(
            id="l2", description="Gadget", research_status="running",
            research_started_at=datetime.now(UTC).isoformat(),
        ),
    ])
    stale, fresh = EstimateResponse.from_estimate(estimate).lines
    assert (stale.research_status, stale.research_note) == ("failed", "Research timed out")
    assert (fresh.research_status, fresh.research_note) == ("running", None)


def test_response_not_ready_while_a_priced_line_is_being_researched() -> None:
    # A forced retry is about to replace this line's sources and its price.
    line = EstimateLine(
        id="l1", description="Widget", sources=[_source(100)], research_status="running",
        research_started_at=datetime.now(UTC).isoformat(),
    )
    response = EstimateResponse.from_estimate(_estimate([line]))
    assert response.lines[0].priced is True
    assert response.ready is False


def test_response_ready_again_once_a_lost_run_is_reported_failed() -> None:
    started = datetime.now(UTC) - timedelta(minutes=6)
    line = EstimateLine(
        id="l1", description="Widget", sources=[_source(100)], research_status="running",
        research_started_at=started.isoformat(),
    )
    response = EstimateResponse.from_estimate(_estimate([line]))
    assert response.lines[0].research_status == "failed"
    assert response.ready is True


def test_a_malformed_start_time_counts_as_stale() -> None:
    line = EstimateLine(
        id="l1", description="Widget", research_status="running", research_started_at="yesterday",
    )
    assert line.research_is_stale() is True
    response = EstimateResponse.from_estimate(_estimate([line]))
    assert response.lines[0].research_status == "failed"


def test_a_start_time_without_a_zone_is_read_as_utc() -> None:
    now = datetime(2026, 10, 2, 12, 3, tzinfo=UTC)
    line = EstimateLine(
        id="l1", description="Widget", research_status="running",
        research_started_at="2026-10-02T12:00:00",
    )
    assert line.research_is_stale(now=now) is False
    line.research_started_at = "2026-10-02T11:50:00"
    assert line.research_is_stale(now=now) is True


def test_a_line_has_no_research_run_until_one_takes_it() -> None:
    assert EstimateLine(id="l1", description="Widget").research_run_id is None


# --- sources that disagree --------------------------------------------------

def _response_line(line: EstimateLine) -> EstimateLineResponse:
    return EstimateResponse.from_estimate(_estimate([line])).lines[0]


@pytest.mark.parametrize(
    ("prices", "disagree"),
    [
        ([], False),
        ([100], False),
        ([100, 100], False),
        ([100, 149.99], False),
        # Exactly one and a half times the lowest is not a disagreement.
        ([100, 150], False),
        ([0.1, 0.15], False),
        ([100, 150.01], True),
        ([0.1, 0.16], True),
        # A real run: an accessory, a refurbished unit and the item itself.
        ([202.99, 479.99, 714.99], True),
        ([679.0, 729.29, 1095.0], True),
        ([679.0, 729.29, 899.0], False),
        # Highest against lowest, wherever they sit in the list.
        ([300, 100, 120], True),
    ],
)
def test_sources_disagree_when_the_highest_is_over_one_and_a_half_times_the_lowest(
    prices: list[float], disagree: bool
) -> None:
    sources = [_source(price, f"s{n}") for n, price in enumerate(prices)]
    line = _response_line(EstimateLine(id="l1", description="Widget", sources=sources))
    assert line.sources_disagree is disagree


def test_sources_disagree_whoever_found_them() -> None:
    user, agent = _source(100, "a"), _source(200, "b")
    agent.found_by = "agent"
    for sources in ([user, agent], [agent, agent.model_copy(update={"id": "c", "unit_price": 90})]):
        line = _response_line(EstimateLine(id="l1", description="Widget", sources=sources))
        assert line.sources_disagree is True


def test_disagreeing_sources_do_not_change_pricing_or_readiness() -> None:
    line = EstimateLine(id="l1", description="Widget", sources=[_source(100, "a"), _source(300, "b")])
    response = EstimateResponse.from_estimate(_estimate([line]))
    assert response.lines[0].sources_disagree is True
    assert response.lines[0].priced is True
    assert response.lines[0].selected_unit_price == 200
    assert response.ready is True


def test_a_manual_price_does_not_hide_that_the_sources_disagree() -> None:
    line = EstimateLine(
        id="l1", description="Widget", sources=[_source(100, "a"), _source(300, "b")],
        manual_unit_price=120, manual_note="Closest match",
    )
    assert _response_line(line).sources_disagree is True


# --- priced from the vendor quote --------------------------------------------

def test_a_line_priced_from_the_quote_has_its_own_basis() -> None:
    line = EstimateLine(id="l1", description="Rail kit", quantity=2, quote_unit_price=50)
    assert line.resolve_basis() == "vendor_quote"
    assert line.resolve_unit_price() == 50.0
    assert line.resolve_extended_price() == 100.0
    assert line.resolve_suggested_price() is None


def test_sources_and_a_manual_price_take_precedence_over_a_quote_price() -> None:
    sourced = EstimateLine(
        id="l1", description="A", sources=[_source(80)], quote_unit_price=50,
    )
    assert (sourced.resolve_basis(), sourced.resolve_unit_price()) == ("median", 80.0)
    manual = EstimateLine(
        id="l2", description="B", manual_unit_price=70, manual_note="why", quote_unit_price=50,
    )
    assert (manual.resolve_basis(), manual.resolve_unit_price()) == ("unsourced", 70.0)


def test_a_quote_priced_line_counts_as_priced() -> None:
    response = EstimateResponse.from_estimate(_estimate([
        EstimateLine(id="l1", description="Rail kit", quantity=2, quote_unit_price=50),
    ]))
    assert response.ready is True
    assert response.base_year_total == 100.0
    assert response.lines[0].price_basis == "vendor_quote"
    assert response.lines[0].priced is True


def test_a_line_stored_before_quote_prices_existed_still_loads() -> None:
    line = EstimateLine.model_validate({"id": "l1", "description": "A"})
    assert line.quote_item_index is None
    assert line.quote_unit_price is None


def test_the_response_carries_the_quote_price_on_offer() -> None:
    estimate = _estimate([
        EstimateLine(id="l1", description="A"), EstimateLine(id="l2", description="B"),
    ])
    response = EstimateResponse.from_estimate(estimate, {"l2": 50.0})
    assert [ln.quote_price_offer for ln in response.lines] == [None, 50.0]
    assert EstimateResponse.from_estimate(estimate).lines[1].quote_price_offer is None


def test_a_quote_price_below_one_cent_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EstimateLine(id="l1", description="A", quote_unit_price=0)
