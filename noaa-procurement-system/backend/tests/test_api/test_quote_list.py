"""Tests for GET /api/quotes?intake_id=..."""
import io
from pathlib import Path

from fastapi.testclient import TestClient


def _pdf() -> bytes:
    return b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\nxref\n0 3\n0000000000 65535 f\n0000000015 00000 n\n0000000058 00000 n\ntrailer<</Size 3/Root 1 0 R>>\nstartxref\n104\n%%EOF\n"


def _upload(client: TestClient, intake_id: str, name: str) -> str:
    return client.post(
        "/api/quotes/upload",
        files={"file": (name, io.BytesIO(_pdf()), "application/pdf")},
        data={"intake_id": intake_id},
    ).json()["id"]


def test_list_returns_quotes_for_specified_intake(client: TestClient, temp_output_dir: Path) -> None:
    a = _upload(client, "PR-A", "a.pdf")
    b = _upload(client, "PR-A", "b.pdf")
    _ = _upload(client, "PR-B", "c.pdf")  # noise

    response = client.get("/api/quotes", params={"intake_id": "PR-A"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    ids = sorted(q["quote_id"] for q in body["quotes"])
    assert ids == sorted([a, b])
    filenames = sorted(q["filename"] for q in body["quotes"])
    assert filenames == ["a.pdf", "b.pdf"]


def test_list_returns_empty_envelope_when_no_match(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/quotes", params={"intake_id": "PR-NONE"})
    assert response.status_code == 200
    assert response.json() == {"quotes": [], "total": 0}


def test_list_skips_malformed_metadata_files(client: TestClient, temp_output_dir: Path) -> None:
    good = _upload(client, "PR-X", "good.pdf")
    (temp_output_dir / "quote-analysis" / "junk.json").write_text("{not json")

    response = client.get("/api/quotes", params={"intake_id": "PR-X"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["quotes"][0]["quote_id"] == good
