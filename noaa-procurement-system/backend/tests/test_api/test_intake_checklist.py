"""GET /intake/{id}/checklist (preview) and PATCH /intake/{id}/checklist/{key} (tick)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient


def _write(output_dir: Path, **fields) -> Path:
    path = output_dir / "sessions" / "intake-PR-1.json"
    path.write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Rack servers",
        "contract_type": "FFP", "requirement_kind": "supply", "is_sole_source": False,
        "is_it_purchase": True, "checklist_provided": {}, **fields,
    }))
    return path


def test_preview_lists_eight_entries(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir)
    body = client.get("/api/intake/PR-1/checklist").json()
    assert [e["key"] for e in body["entries"]][:2] == ["requirements_document", "igce"]
    assert len(body["entries"]) == 8
    by = {e["key"]: e for e in body["entries"]}
    assert by["section_508"]["status"] == "will_generate"
    assert by["sole_source"]["status"] == "not_applicable"
    assert by["eo_14222"]["status"] == "needed"


def test_preview_404_for_unknown_intake(client: TestClient, temp_output_dir: Path) -> None:
    assert client.get("/api/intake/nope/checklist").status_code == 404


def test_tick_and_untick_external_item(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir)
    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True, "note": "Drive link"})
    assert r.status_code == 200
    mark = r.json()["data"]["checklist_provided"]["eo_14222"]
    assert mark["note"] == "Drive link" and mark["provided_at"]
    assert json.loads(path.read_text())["checklist_provided"]["eo_14222"]["note"] == "Drive link"
    preview = client.get("/api/intake/PR-1/checklist").json()
    assert {e["key"]: e for e in preview["entries"]}["eo_14222"]["status"] == "provided"

    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": False})
    assert r.json()["data"]["checklist_provided"] == {}


def test_tick_rejects_unknown_and_generated_keys(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir)
    assert client.patch("/api/intake/PR-1/checklist/bogus", json={"provided": True}).status_code == 422
    assert client.patch("/api/intake/PR-1/checklist/igce", json={"provided": True}).status_code == 422
    # Item 1 is generated for a supply, external for a service.
    assert client.patch("/api/intake/PR-1/checklist/requirements_document", json={"provided": True}).status_code == 422
    _write(temp_output_dir, requirement_kind="service")
    assert client.patch("/api/intake/PR-1/checklist/requirements_document", json={"provided": True}).status_code == 200


def test_tick_when_stored_marks_are_null(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir, checklist_provided=None)
    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True})
    assert r.status_code == 200
    assert "eo_14222" in json.loads(path.read_text())["checklist_provided"]
