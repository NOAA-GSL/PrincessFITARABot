"""Two fields of the intake that nothing reads are gone, and a record that holds them is still read.

``time_constraint`` was printed on the NOAALink Worksheet alone, which is no
longer made; ``special_requirements`` was never asked for, written or read.
An intake stored with either loads, is saved and gets a package; a page
loaded before the change may still send one with what it saves, and it is
passed over.
"""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.models.intake import IntakeData, IntakeUpdate
from tests.conftest import FillerSpy

GONE = ("time_constraint", "special_requirements")
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}


def test_the_intake_has_neither_field() -> None:
    for model in (IntakeUpdate, IntakeData):
        assert not set(GONE) & set(model.model_fields)


def test_a_stored_intake_that_holds_them_loads_is_saved_and_gets_a_package(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path) -> None:
    record = temp_output_dir / "sessions" / "intake-PR-1.json"
    record.write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Rack servers", "contract_type": "FFP",
        "requirement_kind": "supply", "is_sole_source": False, "is_it_purchase": True,
        "delivery_schedule": "2026-07-01", "checklist_provided": {},
        "psc_code": "7025", "naics_code": "334111",
        "checked_agency_inventory": True, "checked_excess_property": True,
        "time_constraint": "2026-06-15", "special_requirements": "Rack rails included.",
    }))
    read = client.get("/api/intake/PR-1")
    assert read.status_code == 200 and not set(GONE) & set(read.json()["data"])
    assert client.get("/api/intake").status_code == 200
    saved = client.put("/api/intake/PR-1", json={
        "procurement_name": "Rack servers", "time_constraint": "2026-06-20", "special_requirements": "None."})
    assert saved.status_code == 200 and not set(GONE) & set(saved.json()["data"])
    assert saved.json()["data"]["delivery_schedule"] == "2026-07-01"
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post("/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 2}).json()
    assert client.post(f"/api/estimates/PR-1/lines/{body['lines'][0]['id']}/sources", json=SOURCE).status_code == 200
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert r.status_code == 200, r.text
    pkg = client.get(f"/api/packages/{r.json()['id']}").json()
    assert pkg["status"] == "completed" and pkg["documents"] and pkg["validation_issues"] == [], pkg
    assert "fill_statement_of_need" in fake_filler.calls
