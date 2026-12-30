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
    assert json.loads(path.read_text())["checklist_provided"] == {}


def test_tick_changes_updated_at(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir)
    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True})
    assert r.json()["updated_at"] != "2026-10-01T00:00:00"
    assert json.loads(path.read_text())["updated_at"] == r.json()["updated_at"]


def test_untick_without_a_mark_writes_nothing(client: TestClient, temp_output_dir: Path) -> None:
    # A file already in the current shape, so reading it migrates nothing.
    path = _write(temp_output_dir, requirement_kind_reason=None)
    before = path.read_text()
    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": False})
    assert r.status_code == 200
    assert r.json()["updated_at"] == "2026-10-01T00:00:00"
    assert r.json()["data"]["checklist_provided"] == {}
    assert path.read_text() == before


def test_tick_404_for_unknown_intake(client: TestClient, temp_output_dir: Path) -> None:
    assert client.patch("/api/intake/nope/checklist/eo_14222", json={"provided": True}).status_code == 404
    assert client.patch("/api/intake/nope/checklist/bogus", json={"provided": True}).status_code == 404


def test_tick_rejects_unknown_and_generated_keys(client: TestClient, temp_output_dir: Path) -> None:
    _write(temp_output_dir)
    assert client.patch("/api/intake/PR-1/checklist/bogus", json={"provided": True}).status_code == 422
    assert client.patch("/api/intake/PR-1/checklist/igce", json={"provided": True}).status_code == 422
    # Item 1 is generated for a supply, external for a service.
    assert client.patch("/api/intake/PR-1/checklist/requirements_document", json={"provided": True}).status_code == 422
    _write(temp_output_dir, requirement_kind="service")
    assert client.patch("/api/intake/PR-1/checklist/requirements_document", json={"provided": True}).status_code == 200
    # An unknown key is refused whichever way it is set.
    assert client.patch("/api/intake/PR-1/checklist/bogus", json={"provided": False}).status_code == 422


def test_stale_tick_on_a_generated_key_can_be_cleared(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir, requirement_kind="service")
    assert client.patch("/api/intake/PR-1/checklist/requirements_document", json={"provided": True}).status_code == 200
    # Switching to a supply makes item 1 generated; the tick is now stale.
    assert client.put("/api/intake/PR-1", json={"requirement_kind": "supply"}).status_code == 200
    preview = client.get("/api/intake/PR-1/checklist").json()
    assert {e["key"]: e for e in preview["entries"]}["requirements_document"]["status"] == "will_generate"
    assert "requirements_document" in json.loads(path.read_text())["checklist_provided"]

    r = client.patch("/api/intake/PR-1/checklist/requirements_document", json={"provided": False})
    assert r.status_code == 200
    assert "requirements_document" not in json.loads(path.read_text())["checklist_provided"]


def test_put_does_not_touch_the_ticks(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir)
    client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True, "note": "Drive link"})
    ticks = json.loads(path.read_text())["checklist_provided"]
    assert "eo_14222" in ticks

    for sent in ({}, {"bogus": {"note": "x", "provided_at": "2026-10-01T00:00:00"}}):
        r = client.put("/api/intake/PR-1", json={"checklist_provided": sent})
        assert r.status_code == 200
        assert r.json()["data"]["checklist_provided"] == ticks
        assert json.loads(path.read_text())["checklist_provided"] == ticks


def test_tick_when_stored_marks_are_null(client: TestClient, temp_output_dir: Path) -> None:
    path = _write(temp_output_dir, checklist_provided=None)
    assert [i["id"] for i in client.get("/api/intake").json()["intakes"]] == ["PR-1"]
    assert client.get("/api/intake/PR-1").status_code == 200
    # Reading it wrote the empty dict back, like any other migration.
    assert json.loads(path.read_text())["checklist_provided"] == {}

    path = _write(temp_output_dir, checklist_provided=None)
    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True})
    assert r.status_code == 200
    assert "eo_14222" in json.loads(path.read_text())["checklist_provided"]


def test_malformed_stored_mark_does_not_make_the_intake_unreadable(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write(temp_output_dir, checklist_provided={"eo_14222": "yes"})
    r = client.get("/api/intake/PR-1")
    assert r.status_code == 200
    assert r.json()["data"]["checklist_provided"] == {}
    assert [i["id"] for i in client.get("/api/intake").json()["intakes"]] == ["PR-1"]


# --- purchase path -------------------------------------------------------------------------------

def _refused(client: TestClient, key: str) -> str:
    r = client.patch(f"/api/intake/PR-1/checklist/{key}", json={"provided": True, "note": "sent"})
    assert r.status_code == 422, (key, r.status_code)
    return r.json()["detail"]


def test_on_a_micropurchase_items_the_path_does_not_require_cannot_be_ticked(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    path = _write(temp_output_dir, purchase_path="micropurchase")
    preview = {e["key"]: e for e in client.get("/api/intake/PR-1/checklist").json()["entries"]}
    for key in ("other_procurement_information", "eo_14222"):
        assert (preview[key]["applies"], preview[key]["reason"]) == (False, "Not required for a micropurchase")
        assert _refused(client, key) == f"{key} is not required for this purchase and cannot be marked provided."
    assert json.loads(path.read_text())["checklist_provided"] == {}


def test_on_a_micropurchase_the_requirements_document_is_generated_even_for_a_service(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    """Without a path a service's requirements document is an outside item that can be ticked."""
    path = _write(temp_output_dir, purchase_path="micropurchase", requirement_kind="service")
    preview = {e["key"]: e for e in client.get("/api/intake/PR-1/checklist").json()["entries"]}
    assert preview["requirements_document"]["source"] == "generated"
    detail = _refused(client, "requirements_document")
    assert detail == "requirements_document is generated by the system and cannot be marked provided."
    assert json.loads(path.read_text())["checklist_provided"] == {}


def test_a_tick_made_before_the_path_was_set_can_still_be_cleared(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    path = _write(temp_output_dir)
    assert client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True}).status_code == 200
    data = json.loads(path.read_text())
    data["purchase_path"] = "micropurchase"
    path.write_text(json.dumps(data))
    assert client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": False}).status_code == 200
    assert json.loads(path.read_text())["checklist_provided"] == {}


def test_a_path_with_no_limit_ticks_as_before(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    _write(temp_output_dir, purchase_path="over_micropurchase", requirement_kind="service")
    for key in ("other_procurement_information", "eo_14222", "requirements_document"):
        assert client.patch(f"/api/intake/PR-1/checklist/{key}", json={"provided": True}).status_code == 200
    assert _refused(client, "igce") == "igce is generated by the system and cannot be marked provided."
