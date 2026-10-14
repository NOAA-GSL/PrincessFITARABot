"""Tests for the price basis recorded on a generated package."""
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

SOURCE = {
    "source_type": "gsa_advantage",
    "name": "GSA Advantage",
    "reference": "https://www.gsaadvantage.gov/item/123",
    "unit_price": 6100.0,
    "as_of_date": "2026-09-30",
}


def _write_intake(output_dir: Path, **fields: Any) -> None:
    (output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1",
        "status": "draft",
        "created_at": "2026-10-01T00:00:00",
        "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1",
        "procurement_name": "Rack servers",
        "contract_type": "FFP",
        "requirement_kind": "supply", "is_it_purchase": True,
        "quote_id": "q-1",
        **fields,
    }))


def _write_quote(output_dir: Path) -> None:
    (output_dir / "quote-analysis" / "q-1.json").write_text(json.dumps({
        "quote_id": "q-1",
        "intake_id": "PR-1",
        "status": "completed",
        "extracted_data": {
            "vendor_name": "Acme Reseller",
            "quote_number": "Q-77",
            "total_amount": 15555.54,
            "currency": "USD",
            "confidence_score": 0.9,
            "line_items": [
                {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
                 "unit_price": 7777.77, "total": 15555.54},
            ],
        },
    }))


def _priced_estimate(client: TestClient) -> None:
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post(
        "/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 2}
    ).json()
    line_id = body["lines"][0]["id"]
    assert client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE).status_code == 200


@pytest.fixture
def recording_filler(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace the form filler so generation records its input and writes nothing."""
    captured: dict[str, Any] = {}

    class RecordingFiller:
        def __init__(self, intake_data: dict[str, Any], **_: Any) -> None:
            captured.update(intake_data)

        def __getattr__(self, name: str) -> Any:
            return lambda *args, **kwargs: None

    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", RecordingFiller)
    return captured


def test_opted_out_package_records_the_quote_basis_and_total(
    client: TestClient, temp_output_dir: Path, recording_filler: dict[str, Any]
) -> None:
    _write_intake(temp_output_dir, price_basis="vendor_quote")
    _write_quote(temp_output_dir)

    assert client.post("/api/packages/generate", json={"intake_id": "PR-1"}).status_code == 200

    record = json.loads((temp_output_dir / "packages" / "pkg-PR-1" / "package.json").read_text())
    assert record["price_basis"] == "vendor_quote"
    assert record["total_amount"] == 15555.54
    assert recording_filler["price_basis"] == "vendor_quote"
    assert recording_filler["line_items"][0]["unit_price"] == 7777.77

    listed = client.get("/api/packages").json()["packages"][0]
    assert listed["price_basis"] == "vendor_quote"
    assert listed["total_amount"] == 15555.54
    assert client.get("/api/packages/pkg-PR-1").json()["price_basis"] == "vendor_quote"


def test_independent_package_records_its_basis(
    client: TestClient, temp_output_dir: Path, recording_filler: dict[str, Any]
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    _priced_estimate(client)

    assert client.post("/api/packages/generate", json={"intake_id": "PR-1"}).status_code == 200

    assert client.get("/api/packages/pkg-PR-1").json()["price_basis"] == "independent_estimate"
    assert recording_filler["total_amount"] == 12200.0


def test_opted_out_in_agent_mode_still_needs_an_estimate(
    client: TestClient, temp_output_dir: Path, recording_filler: dict[str, Any], agent_mode
) -> None:
    _write_intake(temp_output_dir, price_basis="vendor_quote")
    _write_quote(temp_output_dir)
    response = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert response.status_code == 409
    assert "no cost estimate" in response.json()["detail"]


def test_opted_out_without_prices_is_409(
    client: TestClient, temp_output_dir: Path, recording_filler: dict[str, Any]
) -> None:
    _write_intake(temp_output_dir, price_basis="vendor_quote", quote_id=None)
    response = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert response.status_code == 409
    assert "quote has no prices" in response.json()["detail"]


def test_older_packages_have_no_recorded_basis(client: TestClient, temp_output_dir: Path) -> None:
    pkg_dir = temp_output_dir / "packages" / "pkg-PR-1"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": "pkg-PR-1", "intake_id": "PR-1", "requisition_number": "PR-1",
        "procurement_name": "Rack servers", "status": "completed", "documents": [],
        "created_at": "2026-04-01T00:00:00",
    }))
    assert client.get("/api/packages/pkg-PR-1").json()["price_basis"] is None


# --- lines priced from the quote ---------------------------------------------

def _quote_priced_estimate(client: TestClient, agent_mode, *, add_sourced_line: bool) -> None:
    """Seed from the quote; research finds nothing; the person takes the quote price."""
    client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"})
    if add_sourced_line:
        body = client.post(
            "/api/estimates/PR-1/lines", json={"description": "Rail kit", "quantity": 2}
        ).json()
        line_id = body["lines"][-1]["id"]
        client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE)
    assert client.post("/api/estimates/PR-1/quote-prices", json={}).status_code == 200


def test_a_package_with_some_quote_priced_lines_says_so(
    client: TestClient, temp_output_dir: Path, recording_filler: dict[str, Any], agent_mode
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    _quote_priced_estimate(client, agent_mode, add_sourced_line=True)

    assert client.post("/api/packages/generate", json={"intake_id": "PR-1"}).status_code == 200

    package = client.get("/api/packages/pkg-PR-1").json()
    assert package["price_basis"] == "partly_vendor_quote"
    assert client.get("/api/packages").json()["packages"][0]["price_basis"] == "partly_vendor_quote"
    assert (
        "1 line is priced from the vendor quote because research found no independent price."
        in package["validation_warnings"]
    )
    # The documents are still built on the estimate path.
    assert recording_filler["price_basis"] == "independent_estimate"
    assert recording_filler["quote_priced_lines"] == ["Rack server"]
    assert recording_filler["quote_priced_reference"] == "vendor quote Q-77 from Acme Reseller"


def test_a_package_with_every_line_from_the_quote_is_a_vendor_quote_package(
    client: TestClient, temp_output_dir: Path, recording_filler: dict[str, Any], agent_mode
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    _quote_priced_estimate(client, agent_mode, add_sourced_line=False)

    assert client.post("/api/packages/generate", json={"intake_id": "PR-1"}).status_code == 200

    assert client.get("/api/packages/pkg-PR-1").json()["price_basis"] == "vendor_quote"
    assert recording_filler["price_basis"] == "independent_estimate"
