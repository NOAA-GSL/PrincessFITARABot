"""Tests for building generation data from the estimate."""
import json
from pathlib import Path

import pytest

from app.estimates import store
from app.estimates.merge import EstimateNotReadyError, build_generation_data, strip_prices
from app.models.estimate import Estimate, EstimateLine, PriceSource

INTAKE = {
    "id": "PR-1",
    "requisition_number": "PR-1",
    "procurement_name": "Rack servers",
    "quote_id": "q-1",
    "vendor_name": None,
    "estimated_value": "999999",
}


def _write_quote(output_dir: Path) -> None:
    quote_dir = output_dir / "quote-analysis"
    quote_dir.mkdir(parents=True, exist_ok=True)
    (quote_dir / "q-1.json").write_text(json.dumps({
        "quote_id": "q-1",
        "extracted_data": {
            "vendor_name": "Acme Reseller",
            "product_name": "RS-900",
            "product_description": "Rack server, $7,777.77 each",
            "quote_number": "Q-77",
            "total_amount": 15555.54,
            "valid_until": "2026-12-31",
            "raw_text": (
                "Acme Reseller Quote Q-77\nRS-900 Rack server 2U, 64GB\n"
                "QTY 2 UNIT $7,777.77 EXT 15,555.54\nTOTAL DUE: USD 15555.54"
            ),
            "line_items": [
                {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
                 "unit_price": 7777.77, "total": 15555.54},
            ],
        },
    }))


def _save_estimate(output_dir: Path, lines: list[EstimateLine]) -> None:
    store.mutate(output_dir, "PR-1", lambda current: Estimate(
        intake_id="PR-1", lines=lines,
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    ))


def _priced_line() -> EstimateLine:
    return EstimateLine(
        id="l1", description="Rack server", part_number="RS-900", quantity=2,
        sources=[PriceSource(
            id="s1", source_type="gsa_advantage", name="GSA Advantage",
            reference="https://www.gsaadvantage.gov/item/123",
            unit_price=6100.0, as_of_date="2026-09-30",
        )],
    )


def test_raises_when_there_is_no_estimate(tmp_path: Path) -> None:
    with pytest.raises(EstimateNotReadyError, match="no cost estimate"):
        build_generation_data("PR-1", dict(INTAKE), tmp_path)


def test_raises_when_estimate_is_not_ready(tmp_path: Path) -> None:
    _save_estimate(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    with pytest.raises(EstimateNotReadyError, match="not ready"):
        build_generation_data("PR-1", dict(INTAKE), tmp_path)


def test_line_items_and_totals_come_from_the_estimate(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_priced_line()])
    data = build_generation_data("PR-1", dict(INTAKE), tmp_path)

    assert data["line_items"] == [{
        "description": "Rack server",
        "part_number": "RS-900",
        "quantity": 2,
        "unit_price": 6100.0,
        "total": 12200.0,
        "extended_price": 12200.0,
    }]
    assert data["total_amount"] == 12200.0
    assert data["estimated_value"] == "12200.00"


def test_quote_contributes_descriptive_fields_only(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_priced_line()])
    data = build_generation_data("PR-1", dict(INTAKE), tmp_path)

    assert data["vendor_name"] == "Acme Reseller"
    assert data["product_name"] == "RS-900"
    assert data["quote_number"] == "Q-77"
    assert "valid_until" not in data
    # The quote's free text is kept for narrative context, minus its prices.
    assert "RS-900 Rack server 2U, 64GB" in data["raw_text"]
    assert data["product_description"].startswith("Rack server")
    dumped = json.dumps(data)
    for price in ("7777.77", "7,777.77", "15555.54", "15,555.54"):
        assert price not in dumped


def test_intake_values_win_over_quote_values(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_priced_line()])
    intake = {**INTAKE, "vendor_name": "Typed by user"}
    assert build_generation_data("PR-1", intake, tmp_path)["vendor_name"] == "Typed by user"


def test_a_quote_id_that_points_outside_the_quote_directory_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "secret.json").write_text(json.dumps({"extracted_data": {"vendor_name": "SECRET"}}))
    _save_estimate(tmp_path, [_priced_line()])
    intake = {**INTAKE, "quote_id": "../secret"}
    assert build_generation_data("PR-1", intake, tmp_path)["vendor_name"] is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("UNIT $7,777.77 EXT", "UNIT  EXT"),
        ("TOTAL USD 15555.54 due", "TOTAL  due"),
        ("EXT 15,555.54 or $ 12 flat", "EXT  or  flat"),
        ("USD349,000.00 / US$1,200 / $  123 / 7777.77ea", " /  /  / ea"),
        ("price $12, delivered", "price , delivered"),
        ("Model RS-900 v12.50 qty 2, 64GB, 2026", "Model RS-900 v12.50 qty 2, 64GB, 2026"),
        ("1,000 nodes, part RS-900.10, 802.11ax", "1,000 nodes, part RS-900.10, 802.11ax"),
    ],
)
def test_strip_prices(text: str, expected: str) -> None:
    assert strip_prices(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Rack server, $7,777.77 each", "Rack server,  each"),
        ("List USD 15555.54, now US$ 12,000", "List , now "),
        # Printed verbatim on the forms, so only amounts marked as money go.
        (
            "9.40 GHz radio, 1,000 nodes, 99.99% uptime, 802.11 ready, part RS-900.10",
            "9.40 GHz radio, 1,000 nodes, 99.99% uptime, 802.11 ready, part RS-900.10",
        ),
        ("Firmware 15,555.54 build", "Firmware 15,555.54 build"),
    ],
)
def test_strip_prices_currency_only(text: str, expected: str) -> None:
    assert strip_prices(text, currency_only=True) == expected


def test_product_description_keeps_its_specifications(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    quote_file = tmp_path / "quote-analysis" / "q-1.json"
    quote = json.loads(quote_file.read_text())
    quote["extracted_data"]["product_description"] = (
        "9.40 GHz radar, 1,000 nodes, 99.99% uptime, $7,777.77 each"
    )
    quote_file.write_text(json.dumps(quote))
    _save_estimate(tmp_path, [_priced_line()])

    data = build_generation_data("PR-1", dict(INTAKE), tmp_path)
    assert data["product_description"] == "9.40 GHz radar, 1,000 nodes, 99.99% uptime,  each"


def test_works_without_a_quote(tmp_path: Path) -> None:
    _save_estimate(tmp_path, [_priced_line()])
    intake = {**INTAKE, "quote_id": None}
    data = build_generation_data("PR-1", intake, tmp_path)
    assert data["total_amount"] == 12200.0
    assert data["vendor_name"] is None


def test_input_dict_is_not_mutated(tmp_path: Path) -> None:
    _save_estimate(tmp_path, [_priced_line()])
    intake = dict(INTAKE)
    build_generation_data("PR-1", intake, tmp_path)
    assert intake == INTAKE


# --- opted out of the independent estimate ----------------------------------

OPTED_OUT = {**INTAKE, "price_basis": "vendor_quote"}


def test_opted_out_takes_prices_and_total_from_the_quote(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    data = build_generation_data("PR-1", OPTED_OUT, tmp_path)
    assert data["line_items"] == [{
        "description": "Rack server", "part_number": "RS-900", "quantity": 2,
        "unit_price": 7777.77, "total": 15555.54, "extended_price": 15555.54,
    }]
    assert data["total_amount"] == 15555.54
    assert data["estimated_value"] == "15555.54"
    assert data["price_basis"] == "vendor_quote"
    assert data["vendor_name"] == "Acme Reseller"
    assert data["quote_number"] == "Q-77"


def test_opted_out_leaves_the_quote_free_text_as_it_is(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    data = build_generation_data("PR-1", OPTED_OUT, tmp_path)
    assert data["product_description"] == "Rack server, $7,777.77 each"
    assert "$7,777.77" in data["raw_text"]


def test_opted_out_needs_no_estimate(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    assert store.load(tmp_path, "PR-1") is None
    assert build_generation_data("PR-1", OPTED_OUT, tmp_path)["total_amount"] == 15555.54


def test_opted_out_ignores_an_estimate_that_exists(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [EstimateLine(id="l1", description="Rack server", quantity=2, sources=[
        PriceSource(id="s1", source_type="gsa_advantage", name="GSA", reference="https://gsa.gov/x",
                    unit_price=6100.0, as_of_date="2026-09-30"),
    ])])
    assert build_generation_data("PR-1", OPTED_OUT, tmp_path)["total_amount"] == 15555.54


def test_opted_out_without_a_priced_quote_is_not_ready(tmp_path: Path) -> None:
    with pytest.raises(EstimateNotReadyError, match="quote has no prices"):
        build_generation_data("PR-1", OPTED_OUT, tmp_path)


def test_opted_out_sums_the_lines_when_the_quote_has_no_total(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    quote_file = tmp_path / "quote-analysis" / "q-1.json"
    quote = json.loads(quote_file.read_text())
    quote["extracted_data"]["total_amount"] = None
    quote_file.write_text(json.dumps(quote))
    data = build_generation_data("PR-1", OPTED_OUT, tmp_path)
    assert data["total_amount"] == 15555.54
    assert data["estimated_value"] == "15555.54"


def test_opt_out_is_ignored_in_agent_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A deployment that gains the agent asks for an estimate again."""
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "agent")
    _write_quote(tmp_path)
    with pytest.raises(EstimateNotReadyError, match="no cost estimate"):
        build_generation_data("PR-1", OPTED_OUT, tmp_path)


def test_independent_estimate_is_named_in_the_generation_data(tmp_path: Path) -> None:
    _save_estimate(tmp_path, [EstimateLine(id="l1", description="Rack server", quantity=2, sources=[
        PriceSource(id="s1", source_type="gsa_advantage", name="GSA", reference="https://gsa.gov/x",
                    unit_price=6100.0, as_of_date="2026-09-30"),
    ])])
    assert build_generation_data("PR-1", INTAKE, tmp_path)["price_basis"] == "independent_estimate"


# --- lines priced from the quote ---------------------------------------------

def _quote_priced_line(line_id: str = "l2", description: str = "Rail kit") -> EstimateLine:
    return EstimateLine(
        id=line_id, description=description, quantity=2,
        quote_item_index=0, quote_unit_price=50,
        research_status="done", research_note="No independent pricing found",
    )


def test_quote_priced_lines_are_listed_with_the_quote_they_came_from(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    store.mutate(tmp_path, "PR-1", lambda current: Estimate(
        intake_id="PR-1", lines=[_priced_line(), _quote_priced_line()],
        seeded_from_quote_id="q-1",
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    ))

    data = build_generation_data("PR-1", INTAKE, tmp_path)

    assert data["quote_priced_lines"] == ["Rail kit"]
    assert data["quote_priced_reference"] == "vendor quote Q-77 from Acme Reseller"
    # Still the estimate path: its prices, and the quote's free text scrubbed.
    assert data["price_basis"] == "independent_estimate"
    assert data["line_items"][1]["unit_price"] == 50.0
    assert data["total_amount"] == 12300.0
    assert "$" not in data["raw_text"]


def test_no_quote_priced_lines_is_an_empty_list(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_priced_line()])
    data = build_generation_data("PR-1", INTAKE, tmp_path)
    assert data["quote_priced_lines"] == []
    assert "quote_priced_reference" not in data


def test_a_long_description_is_cut_for_the_statement(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_quote_priced_line(description="Rail kit. " + "x" * 200)])
    listed = build_generation_data("PR-1", INTAKE, tmp_path)["quote_priced_lines"][0]
    assert len(listed) == 80
    assert listed.startswith("Rail kit. xxx") and listed.endswith("x...")


def test_a_long_description_is_cut_between_words(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    words = " ".join(f"word{n}" for n in range(1, 30))  # "word1 word2 ... word29", 174 chars
    _save_estimate(tmp_path, [_quote_priced_line(description=words)])
    listed = build_generation_data("PR-1", INTAKE, tmp_path)["quote_priced_lines"][0]
    assert listed == "word1 word2 word3 word4 word5 word6 word7 word8 word9 word10 word11 word12..."
    assert len(listed) <= 80


def test_a_long_description_without_a_late_space_is_cut_mid_word(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_quote_priced_line(description="Rail kit " + "x" * 200)])
    listed = build_generation_data("PR-1", INTAKE, tmp_path)["quote_priced_lines"][0]
    assert len(listed) == 80
    assert listed.startswith("Rail kit xxx") and listed.endswith("x...")


def test_a_description_that_is_only_punctuation_is_listed_as_an_item(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_quote_priced_line(description="...")])
    assert build_generation_data("PR-1", INTAKE, tmp_path)["quote_priced_lines"] == ["Item"]


def test_a_description_does_not_end_the_statement_with_two_full_stops(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    _save_estimate(tmp_path, [_quote_priced_line(description="Rail kit, sliding.")])
    assert build_generation_data("PR-1", INTAKE, tmp_path)["quote_priced_lines"] == [
        "Rail kit, sliding"
    ]


def test_the_reference_cites_the_quote_the_estimate_was_seeded_from(tmp_path: Path) -> None:
    _write_quote(tmp_path)
    (tmp_path / "quote-analysis" / "q-2.json").write_text(json.dumps({
        "quote_id": "q-2",
        "extracted_data": {"vendor_name": "Other Vendor", "quote_number": "Q-88"},
    }))
    store.mutate(tmp_path, "PR-1", lambda current: Estimate(
        intake_id="PR-1", lines=[_quote_priced_line()], seeded_from_quote_id="q-1",
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    ))

    # The intake has since been linked to a different quote.
    data = build_generation_data("PR-1", {**INTAKE, "quote_id": "q-2"}, tmp_path)

    assert data["quote_priced_reference"] == "vendor quote Q-77 from Acme Reseller"
    assert "Q-88" not in data["quote_priced_reference"]


def test_the_reference_survives_a_missing_quote(tmp_path: Path) -> None:
    _save_estimate(tmp_path, [_quote_priced_line()])
    data = build_generation_data("PR-1", {**INTAKE, "quote_id": None}, tmp_path)
    assert data["quote_priced_reference"] == "the vendor quote"
