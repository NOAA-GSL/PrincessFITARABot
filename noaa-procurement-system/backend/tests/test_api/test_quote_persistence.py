"""Tests that quote upload + analyze persist metadata to disk."""
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _fake_pdf_bytes() -> bytes:
    # Minimum-viable PDF header — pypdf will accept it for text extraction (returns empty text).
    return b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\nxref\n0 3\n0000000000 65535 f\n0000000015 00000 n\n0000000058 00000 n\ntrailer<</Size 3/Root 1 0 R>>\nstartxref\n104\n%%EOF\n"


def test_upload_writes_metadata_json_with_intake_id(client: TestClient, temp_output_dir: Path) -> None:
    files = {"file": ("test.pdf", io.BytesIO(_fake_pdf_bytes()), "application/pdf")}
    data = {"intake_id": "PR-001"}

    response = client.post("/api/quotes/upload", files=files, data=data)
    assert response.status_code == 200
    body = response.json()
    quote_id = body["id"]

    metadata_file = temp_output_dir / "quote-analysis" / f"{quote_id}.json"
    assert metadata_file.exists(), "upload must persist a metadata JSON file"

    metadata = json.loads(metadata_file.read_text())
    assert metadata["quote_id"] == quote_id
    assert metadata["intake_id"] == "PR-001"
    assert metadata["filename"] == "test.pdf"
    assert metadata["status"] == "uploaded"
    assert metadata["extracted_data"] is None


def test_upload_without_intake_id_persists_with_null_intake(client: TestClient, temp_output_dir: Path) -> None:
    files = {"file": ("orphan.pdf", io.BytesIO(_fake_pdf_bytes()), "application/pdf")}

    response = client.post("/api/quotes/upload", files=files)
    assert response.status_code == 200
    quote_id = response.json()["id"]

    metadata = json.loads((temp_output_dir / "quote-analysis" / f"{quote_id}.json").read_text())
    assert metadata["intake_id"] is None
    assert metadata["filename"] == "orphan.pdf"


def test_analyze_updates_persisted_metadata(client: TestClient, temp_output_dir: Path) -> None:
    # Upload first
    files = {"file": ("vendor.pdf", io.BytesIO(_fake_pdf_bytes()), "application/pdf")}
    data = {"intake_id": "PR-100"}
    upload_response = client.post("/api/quotes/upload", files=files, data=data)
    quote_id = upload_response.json()["id"]

    # Analyze (will fall back to regex since no LLM key in tests)
    response = client.post(f"/api/quotes/{quote_id}/analyze")
    assert response.status_code == 200

    metadata = json.loads((temp_output_dir / "quote-analysis" / f"{quote_id}.json").read_text())
    # status should now be completed (or failed, depending on env), but no longer "uploaded"
    assert metadata["status"] in ("completed", "failed")
    if metadata["status"] == "completed":
        assert metadata["extracted_data"] is not None
        assert metadata["intake_id"] == "PR-100"  # preserved from upload
        assert metadata["filename"] == "vendor.pdf"  # preserved from upload
