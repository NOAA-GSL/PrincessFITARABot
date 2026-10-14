"""Intake endpoints: legacy files migrate on read, create suggests a kind, update sets the reason rule."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write(output_dir: Path, intake_id: str, **fields) -> Path:
    path = output_dir / "sessions" / f"intake-{intake_id}.json"
    path.write_text(json.dumps({
        "id": intake_id, "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": intake_id, "procurement_name": "Rack servers",
        "contract_type": "FFP", **fields,
    }))
    return path


def test_get_migrates_legacy_file_and_persists(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir, "PR-1", requirement_type="Services")
    body = client.get("/api/intake/PR-1").json()
    assert body["data"]["requirement_kind"] == "service"
    assert "requirement_type" not in body["data"]
    stored = json.loads(path.read_text())
    assert stored["requirement_kind"] == "service"
    assert "requirement_type" not in stored
    assert stored["checklist_provided"] == {}


def test_list_migrates_legacy_files(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir, "PR-1", requirement_type="IT")
    body = client.get("/api/intake").json()
    assert body["intakes"][0]["data"]["requirement_kind"] == "supply"
    assert body["intakes"][0]["data"]["is_it_purchase"] is True
    # Listing migrates in memory only; the file keeps its legacy shape.
    assert "requirement_type" in json.loads(path.read_text())


def test_get_survives_a_failed_write_back(client: TestClient, temp_output_dir: Path, monkeypatch) -> None:
    _write(temp_output_dir, "PR-8", requirement_type="Services")

    def boom(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr("app.api.routes.intake.save_intake", boom)
    response = client.get("/api/intake/PR-8")
    assert response.status_code == 200
    assert response.json()["data"]["requirement_kind"] == "service"


def test_create_without_kind_suggests_from_title(client: TestClient, temp_output_dir: Path) -> None:
    body = client.post("/api/intake", json={
        "requisition_number": "PR-2", "procurement_name": "Backup software subscription",
    }).json()
    assert body["data"]["requirement_kind"] == "service"
    assert body["data"]["requirement_kind_reason"] == "Found 'subscription' in the title."


def test_create_with_kind_stores_it_as_confirmed(client: TestClient, temp_output_dir: Path) -> None:
    body = client.post("/api/intake", json={
        "requisition_number": "PR-3", "procurement_name": "Backup software subscription",
        "requirement_kind": "supply",
    }).json()
    assert body["data"]["requirement_kind"] == "supply"
    assert body["data"]["requirement_kind_reason"] is None


def test_update_with_kind_only_clears_the_reason(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir, "PR-4", requirement_kind="service", requirement_kind_reason="Found 'license' in the title.")
    body = client.put("/api/intake/PR-4", json={"requirement_kind": "supply"}).json()
    assert body["data"]["requirement_kind"] == "supply"
    assert body["data"]["requirement_kind_reason"] is None


def test_update_with_kind_and_reason_keeps_the_reason(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir, "PR-5", requirement_kind="supply", requirement_kind_reason=None)
    body = client.put("/api/intake/PR-5", json={
        "requirement_kind": "service", "requirement_kind_reason": "Suggested from the quote.",
    }).json()
    assert body["data"]["requirement_kind_reason"] == "Suggested from the quote."


def test_update_without_kind_leaves_the_reason_alone(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir, "PR-6", requirement_kind="service", requirement_kind_reason="Suggested from the quote.")
    body = client.put("/api/intake/PR-6", json={"procurement_name": "Renamed"}).json()
    assert body["data"]["requirement_kind_reason"] == "Suggested from the quote."


def test_legacy_requirement_type_in_update_is_ignored(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir, "PR-7", requirement_kind="supply")
    response = client.put("/api/intake/PR-7", json={"requirement_type": "Services"})
    assert response.status_code == 200
    assert response.json()["data"]["requirement_kind"] == "supply"


def test_update_with_explicit_null_kind_leaves_the_reason(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir, "PR-9", requirement_kind="service", requirement_kind_reason="Suggested from the quote.")
    body = client.put("/api/intake/PR-9", json={"requirement_kind": None}).json()
    assert body["data"]["requirement_kind_reason"] == "Suggested from the quote."
