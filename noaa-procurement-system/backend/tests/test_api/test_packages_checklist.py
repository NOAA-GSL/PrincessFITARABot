"""The package records which checklist items applied and how generation went."""
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FillerSpy

SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}


# The estimate's line names no manufacturer, and generation reconciles sourcing
# with the estimate as it is.
NO_MANUFACTURER = "1 line names no manufacturer, so SAM was not checked for it."


def _write_intake(output_dir: Path, **fields: Any) -> Path:
    path = output_dir / "sessions" / "intake-PR-1.json"
    path.write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Rack servers", "contract_type": "FFP",
        "requirement_kind": "supply", "is_sole_source": False, "is_it_purchase": True,
        "delivery_schedule": "2026-07-01", "checklist_provided": {},
        "psc_code": "7025", "naics_code": "334111",
        "checked_agency_inventory": True, "checked_excess_property": True, **fields,
    }))
    return path


def _priced_estimate(client: TestClient) -> None:
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post("/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 2}).json()
    line_id = body["lines"][0]["id"]
    assert client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE).status_code == 200


def _generate(client: TestClient, status: str = "completed") -> dict:
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert r.status_code == 200, r.text
    pkg = client.get(f"/api/packages/{r.json()['id']}").json()
    assert pkg["status"] == status, pkg
    return pkg


def _by_key(pkg: dict) -> dict[str, dict]:
    return {e["key"]: e for e in pkg["checklist"]}


def _package_file(output_dir: Path, pkg: dict) -> Path:
    return output_dir / "packages" / pkg["id"] / "package.json"


def test_snapshot_marks_generated_and_not_applicable(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    by = _by_key(pkg)
    assert by["igce"]["status"] == "generated"
    assert by["igce"]["download_url"].endswith("fill_igce.pdf")
    assert by["requirements_document"]["status"] == "generated"
    assert by["section_508"]["status"] == "generated"
    assert by["sole_source"]["status"] == "not_applicable"
    assert by["eo_14222"]["status"] == "needed"
    assert pkg["validation_passed"] is True
    assert pkg["validation_issues"] == [] and pkg["validation_warnings"] == [NO_MANUFACTURER]


def test_generate_response_carries_the_snapshot(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    body = client.post("/api/packages/generate", json={"intake_id": "PR-1"}).json()
    assert body["status"] == "generating"
    by = _by_key(body)
    assert by["igce"]["status"] == "will_generate"
    assert by["sole_source"]["status"] == "not_applicable"
    assert by["eo_14222"]["status"] == "needed"
    assert body["price_basis"] == "independent_estimate"
    assert body["total_amount"] == 12200.0


def test_rules_decide_conditional_documents(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, is_sole_source=False, is_it_purchase=False)
    _priced_estimate(client)
    _generate(client)
    assert "fill_brand_sole_source" not in fake_filler.calls
    assert "fill_section_508" not in fake_filler.calls

    fake_filler.calls.clear()
    _write_intake(temp_output_dir, is_sole_source=True, is_it_purchase=True)
    _generate(client)
    assert "fill_brand_sole_source" in fake_filler.calls
    assert "fill_section_508" in fake_filler.calls


def test_unset_it_purchase_skips_section_508(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, is_it_purchase=None)
    _priced_estimate(client)
    pkg = _generate(client)
    assert _by_key(pkg)["section_508"]["status"] == "not_applicable"
    assert "fill_section_508" not in fake_filler.calls


def test_sole_source_document_is_generated(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, is_sole_source=True)
    _priced_estimate(client)
    pkg = _generate(client)
    sole_source = _by_key(pkg)["sole_source"]
    assert sole_source["status"] == "generated"
    assert sole_source["download_url"].endswith("fill_brand_sole_source.pdf")
    assert pkg["validation_passed"] is True


def test_missing_sole_source_is_an_issue(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    fake_filler.skip.add("fill_brand_sole_source")
    _write_intake(temp_output_dir, is_sole_source=True)
    _priced_estimate(client)
    pkg = _generate(client)
    assert _by_key(pkg)["sole_source"]["status"] == "missing"
    assert pkg["validation_issues"] == ["Sole source justification was not generated."]
    assert pkg["validation_passed"] is False


def test_missing_document_is_an_issue(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    fake_filler.skip.add("fill_fitara")
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    assert _by_key(pkg)["fitara"]["status"] == "missing"
    assert pkg["validation_passed"] is False
    assert pkg["validation_issues"] == ["FITARA was not generated."]


def test_generation_reports_sourcing_warnings(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, checked_agency_inventory=False)
    _priced_estimate(client)
    pkg = _generate(client)
    assert "Agency inventory has not been confirmed as checked (FAR 8.002)." in pkg["validation_warnings"]


def test_generation_reports_a_failed_sourcing_check(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    from app.estimates import store as estimate_store
    from app.models.sourcing import CheckResult, Sourcing, SourcingEntry
    from app.sourcing import sam, store

    _write_intake(temp_output_dir)
    _priced_estimate(client)
    line_id = estimate_store.load(temp_output_dir, "PR-1").lines[0].id
    now = "2026-10-18T00:00:00+00:00"
    entry = SourcingEntry(id=f"line-{line_id}", subject="line", line_id=line_id, item=["Rack server", "", ""],
                          checks={"sam_manufacturer": CheckResult(status="failed", note=sam.LIMIT_REACHED)})
    store.mutate(temp_output_dir, "PR-1", lambda _: Sourcing(
        intake_id="PR-1", entries=[entry], created_at=now, updated_at=now))
    pkg = _generate(client)
    assert pkg["validation_warnings"] == [f"A sourcing check failed: {sam.LIMIT_REACHED}"]


def test_corrupt_sourcing_file_does_not_fail_generation(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    from app.sourcing import store

    _write_intake(temp_output_dir)
    _priced_estimate(client)
    store._path(temp_output_dir, "PR-1").write_text("{not json")
    pkg = _generate(client)
    # Read as no stored results: the line is reconciled afresh.
    assert pkg["validation_warnings"] == [NO_MANUFACTURER]


def test_generation_reconciles_sourcing_with_the_estimate_as_it_is_now(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy
) -> None:
    from app.sourcing import store

    _write_intake(temp_output_dir)
    _priced_estimate(client)
    client.get("/api/intake/PR-1/sourcing")
    revision = store.load(temp_output_dir, "PR-1").revision
    body = client.post("/api/estimates/PR-1/lines", json={"description": "Rail kit", "quantity": 2}).json()
    line_id = body["lines"][-1]["id"]
    assert client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE).status_code == 200
    pkg = _generate(client)
    assert "2 lines name no manufacturer, so SAM was not checked for them." in pkg["validation_warnings"]
    assert store.load(temp_output_dir, "PR-1").revision == revision  # generation writes nothing


def test_a_sourcing_rules_error_does_not_fail_generation(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> list[str]:
        raise RuntimeError("rules broke")

    _write_intake(temp_output_dir)
    _priced_estimate(client)
    monkeypatch.setattr("app.sourcing.rules.warnings", boom)
    pkg = _generate(client)
    assert pkg["validation_warnings"] == []


def test_date_gap_is_a_warning(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, delivery_schedule=None)
    _priced_estimate(client)
    pkg = _generate(client)
    assert pkg["validation_warnings"] == ["No estimated delivery date; FITARA shows TBD.", NO_MANUFACTURER]
    assert pkg["validation_passed"] is True


def test_half_a_period_of_performance_is_a_warning(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, requirement_kind="service", delivery_schedule=None, base_year_start="2026-11-01")
    _priced_estimate(client)
    pkg = _generate(client)
    assert pkg["validation_warnings"] == ["Period of performance is incomplete."]
    assert pkg["validation_passed"] is True


def test_failed_generation_settles_the_checklist(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    def template_missing() -> None:
        raise RuntimeError("FITARA template missing")

    fake_filler.before["fill_fitara"] = template_missing
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client, status="failed")
    assert pkg["documents"] == []
    by = _by_key(pkg)
    # Generated items: none was recorded, including the ones filled before the failure.
    for key in ("requirements_document", "igce", "it_checklist", "fitara", "section_508"):
        assert by[key]["status"] == "missing", key
        assert by[key]["download_url"] is None, key
    assert by["eo_14222"]["status"] == "needed"
    assert by["other_procurement_information"]["status"] == "needed"
    assert by["sole_source"]["status"] == "not_applicable"
    assert pkg["validation_passed"] is None
    assert pkg["validation_issues"] == [] and pkg["validation_warnings"] == []


def test_checklist_is_finalized_from_the_intake_generation_ran_with(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy
) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)

    def another_request_rewrites_the_package() -> None:
        package_file = temp_output_dir / "packages" / "pkg-PR-1" / "package.json"
        data = json.loads(package_file.read_text())
        by = {e["key"]: e for e in data["checklist"]}
        by["sole_source"].update(applies=True, reason=None, status="will_generate")
        by["section_508"].update(applies=False, reason="Marked as not an IT purchase", status="not_applicable")
        package_file.write_text(json.dumps(data))

    fake_filler.before["fill_igce"] = another_request_rewrites_the_package
    pkg = _generate(client)
    by = _by_key(pkg)
    assert "fill_brand_sole_source" not in fake_filler.calls
    assert by["sole_source"]["status"] == "not_applicable"
    assert by["section_508"]["status"] == "generated"
    assert pkg["validation_issues"] == [] and pkg["validation_passed"] is True


def test_ticks_are_merged_on_read(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    assert _by_key(pkg)["eo_14222"]["status"] == "needed"
    r = client.patch("/api/intake/PR-1/checklist/eo_14222", json={"provided": True, "note": "Sent"})
    assert r.status_code == 200, r.text
    detail = client.get(f"/api/packages/{pkg['id']}").json()
    assert _by_key(detail)["eo_14222"]["status"] == "provided"
    listed = client.get("/api/packages").json()["packages"][0]
    assert _by_key(listed)["eo_14222"]["note"] == "Sent"


def test_snapshot_does_not_follow_later_intake_edits(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    r = client.put("/api/intake/PR-1", json={
        "is_sole_source": True, "is_it_purchase": False, "requirement_kind": "service",
    })
    assert r.status_code == 200, r.text
    # The preview for the intake has moved on; the package has not.
    preview = {e["key"]: e for e in client.get("/api/intake/PR-1/checklist").json()["entries"]}
    assert preview["sole_source"]["applies"] is True
    assert preview["section_508"]["applies"] is False
    assert preview["requirements_document"]["source"] == "external"

    detail = client.get(f"/api/packages/{pkg['id']}").json()
    assert detail["checklist"] == pkg["checklist"]
    by = _by_key(detail)
    assert by["sole_source"]["status"] == "not_applicable"
    assert by["section_508"]["status"] == "generated"
    assert by["requirements_document"]["source"] == "generated"
    assert by["requirements_document"]["status"] == "generated"
    assert client.get("/api/packages").json()["packages"][0]["checklist"] == pkg["checklist"]


def test_deleted_intake_leaves_the_snapshot_alone(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    assert client.delete("/api/intake/PR-1").status_code == 200
    r = client.get(f"/api/packages/{pkg['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["checklist"] == pkg["checklist"]
    assert client.get("/api/packages").json()["packages"][0]["checklist"] == pkg["checklist"]


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '"PR-1"'], ids=["not-json", "a-list", "a-string"])
def test_corrupt_intake_leaves_the_snapshot_alone(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, content: str
) -> None:
    path = _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    path.write_text(content)

    r = client.get(f"/api/packages/{pkg['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["checklist"] == pkg["checklist"]
    assert r.json()["total_amount"] == pkg["total_amount"]

    r = client.get("/api/packages")
    assert r.status_code == 200, r.text
    assert [p["id"] for p in r.json()["packages"]] == [pkg["id"]]
    assert r.json()["packages"][0]["checklist"] == pkg["checklist"]


def _unknown_status(checklist: list[dict]) -> Any:
    return [{**checklist[0], "status": "on_order"}, *checklist[1:]]


def _entry_not_a_dict(checklist: list[dict]) -> Any:
    return ["igce", *checklist[1:]]


@pytest.mark.parametrize("intake_present", [True, False], ids=["intake-present", "intake-deleted"])
@pytest.mark.parametrize("broken", [
    _unknown_status, _entry_not_a_dict, lambda _: "eight items", lambda _: 8, lambda _: "", lambda _: {},
], ids=["unknown-status", "entry-not-a-dict", "a-string", "a-number", "an-empty-string", "an-empty-object"])
def test_unreadable_snapshot_reads_as_no_checklist(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy,
    broken: Callable[[list[dict]], Any], intake_present: bool,
) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    package_file = _package_file(temp_output_dir, pkg)
    stored = json.loads(package_file.read_text())
    # A second package whose snapshot is fine.
    good_dir = temp_output_dir / "packages" / "pkg-GOOD"
    good_dir.mkdir()
    (good_dir / "package.json").write_text(json.dumps({**stored, "id": "pkg-GOOD"}))
    stored["checklist"] = broken(stored["checklist"])
    package_file.write_text(json.dumps(stored))
    if not intake_present:
        (temp_output_dir / "sessions" / "intake-PR-1.json").unlink()

    r = client.get(f"/api/packages/{pkg['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["checklist"] is None
    assert r.json()["status"] == "completed"

    r = client.get("/api/packages")
    assert r.status_code == 200, r.text
    listed = {p["id"]: p for p in r.json()["packages"]}
    assert listed[pkg["id"]]["checklist"] is None
    assert listed["pkg-GOOD"]["checklist"] == pkg["checklist"]


def test_old_package_without_snapshot_returns_null(client: TestClient, temp_output_dir: Path) -> None:
    pkg_dir = temp_output_dir / "packages" / "pkg-OLD"
    pkg_dir.mkdir()
    (pkg_dir / "package.json").write_text(json.dumps({
        "id": "pkg-OLD", "intake_id": "OLD", "requisition_number": "OLD", "procurement_name": "Old",
        "status": "completed", "documents": [], "created_at": "2026-01-01T00:00:00",
    }))
    assert client.get("/api/packages/pkg-OLD").json()["checklist"] is None


def test_legacy_intake_is_migrated_before_generation(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    path = _write_intake(temp_output_dir)
    data = json.loads(path.read_text())
    del data["requirement_kind"]
    data["requirement_type"] = "Services"
    path.write_text(json.dumps(data))
    _priced_estimate(client)
    pkg = _generate(client)
    assert _by_key(pkg)["requirements_document"]["source"] == "external"
    assert fake_filler.intake_data["requirement_kind"] == "service"
    assert "requirement_type" not in fake_filler.intake_data


def test_generate_request_no_longer_takes_include_sole_source(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, is_sole_source=True)
    _priced_estimate(client)
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1", "include_sole_source": False})
    assert r.status_code == 200
    assert "fill_brand_sole_source" in fake_filler.calls   # the flag is ignored; the rule decides


# --- purchase path -------------------------------------------------------------------------------


def test_micropurchase_generates_only_its_forms(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path
) -> None:
    _write_intake(temp_output_dir, purchase_path="micropurchase", is_it_purchase=False)
    _priced_estimate(client)
    pkg = _generate(client)
    assert sorted(fake_filler.calls) == [
        "create_package_summary", "fill_it_compliance_checklist", "fill_statement_of_need"]
    assert {d["name"] for d in pkg["documents"]} == {
        "Statement of Need", "Package Summary", "IT Compliance Checklist"}
    assert pkg["validation_issues"] == []


def test_it_micropurchase_adds_the_it_forms(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path
) -> None:
    _write_intake(temp_output_dir, purchase_path="micropurchase", is_it_purchase=True)
    _priced_estimate(client)
    _generate(client)
    assert sorted(fake_filler.calls) == [
        "create_package_summary", "fill_it_compliance_checklist", "fill_section_508", "fill_statement_of_need"]


def test_a_sole_source_micropurchase_generates_no_sole_source_form(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path
) -> None:
    _write_intake(temp_output_dir, purchase_path="micropurchase", is_it_purchase=False, is_sole_source=True)
    _priced_estimate(client)
    pkg = _generate(client)
    assert "fill_brand_sole_source" not in fake_filler.calls
    assert _by_key(pkg)["sole_source"]["status"] == "not_applicable"
    assert pkg["validation_issues"] == []


def test_package_records_the_path_it_was_generated_for(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path
) -> None:
    intake = _write_intake(temp_output_dir, purchase_path="micropurchase", is_it_purchase=False)
    _priced_estimate(client)
    pkg = _generate(client)
    record = _package_file(temp_output_dir, pkg)
    card_documents = {d["name"] for d in pkg["documents"]}
    assert json.loads(record.read_text())["purchase_path"] == "micropurchase"
    assert "IGCE" not in card_documents and "fill_igce" not in fake_filler.calls      # the set that path gives

    def set_path(**change: Any) -> None:
        data = json.loads(intake.read_text())
        data.pop("purchase_path")
        intake.write_text(json.dumps({**data, **change}))

    # Changing the intake afterwards does not relabel the package that already
    # exists, however it is read: its documents are still the card set.
    set_path(purchase_path="over_micropurchase")
    assert client.get(f"/api/packages/{pkg['id']}").status_code == 200
    assert client.get("/api/packages").status_code == 200
    stored = json.loads(record.read_text())
    assert stored["purchase_path"] == "micropurchase"
    assert {d["name"] for d in stored["documents"]} == card_documents

    # Generating again is a new decision: the record names the path of the
    # documents it now holds, not the one the earlier record carried.
    fake_filler.calls.clear()
    again = _generate(client)
    assert again["id"] == pkg["id"] and "fill_igce" in fake_filler.calls
    assert json.loads(record.read_text())["purchase_path"] == "over_micropurchase"

    # ...and with the path taken off the intake, none.
    set_path()
    _generate(client)
    stored = json.loads(record.read_text())
    assert "purchase_path" in stored and stored["purchase_path"] is None


def test_a_package_with_no_path_records_none(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    stored = json.loads(_package_file(temp_output_dir, pkg).read_text())
    assert "purchase_path" in stored and stored["purchase_path"] is None


@pytest.mark.parametrize("is_it", [False, True])
def test_a_card_package_never_has_a_fitara_checklist(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path, is_it: bool
) -> None:
    _write_intake(temp_output_dir, purchase_path="micropurchase", is_it_purchase=is_it)
    _priced_estimate(client)
    pkg = _generate(client)
    assert "fill_fitara" not in fake_filler.calls
    assert "FITARA Checklist" not in {d["name"] for d in pkg["documents"]}
    assert _by_key(pkg)["fitara"]["status"] == "not_applicable"


FULL_SET = [
    "create_package_summary", "fill_fitara", "fill_iaa_attachment_b", "fill_igce",
    "fill_it_compliance_checklist", "fill_section_508", "fill_statement_of_need",
]


def test_an_over_micropurchase_package_is_the_full_set(
    client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path
) -> None:
    _write_intake(temp_output_dir, purchase_path="over_micropurchase", is_it_purchase=True)
    _priced_estimate(client)
    _generate(client)
    assert "fill_fitara" in fake_filler.calls and "fill_igce" in fake_filler.calls
    assert sorted(fake_filler.calls) == FULL_SET


def test_a_package_with_no_path_is_the_full_set(client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy) -> None:
    _write_intake(temp_output_dir, is_it_purchase=True)
    _priced_estimate(client)
    _generate(client)
    assert sorted(fake_filler.calls) == FULL_SET


def test_a_word_document_handed_on_in_place_of_its_pdf_is_said_in_the_package_s_warnings(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without LibreOffice, or when its conversion fails, the form filler hands on the .docx: the package says so."""
    import zipfile

    import app.processors.form_filler as form_filler
    from app.api.routes.packages import word_in_place_of_pdf

    class WordOnly(form_filler.NOAAFormFiller):
        def fill_statement_of_need(self) -> Path:
            path = self.output_dir / "Statement_Of_Need-PR-1.docx"
            path.write_bytes(b"PK a Word file")
            return path

    monkeypatch.setattr(form_filler, "NOAAFormFiller", WordOnly)
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    pkg = _generate(client)
    said = "Statement of Need is in the package as a Word document (.docx) and not as a PDF: no PDF could be made of it."
    assert pkg["validation_warnings"] == [NO_MANUFACTURER, said]
    assert pkg["validation_passed"] is True and pkg["validation_issues"] == []
    assert [doc["filename"] for doc in pkg["documents"] if doc["name"] == "Statement of Need"] == [
        "Statement_Of_Need-PR-1.docx"]
    with zipfile.ZipFile(temp_output_dir / "packages" / pkg["id"] / f"{pkg['id']}.zip") as made:
        assert "Statement_Of_Need-PR-1.docx" in made.namelist()
    # Only of a Word file that stands for the document: not of a PDF, nor of a form that was not made.
    assert word_in_place_of_pdf(Path("out/IAA_Attachment_B-PR-1.pdf"), "IAA Attachment B") == []
    assert word_in_place_of_pdf(None, "IAA Attachment B") == []
    assert word_in_place_of_pdf(Path("out/IAA_Attachment_B-PR-1.DOCX"), "IAA Attachment B") == [
        "IAA Attachment B is in the package as a Word document (.docx) and not as a PDF: no PDF could be made of it."]


@pytest.mark.parametrize(("method", "name", "filename"), [
    ("fill_statement_of_need", "Statement of Need", "Statement_Of_Need-PR-1.docx"),
    ("fill_iaa_attachment_b", "IAA Attachment B", "IAA_Attachment_B-PR-1.docx"),
    ("fill_brand_sole_source", "Brand/Sole Source", "Brand_Or_Sole_Source-PR-1.docx"),
])
def test_each_word_based_document_handed_on_as_word_has_the_warning_under_its_own_name(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        method: str, name: str, filename: str) -> None:
    """The three documents that are filled in as Word files: each is said by its name, and only the one it is."""
    import app.processors.form_filler as form_filler
    fake = form_filler.NOAAFormFiller

    class OneInWord(fake):
        def __getattr__(self, asked: str) -> Any:
            fill = super().__getattr__(asked)
            if asked != method:
                return fill

            def in_word() -> Path:
                fill()
                path = self.output_dir / filename
                path.write_bytes(b"PK a Word file")
                return path
            return in_word

    monkeypatch.setattr(form_filler, "NOAAFormFiller", OneInWord)
    _write_intake(temp_output_dir, is_sole_source=True, vendor_name="Acme")
    _priced_estimate(client)
    pkg = _generate(client)
    assert method in fake_filler.calls
    said = f"{name} is in the package as a Word document (.docx) and not as a PDF: no PDF could be made of it."
    assert [warning for warning in pkg["validation_warnings"] if "Word document" in warning] == [said]
    assert [doc["filename"] for doc in pkg["documents"] if doc["name"] == name] == [filename]
