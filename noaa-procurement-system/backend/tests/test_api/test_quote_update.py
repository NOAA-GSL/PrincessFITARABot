"""Tests for PUT /api/quotes/{id}."""
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _fake_pdf_bytes() -> bytes:
    return b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\nxref\n0 3\n0000000000 65535 f\n0000000015 00000 n\n0000000058 00000 n\ntrailer<</Size 3/Root 1 0 R>>\nstartxref\n104\n%%EOF\n"


def _upload_one(client: TestClient, intake_id: str = "PR-1") -> str:
    response = client.post(
        "/api/quotes/upload",
        files={"file": ("v.pdf", io.BytesIO(_fake_pdf_bytes()), "application/pdf")},
        data={"intake_id": intake_id},
    )
    return response.json()["id"]


def test_put_persists_extracted_data(client: TestClient, temp_output_dir: Path) -> None:
    quote_id = _upload_one(client)

    payload = {
        "vendor_name": "Acme Corp",
        "quote_number": "Q-12345",
        "total_amount": 9876.54,
        "currency": "USD",
        "line_items": [
            {"description": "Widget", "quantity": 10, "unit_price": 100.0, "total": 1000.0},
            {"description": "Gizmo", "quantity": 1, "unit_price": 8876.54, "total": 8876.54},
        ],
        "confidence_score": 1.0,
    }
    response = client.put(f"/api/quotes/{quote_id}", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["extracted_data"]["vendor_name"] == "Acme Corp"
    assert body["extracted_data"]["total_amount"] == 9876.54
    assert len(body["extracted_data"]["line_items"]) == 2

    metadata = json.loads((temp_output_dir / "quote-analysis" / f"{quote_id}.json").read_text())
    assert metadata["extracted_data"]["vendor_name"] == "Acme Corp"
    assert metadata["status"] == "completed"


def test_put_returns_404_for_missing_quote(client: TestClient, temp_output_dir: Path) -> None:
    payload = {"vendor_name": "x", "currency": "USD", "line_items": [], "confidence_score": 0.0}
    response = client.put("/api/quotes/does-not-exist", json=payload)
    assert response.status_code == 404


def test_put_rejects_invalid_payload(client: TestClient, temp_output_dir: Path) -> None:
    quote_id = _upload_one(client)
    bad = {"currency": "USD", "line_items": [], "confidence_score": 99.0}
    response = client.put(f"/api/quotes/{quote_id}", json=bad)
    assert response.status_code == 422
