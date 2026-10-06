"""Tests for the GET /api/packages summary fields."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write_intake_with_quote(output_dir: Path, intake_id: str, quote_id: str) -> None:
    intake = {
        "id": intake_id,
        "status": "draft",
        "created_at": "2026-04-01T00:00:00",
        "updated_at": "2026-04-01T00:00:00",
        "requisition_number": intake_id,
        "procurement_name": "Test procurement",
        "contract_type": "FFP",
        "requirement_kind": "supply", "is_it_purchase": True,
        "quote_id": quote_id,
    }
    (output_dir / "sessions" / f"intake-{intake_id}.json").write_text(json.dumps(intake))

    quote = {
        "quote_id": quote_id,
        "intake_id": intake_id,
        "filename": "vendor.pdf",
        "status": "completed",
        "extracted_data": {
            "vendor_name": "Acme Corp",
            "total_amount": 12345.67,
            "line_items": [],
            "currency": "USD",
            "confidence_score": 0.9,
        },
    }
    metadata_dir = output_dir / "quote-analysis"
    metadata_dir.mkdir(exist_ok=True)
    (metadata_dir / f"{quote_id}.json").write_text(json.dumps(quote))


def _write_package(output_dir: Path, package_id: str, intake_id: str) -> None:
    pkg_dir = output_dir / "packages" / package_id
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": package_id,
        "intake_id": intake_id,
        "requisition_number": intake_id,
        "procurement_name": "Test procurement",
        "status": "completed",
        "documents": [],
        "created_at": "2026-04-02T00:00:00",
    }))


def test_list_packages_includes_vendor_and_total_from_linked_quote(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake_with_quote(temp_output_dir, "PR-100", "q-abc")
    _write_package(temp_output_dir, "pkg-PR-100", "PR-100")

    response = client.get("/api/packages")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    pkg = body["packages"][0]
    assert pkg["vendor_name"] == "Acme Corp"
    assert pkg["total_amount"] == 12345.67


def test_list_packages_handles_missing_quote_gracefully(client: TestClient, temp_output_dir: Path) -> None:
    intake = {
        "id": "PR-200", "status": "draft",
        "created_at": "2026-04-01T00:00:00", "updated_at": "2026-04-01T00:00:00",
        "requisition_number": "PR-200", "procurement_name": "No quote",
        "contract_type": "FFP", "requirement_kind": "supply", "is_it_purchase": True,
    }
    (temp_output_dir / "sessions" / "intake-PR-200.json").write_text(json.dumps(intake))
    _write_package(temp_output_dir, "pkg-PR-200", "PR-200")

    response = client.get("/api/packages")
    assert response.status_code == 200
    pkg = response.json()["packages"][0]
    assert pkg["vendor_name"] is None
    assert pkg["total_amount"] is None
