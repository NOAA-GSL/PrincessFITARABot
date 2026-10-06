"""The package records which checklist items applied and how generation went."""
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import package_rules
from app.api.routes.packages import _merge_checklist

SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}


def _write_intake(output_dir: Path, **fields: Any) -> Path:
    path = output_dir / "sessions" / "intake-PR-1.json"
    path.write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Rack servers", "contract_type": "FFP",
        "requirement_kind": "supply", "is_sole_source": False, "is_it_purchase": True,
        "delivery_schedule": "2026-07-01", "checklist_provided": {}, **fields,
    }))
    return path


def _priced_estimate(client: TestClient) -> None:
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post("/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 2}).json()
    line_id = body["lines"][0]["id"]
    assert client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE).status_code == 200


@pytest.fixture
def fake_filler(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A form filler that writes a tiny file for every fill_* it is asked for and
    records which ones were called. ``skip`` names methods that return None."""
    calls: list[str] = []
    skip: set[str] = set()

    class FakeFiller:
        def __init__(self, intake_data: dict[str, Any], output_dir: Path, **_: Any) -> None:
            self.output_dir = output_dir

        def __getattr__(self, name: str) -> Any:
            def fill(*args: Any, **kwargs: Any):
                calls.append(name)
                if name in skip:
                    return None
                path = self.output_dir / f"{name}.pdf"
                path.write_bytes(b"%PDF-1.4 fake")
                return path
            return fill

    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", FakeFiller)
    return calls, skip


def _generate(client: TestClient) -> dict:
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert r.status_code == 200, r.text
    return client.get(f"/api/packages/{r.json()['id']}").json()


def test_snapshot_marks_generated_and_not_applicable(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    by = {e["key"]: e for e in pkg["checklist"]}
    assert by["igce"]["status"] == "generated"
    assert by["igce"]["download_url"].endswith("fill_igce.pdf")
    assert by["requirements_document"]["status"] == "generated"
    assert by["section_508"]["status"] == "generated"
    assert by["sole_source"]["status"] == "not_applicable"
    assert by["eo_14222"]["status"] == "needed"
    assert pkg["validation_passed"] is True
    assert pkg["validation_issues"] == [] and pkg["validation_warnings"] == []


def test_rules_decide_conditional_documents(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    calls, _ = fake_filler
    _write_intake(temp_output_dir, is_sole_source=False, is_it_purchase=False)
    _priced_estimate(client)
    _generate(client)
    assert "fill_brand_sole_source" not in calls
    assert "fill_section_508" not in calls

    calls.clear()
    _write_intake(temp_output_dir, is_sole_source=True, is_it_purchase=True)
    _generate(client)
    assert "fill_brand_sole_source" in calls
    assert "fill_section_508" in calls


def test_missing_document_is_an_issue(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    _, skip = fake_filler
    skip.add("fill_fitara")
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    by = {e["key"]: e for e in pkg["checklist"]}
    assert by["fitara"]["status"] == "missing"
    assert pkg["validation_passed"] is False
    assert pkg["validation_issues"] == ["FITARA was not generated."]


def test_date_gap_is_a_warning(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    _write_intake(temp_output_dir, delivery_schedule=None)
    _priced_estimate(client)
    pkg = _generate(client)
    assert pkg["validation_warnings"] == ["No estimated delivery date; FITARA shows TBD."]
    assert pkg["validation_passed"] is True


def test_ticks_are_merged_on_read(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    assert {e["key"]: e for e in pkg["checklist"]}["eo_14222"]["status"] == "needed"
    client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True, "note": "Sent"})
    detail = client.get(f"/api/packages/{pkg['id']}").json()
    assert {e["key"]: e for e in detail["checklist"]}["eo_14222"]["status"] == "provided"
    listed = client.get("/api/packages").json()["packages"][0]
    assert {e["key"]: e for e in listed["checklist"]}["eo_14222"]["note"] == "Sent"


def test_corrupt_intake_leaves_the_snapshot_alone(temp_output_dir: Path) -> None:
    # Called directly: on a package read, _package_summary parses the same file
    # first and has no such guard.
    _write_intake(temp_output_dir).write_text("{not json")
    stored = [e.model_dump() for e in package_rules.build_checklist({"requirement_kind": "supply"})]
    pkg_data = {"intake_id": "PR-1", "checklist": stored}
    _merge_checklist(pkg_data, temp_output_dir)
    assert pkg_data["checklist"] is stored


def test_old_package_without_snapshot_returns_null(client: TestClient, temp_output_dir: Path) -> None:
    pkg_dir = temp_output_dir / "packages" / "pkg-OLD"
    pkg_dir.mkdir()
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": "pkg-OLD", "intake_id": "OLD", "requisition_number": "OLD", "procurement_name": "Old",
        "status": "completed", "documents": [], "created_at": "2026-01-01T00:00:00",
    }))
    assert client.get("/api/packages/pkg-OLD").json()["checklist"] is None


def test_legacy_intake_is_migrated_before_generation(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    path = _write_intake(temp_output_dir)
    data = json.loads(path.read_text())
    del data["requirement_kind"]
    data["requirement_type"] = "Services"
    path.write_text(json.dumps(data))
    _priced_estimate(client)
    pkg = _generate(client)
    by = {e["key"]: e for e in pkg["checklist"]}
    assert by["requirements_document"]["source"] == "external"


def test_generate_request_no_longer_takes_include_sole_source(client: TestClient, temp_output_dir: Path, fake_filler) -> None:
    calls, _ = fake_filler
    _write_intake(temp_output_dir, is_sole_source=True)
    _priced_estimate(client)
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1", "include_sole_source": False})
    assert r.status_code == 200
    client.get(f"/api/packages/{r.json()['id']}")
    assert "fill_brand_sole_source" in calls   # the flag is ignored; the rule decides
