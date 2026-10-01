"""Tests for package generation and summaries driven by the estimate."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

SOURCE = {
    "source_type": "gsa_advantage",
    "name": "GSA Advantage",
    "reference": "https://www.gsaadvantage.gov/item/123",
    "unit_price": 6100.0,
    "as_of_date": "2026-09-30",
}


def _write_intake(output_dir: Path, intake_id: str = "PR-1", quote_id: str | None = None) -> None:
    (output_dir / "sessions" / f"intake-{intake_id}.json").write_text(json.dumps({
        "id": intake_id,
        "status": "draft",
        "created_at": "2026-10-01T00:00:00",
        "updated_at": "2026-10-01T00:00:00",
        "requisition_number": intake_id,
        "procurement_name": "Rack servers",
        "contract_type": "FFP",
        "requirement_type": "IT",
        "quote_id": quote_id,
    }))


def _write_quote(output_dir: Path) -> None:
    (output_dir / "quote-analysis" / "q-1.json").write_text(json.dumps({
        "quote_id": "q-1",
        "intake_id": "PR-1",
        "status": "completed",
        "extracted_data": {
            "vendor_name": "Acme Reseller",
            "total_amount": 15555.54,
            "currency": "USD",
            "confidence_score": 0.9,
            "line_items": [],
        },
    }))


def _write_package(output_dir: Path, intake_id: str = "PR-1") -> None:
    pkg_dir = output_dir / "packages" / f"pkg-{intake_id}"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": f"pkg-{intake_id}",
        "intake_id": intake_id,
        "requisition_number": intake_id,
        "procurement_name": "Rack servers",
        "status": "completed",
        "documents": [],
        "created_at": "2026-10-02T00:00:00",
    }))


def _priced_estimate(client: TestClient) -> None:
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post(
        "/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 2}
    ).json()
    line_id = body["lines"][0]["id"]
    client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE)


def test_generate_is_409_without_an_estimate(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    response = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert response.status_code == 409
    assert "Estimate step" in response.json()["detail"]
    assert not (temp_output_dir / "packages" / "pkg-PR-1").exists()


def test_generate_is_409_when_estimate_is_not_ready(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    client.post("/api/estimates/PR-1/seed", json={})
    client.post("/api/estimates/PR-1/lines", json={"description": "Rack server"})
    response = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert response.status_code == 409
    assert "not ready" in response.json()["detail"]


def test_generate_starts_when_estimate_is_ready(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    response = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert response.status_code == 200
    assert response.json()["id"] == "pkg-PR-1"


def test_package_summary_total_comes_from_the_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir, quote_id="q-1")
    _write_quote(temp_output_dir)
    _write_package(temp_output_dir)
    _priced_estimate(client)

    pkg = client.get("/api/packages").json()["packages"][0]
    assert pkg["vendor_name"] == "Acme Reseller"
    assert pkg["total_amount"] == 12200.0
    assert client.get("/api/packages/pkg-PR-1").json()["total_amount"] == 12200.0


def test_deleting_a_package_deletes_the_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_package(temp_output_dir)
    _priced_estimate(client)
    estimate_file = temp_output_dir / "estimates" / "estimate-PR-1.json"
    assert estimate_file.exists()
    assert client.delete("/api/packages/pkg-PR-1").status_code == 200
    assert not estimate_file.exists()
