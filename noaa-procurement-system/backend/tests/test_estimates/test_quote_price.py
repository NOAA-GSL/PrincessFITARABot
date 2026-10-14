"""Tests for offering and applying the vendor quote's price to a line."""
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.estimates import quote_price
from app.models.estimate import Estimate, EstimateLine, PriceSource

ITEMS = [
    {"description": "Rack server", "quantity": 2, "unit_price": 7777.77, "total": 15555.54},
    {"description": "Rail kit", "quantity": 2, "unit_price": 50, "total": 100},
    {"description": "No price", "quantity": 1},
]


def _write_quote(output_dir: Path, items: object = ITEMS) -> None:
    quote_dir = output_dir / "quote-analysis"
    quote_dir.mkdir(parents=True, exist_ok=True)
    (quote_dir / "q-1.json").write_text(json.dumps({
        "quote_id": "q-1", "extracted_data": {"vendor_name": "Acme", "line_items": items},
    }))


def _line(**fields: object) -> EstimateLine:
    base: dict[str, object] = {
        "id": "l1", "description": "Rail kit", "quote_item_index": 1,
        "research_status": "done", "research_note": "No independent pricing found",
    }
    return EstimateLine.model_validate({**base, **fields})


def _estimate(lines: list[EstimateLine], seeded_from: str | None = "q-1") -> Estimate:
    return Estimate(
        intake_id="PR-1", lines=lines, seeded_from_quote_id=seeded_from,
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    )


def _source() -> PriceSource:
    return PriceSource(
        id="s1", source_type="gsa_advantage", name="GSA",
        reference="https://www.gsaadvantage.gov/1", unit_price=40, as_of_date="2026-09-30",
    )


# --- eligible ----------------------------------------------------------------

def test_a_researched_unpriced_quote_line_is_eligible() -> None:
    assert quote_price.eligible(_line()) is True
    assert quote_price.eligible(_line(research_status="failed")) is True


@pytest.mark.parametrize("fields", [
    {"quote_item_index": None},
    {"sources": [_source().model_dump()]},
    {"manual_unit_price": 5, "manual_note": "why"},
    {"quote_unit_price": 50},
    {"research_status": "idle"},
    {"research_status": "running", "research_started_at": datetime.now(UTC).isoformat()},
    # Done without a note: the run never searched (the user priced the line
    # while it waited) or its last search found sources, since deleted or not.
    {"research_note": None},
    {"research_note": "  "},
])
def test_not_eligible(fields: dict) -> None:
    assert quote_price.eligible(_line(**fields)) is False


def test_a_lost_run_is_eligible_without_a_note() -> None:
    long_ago = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
    line = _line(research_status="running", research_started_at=long_ago, research_note=None)
    assert quote_price.eligible(line) is True


def test_a_lost_run_counts_as_research_that_came_up_short() -> None:
    long_ago = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
    assert quote_price.eligible(_line(research_status="running", research_started_at=long_ago))


# --- item_unit_price ---------------------------------------------------------

@pytest.mark.parametrize("item, expected", [
    ({"unit_price": 50}, 50.0),
    ({"unit_price": 7777.774}, 7777.77),
    ({"unit_price": 0.005}, 0.01),
    ({"unit_price": None, "total": 100, "quantity": 3}, 33.33),
    ({"unit_price": 0, "total": 100, "quantity": 2}, 50.0),
    ({"total": 100}, None),
    ({"total": 100, "quantity": 0}, None),
    ({"unit_price": "7,777.77"}, None),
    ({"unit_price": float("nan")}, None),
    ({"unit_price": True}, None),
    ({"unit_price": -5}, None),
    ({"unit_price": 0.001}, None),
    ({"unit_price": 2_000_000_000}, None),
    # Too big for the decimal context, or for str() of an int.
    ({"unit_price": 1e27}, None),
    ({"unit_price": 1e30}, None),
    ({"unit_price": 10**28}, None),
    pytest.param({"unit_price": 10**5000}, None, id="5000-digit int"),
    ({"total": 1e20, "quantity": 1e-10}, None),
    ({"total": 5, "quantity": 1e-300}, None),
    ({}, None),
    ("not an item", None),
])
def test_item_unit_price(item: object, expected: float | None) -> None:
    assert quote_price.item_unit_price(item) == expected


# --- offers ------------------------------------------------------------------

def test_offers_the_quote_items_price_for_each_eligible_line(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    estimate = _estimate([
        _line(id="server", quote_item_index=0, sources=[_source().model_dump()]),
        _line(id="rails", quote_item_index=1),
        _line(id="unpriced-item", quote_item_index=2),
        _line(id="by-hand", quote_item_index=None),
    ])
    assert quote_price.offers(estimate, tmp_path) == {"rails": 50.0}


def test_no_offers_when_the_quote_is_missing_or_the_index_is_out_of_range(tmp_path: Path) -> None:
    assert quote_price.offers(_estimate([_line()]), tmp_path) == {}
    _write_quote(tmp_path)
    assert quote_price.offers(_estimate([_line(quote_item_index=9)]), tmp_path) == {}
    assert quote_price.offers(_estimate([_line(quote_item_index=-1)]), tmp_path) == {}
    assert quote_price.offers(_estimate([_line()], seeded_from=None), tmp_path) == {}


def test_no_offers_when_line_items_is_not_a_list(tmp_path: Path) -> None:
    _write_quote(tmp_path, items={"0": ITEMS[0]})
    assert quote_price.offers(_estimate([_line()]), tmp_path) == {}


def test_the_quote_is_not_read_when_no_line_is_eligible(tmp_path: Path, monkeypatch) -> None:
    def boom(*args: object) -> None:
        raise AssertionError("quote read")

    monkeypatch.setattr(quote_price, "load_quote_extracted", boom)
    assert quote_price.offers(_estimate([_line(research_status="idle")]), tmp_path) == {}


def test_offers_never_raise(tmp_path: Path, monkeypatch, caplog) -> None:
    def boom(*args: object) -> None:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(quote_price, "load_quote_extracted", boom)
    with caplog.at_level("WARNING", logger="app.estimates.quote_price"):
        assert quote_price.offers(_estimate([_line()]), tmp_path) == {}
    assert any("disk on fire" in r.getMessage() or "quote" in r.getMessage() for r in caplog.records)


# --- apply -------------------------------------------------------------------

def test_apply_prices_every_line_on_offer(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    estimate = _estimate([_line(id="a", quote_item_index=0), _line(id="b", quote_item_index=1)])
    assert quote_price.apply(estimate, tmp_path, None) == ["a", "b"]
    assert [ln.quote_unit_price for ln in estimate.lines] == [7777.77, 50.0]


def test_apply_prices_only_the_named_lines(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    estimate = _estimate([_line(id="a", quote_item_index=0), _line(id="b", quote_item_index=1)])
    assert quote_price.apply(estimate, tmp_path, ["b"]) == ["b"]
    assert [ln.quote_unit_price for ln in estimate.lines] == [None, 50.0]


def test_apply_refuses_a_named_line_with_no_offer_and_changes_nothing(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    estimate = _estimate([
        _line(id="a", quote_item_index=1), _line(id="b", quote_item_index=2),
    ])
    with pytest.raises(quote_price.NoQuotePriceError) as error:
        quote_price.apply(estimate, tmp_path, ["a", "b"])
    assert error.value.line_id == "b"
    assert [ln.quote_unit_price for ln in estimate.lines] == [None, None]


def test_apply_with_nothing_on_offer_prices_nothing(tmp_path: Path) -> None:
    assert quote_price.apply(_estimate([_line()]), tmp_path, None) == []
