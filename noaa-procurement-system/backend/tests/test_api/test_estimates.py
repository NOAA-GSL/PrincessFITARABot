"""Tests for the /api/estimates endpoints."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

SOURCE = {
    "source_type": "gsa_advantage",
    "name": "GSA Advantage",
    "reference": "https://www.gsaadvantage.gov/item/123",
    "unit_price": 100.0,
    "as_of_date": "2026-09-30",
}


def _write_intake(output_dir: Path, intake_id: str = "PR-1", **extra) -> None:
    intake = {
        "id": intake_id,
        "status": "draft",
        "created_at": "2026-10-01T00:00:00",
        "updated_at": "2026-10-01T00:00:00",
        "requisition_number": intake_id,
        "procurement_name": "Test procurement",
        "contract_type": "FFP",
        "requirement_kind": "supply", "is_it_purchase": True,
        **extra,
    }
    (output_dir / "sessions" / f"intake-{intake_id}.json").write_text(json.dumps(intake))


def _write_quote(output_dir: Path, quote_id: str = "q-1", **extracted) -> None:
    quote = {
        "quote_id": quote_id,
        "intake_id": "PR-1",
        "filename": "vendor.pdf",
        "status": "completed",
        "extracted_data": {
            "vendor_name": "Acme Reseller",
            "total_amount": 15555.54,
            "currency": "USD",
            "confidence_score": 0.9,
            "line_items": [
                {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
                 "unit_price": 7777.77, "total": 15555.54},
            ],
            **extracted,
        },
    }
    (output_dir / "quote-analysis" / f"{quote_id}.json").write_text(json.dumps(quote))


def _seed_empty(client: TestClient) -> None:
    assert client.post("/api/estimates/PR-1/seed", json={}).status_code == 200


def _add_line(client: TestClient, **overrides) -> str:
    payload = {"description": "Widget", "quantity": 2, **overrides}
    body = client.post("/api/estimates/PR-1/lines", json=payload).json()
    return body["lines"][-1]["id"]


# ----- GET -----

def test_get_returns_404_when_no_estimate(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    assert client.get("/api/estimates/PR-1").status_code == 404


# ----- seed -----

def test_seed_returns_404_for_unknown_intake(client: TestClient, temp_output_dir: Path) -> None:
    assert client.post("/api/estimates/NOPE/seed", json={}).status_code == 404


def test_seed_without_quote_creates_empty_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    response = client.post("/api/estimates/PR-1/seed", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["lines"] == []
    assert body["ready"] is False
    assert body["base_year_total"] == 0
    assert body["seeded_from_quote_id"] is None
    assert client.get("/api/estimates/PR-1").status_code == 200


def test_seed_from_quote_copies_items_but_never_prices(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    response = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"})
    assert response.status_code == 200
    body = response.json()
    assert body["seeded_from_quote_id"] == "q-1"
    line = body["lines"][0]
    assert line["description"] == "Rack server"
    assert line["part_number"] == "RS-900"
    assert line["quantity"] == 2
    assert line["sources"] == []
    assert line["manual_unit_price"] is None
    assert line["selected_unit_price"] is None
    assert line["priced"] is False

    stored = (temp_output_dir / "estimates" / "estimate-PR-1.json").read_text()
    assert "7777.77" not in stored
    assert "15555.54" not in stored


def test_seed_from_quote_without_line_items_uses_product_description(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir, line_items=[], product_description="Annual analytics licence")
    body = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"}).json()
    assert [ln["description"] for ln in body["lines"]] == ["Annual analytics licence"]
    assert body["lines"][0]["quantity"] == 1


def test_seed_returns_404_for_unknown_quote(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    assert client.post("/api/estimates/PR-1/seed", json={"quote_id": "nope"}).status_code == 404


def test_seed_rejects_quote_ids_that_escape_the_quote_directory(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    (temp_output_dir / "secret.json").write_text(json.dumps({
        "extracted_data": {"line_items": [{"description": "SECRET", "quantity": 1}]},
    }))
    for quote_id in ("../secret", str(temp_output_dir / "secret")):
        response = client.post("/api/estimates/PR-1/seed", json={"quote_id": quote_id})
        assert response.status_code == 404
    assert client.get("/api/estimates/PR-1").status_code == 404


def test_seed_from_a_quote_that_has_not_been_analysed_is_404(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    (temp_output_dir / "quote-analysis" / "q-raw.json").write_text(json.dumps({
        "quote_id": "q-raw", "status": "uploaded", "extracted_data": None,
    }))
    assert client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-raw"}).status_code == 404
    assert client.get("/api/estimates/PR-1").status_code == 404


def test_seed_tolerates_odd_quote_line_values(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir, line_items=[
        {"description": "", "part_number": 4471, "quantity": 0, "unit_price": 1, "total": 1},
    ])
    line = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"}).json()["lines"][0]
    assert line["description"] == "Item 1"
    assert line["part_number"] == "4471"
    assert line["quantity"] == 1


def test_seed_twice_without_replace_is_409(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    assert client.post("/api/estimates/PR-1/seed", json={}).status_code == 409


def test_seed_with_replace_discards_existing_lines(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    _seed_empty(client)
    _add_line(client, description="Hand-entered")
    body = client.post(
        "/api/estimates/PR-1/seed", json={"quote_id": "q-1", "replace": True}
    ).json()
    assert [ln["description"] for ln in body["lines"]] == ["Rack server"]


# ----- lines -----

def test_add_line_returns_404_without_estimate(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    response = client.post("/api/estimates/PR-1/lines", json={"description": "Widget"})
    assert response.status_code == 404
    # A request for an estimate that does not exist leaves nothing behind.
    assert not (temp_output_dir / "estimates").exists() or not any(
        (temp_output_dir / "estimates").iterdir()
    )


def test_add_update_and_delete_line(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client, part_number="W-1", manufacturer="WidgetCo")

    body = client.patch(
        f"/api/estimates/PR-1/lines/{line_id}", json={"quantity": 5, "description": "Big widget"}
    ).json()
    line = body["lines"][0]
    assert line["quantity"] == 5
    assert line["description"] == "Big widget"
    assert line["part_number"] == "W-1"  # untouched fields are kept

    body = client.delete(f"/api/estimates/PR-1/lines/{line_id}").json()
    assert body["lines"] == []


def test_add_line_rejects_blank_description(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    response = client.post("/api/estimates/PR-1/lines", json={"description": "  "})
    assert response.status_code == 422


def test_update_unknown_line_is_404(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    assert client.patch("/api/estimates/PR-1/lines/nope", json={"quantity": 2}).status_code == 404


def test_manual_price_without_note_is_422(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    response = client.patch(
        f"/api/estimates/PR-1/lines/{line_id}", json={"manual_unit_price": 12.5}
    )
    assert response.status_code == 422
    assert "manual_note is required" in response.json()["detail"]


def test_unsourced_line_with_price_and_reason_is_priced(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client, quantity=4)
    body = client.patch(
        f"/api/estimates/PR-1/lines/{line_id}",
        json={"manual_unit_price": 2.5, "manual_note": "Custom part, no catalog listing"},
    ).json()
    line = body["lines"][0]
    assert line["price_basis"] == "unsourced"
    assert line["selected_unit_price"] == 2.5
    assert line["extended_price"] == 10.0
    assert body["ready"] is True
    assert body["base_year_total"] == 10.0


def test_explicit_null_clears_manual_price(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    client.patch(
        f"/api/estimates/PR-1/lines/{line_id}",
        json={"manual_unit_price": 9, "manual_note": "reason"},
    )
    body = client.patch(
        f"/api/estimates/PR-1/lines/{line_id}",
        json={"manual_unit_price": None, "manual_note": None},
    ).json()
    assert body["lines"][0]["manual_unit_price"] is None
    assert body["lines"][0]["priced"] is False


# ----- sources -----

def test_add_source_prices_the_line_with_the_median(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client, quantity=2)

    client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE)
    body = client.post(
        f"/api/estimates/PR-1/lines/{line_id}/sources",
        json={**SOURCE, "source_type": "manufacturer_list", "name": "WidgetCo", "unit_price": 120.0},
    ).json()

    line = body["lines"][0]
    assert len(line["sources"]) == 2
    assert all(s["found_by"] == "user" for s in line["sources"])
    assert line["price_basis"] == "median"
    assert line["selected_unit_price"] == 110.0
    assert line["extended_price"] == 220.0
    assert body["ready"] is True


def test_add_source_rejects_missing_reference_and_bad_price(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    url = f"/api/estimates/PR-1/lines/{line_id}/sources"
    assert client.post(url, json={**SOURCE, "reference": ""}).status_code == 422
    assert client.post(url, json={**SOURCE, "unit_price": 0}).status_code == 422


def test_update_and_delete_source(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    body = client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE).json()
    source_id = body["lines"][0]["sources"][0]["id"]
    url = f"/api/estimates/PR-1/lines/{line_id}/sources/{source_id}"

    body = client.patch(url, json={"unit_price": 95.0}).json()
    assert body["lines"][0]["sources"][0]["unit_price"] == 95.0
    assert body["lines"][0]["sources"][0]["name"] == "GSA Advantage"

    assert client.patch(url, json={"unit_price": -1}).status_code == 422
    assert client.patch(
        f"/api/estimates/PR-1/lines/{line_id}/sources/nope", json={"unit_price": 1}
    ).status_code == 404

    body = client.delete(url).json()
    assert body["lines"][0]["sources"] == []
    assert body["lines"][0]["priced"] is False


def test_first_source_replaces_a_price_entered_for_lack_of_sources(
    client: TestClient, temp_output_dir: Path
) -> None:
    """The reason "no pricing found" stops being true once a source exists."""
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    client.patch(
        f"/api/estimates/PR-1/lines/{line_id}",
        json={"manual_unit_price": 15.0, "manual_note": "No pricing found"},
    )

    line = client.post(
        f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE
    ).json()["lines"][0]
    assert line["manual_unit_price"] is None
    assert line["manual_note"] is None
    assert line["price_basis"] == "median"
    assert line["selected_unit_price"] == 100.0


def test_a_second_source_does_not_clear_an_override(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    url = f"/api/estimates/PR-1/lines/{line_id}"
    client.post(f"{url}/sources", json=SOURCE)
    client.patch(url, json={"manual_unit_price": 90.0, "manual_note": "Excludes rack kit"})

    line = client.post(f"{url}/sources", json={**SOURCE, "unit_price": 120.0}).json()["lines"][0]
    assert line["price_basis"] == "override"
    assert line["selected_unit_price"] == 90.0
    assert line["suggested_unit_price"] == 110.0


def test_removing_the_last_source_removes_the_override_with_it(
    client: TestClient, temp_output_dir: Path
) -> None:
    """An override of a median that no longer exists must not become an unsourced price."""
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    url = f"/api/estimates/PR-1/lines/{line_id}"
    body = client.post(f"{url}/sources", json=SOURCE).json()
    source_id = body["lines"][0]["sources"][0]["id"]
    client.patch(url, json={"manual_unit_price": 90.0, "manual_note": "Excludes rack kit"})

    line = client.delete(f"{url}/sources/{source_id}").json()["lines"][0]
    assert line["manual_unit_price"] is None
    assert line["manual_note"] is None
    assert line["priced"] is False


def test_override_requires_note_and_wins_over_median(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE)

    body = client.patch(
        f"/api/estimates/PR-1/lines/{line_id}",
        json={"manual_unit_price": 90.0, "manual_note": "GSA price excludes rack kit"},
    ).json()
    assert body["lines"][0]["price_basis"] == "override"
    assert body["lines"][0]["selected_unit_price"] == 90.0


def test_seed_from_quote_description_drops_its_price(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(
        temp_output_dir, line_items=[],
        product_description="Radar unit, 9.40 GHz, 1,000 nodes, $7,777.77 each",
    )
    body = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"}).json()
    assert body["lines"][0]["description"] == "Radar unit, 9.40 GHz, 1,000 nodes,  each"


def test_prices_and_quantities_above_the_caps_are_422_and_not_stored(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    url = f"/api/estimates/PR-1/lines/{line_id}"

    too_much = {"manual_unit_price": 1e26, "manual_note": "typo"}
    assert client.patch(url, json=too_much).status_code == 422
    assert client.patch(url, json={"quantity": 1_000_001}).status_code == 422
    assert client.post(f"{url}/sources", json={**SOURCE, "unit_price": 1e26}).status_code == 422
    assert client.post(
        "/api/estimates/PR-1/lines", json={"description": "Widget", "quantity": 1_000_001}
    ).status_code == 422

    body = client.get("/api/estimates/PR-1").json()
    assert body["lines"][0]["manual_unit_price"] is None
    assert body["lines"][0]["quantity"] == 2
    assert client.get("/api/intake").status_code == 200


def test_every_change_raises_the_revision(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    seeded = client.post("/api/estimates/PR-1/seed", json={}).json()
    assert seeded["revision"] == 1
    added = client.post("/api/estimates/PR-1/lines", json={"description": "Widget"}).json()
    assert added["revision"] == 2
    reset = client.post("/api/estimates/PR-1/seed", json={"replace": True}).json()
    assert reset["revision"] == 3
    assert client.get("/api/estimates/PR-1").json()["revision"] == 3


def test_a_note_without_a_price_survives_source_changes(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _seed_empty(client)
    line_id = _add_line(client)
    url = f"/api/estimates/PR-1/lines/{line_id}"
    client.patch(url, json={"manual_note": "Ask the vendor about the rack kit"})

    body = client.post(f"{url}/sources", json=SOURCE).json()
    assert body["lines"][0]["manual_note"] == "Ask the vendor about the rack kit"
    source_id = body["lines"][0]["sources"][0]["id"]
    line = client.delete(f"{url}/sources/{source_id}").json()["lines"][0]
    assert line["manual_note"] == "Ask the vendor about the rack kit"


def test_seeding_copies_each_items_manufacturer(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir, line_items=[
        {"description": "Smart-UPS 1500", "quantity": 2, "unit_price": 700, "total": 1400,
         "part_number": "SMT1500C", "manufacturer": " APC "},
        {"description": "Cable", "quantity": 1, "unit_price": 5, "total": 5},
    ])
    response = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"})
    assert response.status_code == 200
    assert [line["manufacturer"] for line in response.json()["lines"]] == ["APC", None]
