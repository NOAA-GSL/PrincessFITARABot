"""Tests for GET /api/intake (list)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write_intake(output_dir: Path, intake_id: str, name: str, updated_at: str) -> None:
    """Helper to drop an intake JSON file directly into the sessions dir."""
    sessions_dir = output_dir / "sessions"
    sessions_dir.mkdir(exist_ok=True)
    payload = {
        "id": intake_id,
        "status": "draft",
        "created_at": updated_at,
        "updated_at": updated_at,
        "requisition_number": intake_id,
        "procurement_name": name,
        "contract_type": "FFP",
        "requirement_kind": "supply", "is_it_purchase": True,
    }
    (sessions_dir / f"intake-{intake_id}.json").write_text(json.dumps(payload))


def test_list_returns_empty_envelope_when_no_intakes(client: TestClient, temp_output_dir: Path) -> None:
    response = client.get("/api/intake")
    assert response.status_code == 200
    body = response.json()
    assert body == {"intakes": [], "total": 0, "page": 1, "per_page": 20}


def test_list_returns_intakes_sorted_by_updated_desc(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir, "PR-001", "Older", "2026-01-01T00:00:00")
    _write_intake(temp_output_dir, "PR-002", "Newer", "2026-02-01T00:00:00")
    _write_intake(temp_output_dir, "PR-003", "Newest", "2026-03-01T00:00:00")

    response = client.get("/api/intake")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert [i["requisition_number"] for i in body["intakes"]] == ["PR-003", "PR-002", "PR-001"]


def test_list_paginates(client: TestClient, temp_output_dir: Path) -> None:
    for i in range(25):
        _write_intake(temp_output_dir, f"PR-{i:03d}", f"Intake {i}", f"2026-01-{i+1:02d}T00:00:00")

    response = client.get("/api/intake?page=2&per_page=10")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 25
    assert body["page"] == 2
    assert body["per_page"] == 10
    assert len(body["intakes"]) == 10


def test_list_skips_malformed_intake_files(client: TestClient, temp_output_dir: Path) -> None:
    sessions_dir = temp_output_dir / "sessions"
    # one valid file
    _write_intake(temp_output_dir, "PR-OK", "Valid", "2026-04-01T00:00:00")
    # one corrupted JSON
    (sessions_dir / "intake-CORRUPT.json").write_text("{not valid json")
    # one missing required keys
    (sessions_dir / "intake-PARTIAL.json").write_text('{"id": "PARTIAL"}')

    response = client.get("/api/intake")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["intakes"][0]["requisition_number"] == "PR-OK"
