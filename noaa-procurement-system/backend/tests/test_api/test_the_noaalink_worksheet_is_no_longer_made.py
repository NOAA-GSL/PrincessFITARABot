"""The NOAALink Worksheet is no longer made, on any path, and nothing written when it was is broken by that.

No package holds it, whether the intake has no purchase path (the wizard and
QuickStart), the path of a larger purchase, or the purchase card's. What is on
disk from before is still read: an intake that holds ``noaalink_categories``,
a ``defaults.json`` whose form set names the worksheet, and a package that
holds the worksheet's PDF, which is listed and served as stored until the
package is generated again, and is then gone with the rest of what the new
generation did not make.
"""
import json
import logging
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import defaults
from app.config import get_settings
from app.main import app
from app.processors.form_filler import NOAAFormFiller
from tests.conftest import FillerSpy

SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
SECRET = "s3cret-test-token-0123456789-abcdefgh"
TOKEN = {"X-Service-Token": SECRET}
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
# The form set a deployment may have written for larger purchases while the worksheet was still made.
OLD_SET = {"always": ["IGCE", "Statement of Need", "NOAALink", "Package Summary"], "it": ["Section 508", "NOAALink"]}
WORKSHEET = "NOAALink_Worksheet-PR-1.pdf"


def _write_intake(output_dir: Path, **fields: object) -> None:
    (output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Rack servers", "contract_type": "FFP",
        "requirement_kind": "supply", "is_sole_source": False, "is_it_purchase": True,
        "delivery_schedule": "2026-07-01", "checklist_provided": {},
        "psc_code": "7025", "naics_code": "334111",
        "checked_agency_inventory": True, "checked_excess_property": True, **fields,
    }))


def _priced_estimate(client: TestClient, ref: str = "PR-1") -> None:
    client.post(f"/api/estimates/{ref}/seed", json={})
    body = client.post(f"/api/estimates/{ref}/lines", json={"description": "Rack server", "quantity": 2}).json()
    assert client.post(f"/api/estimates/{ref}/lines/{body['lines'][0]['id']}/sources", json=SOURCE).status_code == 200


def _generate(client: TestClient) -> dict:
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert r.status_code == 200, r.text
    pkg = client.get(f"/api/packages/{r.json()['id']}").json()
    assert pkg["status"] == "completed", pkg
    return pkg


def _names_the_worksheet(text: object) -> bool:
    return "noaalink" in json.dumps(text).lower()


def test_the_form_filler_has_no_worksheet_and_no_template_for_one() -> None:
    assert not [name for name in dir(NOAAFormFiller) if "noaalink" in name.lower()]
    assert not [path.name for path in TEMPLATES.iterdir() if "noaalink" in path.name.lower()]
    assert "NOAALink" not in defaults.DOCUMENT_NAMES


@pytest.mark.parametrize("path", [None, "over_micropurchase", "micropurchase"])
def test_no_package_holds_the_worksheet_whatever_the_purchase_path(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path,
        path: str | None) -> None:
    _write_intake(temp_output_dir, purchase_path=path)
    _priced_estimate(client)
    pkg = _generate(client)
    assert not [call for call in fake_filler.calls if "noaalink" in call]
    assert pkg["documents"] and pkg["validation_issues"] == []
    assert not _names_the_worksheet(pkg["documents"]) and not _names_the_worksheet(pkg["checklist"])


def test_a_stored_intake_that_holds_noaalink_categories_loads_is_saved_and_gets_a_package_without_the_worksheet(
        client: TestClient, temp_output_dir: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the real forms: the key is one the intake no longer has, and is passed over wherever it is met."""
    monkeypatch.setattr(get_settings(), "TEMPLATES_DIR", str(TEMPLATES))
    _write_intake(temp_output_dir, noaalink_categories=["Software", "SMS"], product_description="Backup software")
    read = client.get("/api/intake/PR-1")
    assert read.status_code == 200 and "noaalink_categories" not in read.json()["data"]
    assert client.get("/api/intake").status_code == 200
    # A page loaded before the change still sends the key with what it saves.
    saved = client.put("/api/intake/PR-1", json={"procurement_name": "Rack servers", "noaalink_categories": ["Hardware"]})
    assert saved.status_code == 200 and "noaalink_categories" not in saved.json()["data"]
    _priced_estimate(client)
    pkg = _generate(client)
    assert pkg["validation_issues"] == []
    names = {doc["name"] for doc in pkg["documents"]}
    assert {"IGCE", "Statement of Need", "IAA Attachment B", "Section 508", "FITARA Checklist",
            "IT Compliance Checklist", "Package Summary"} <= names and not _names_the_worksheet(pkg["documents"])
    folder = temp_output_dir / "packages" / pkg["id"]
    assert not [entry.name for entry in folder.iterdir() if "noaalink" in entry.name.lower()]
    with zipfile.ZipFile(folder / f"{pkg['id']}.zip") as zf:
        assert zf.namelist() and not _names_the_worksheet(zf.namelist())
    assert "noaalink" not in (folder / "PACKAGE_SUMMARY.md").read_text().lower()


# ── a defaults.json written while the worksheet was made ────────────────────

def _old_defaults(example_defaults: Path) -> str:
    settings = json.loads(example_defaults.read_text())
    # A deployment's file is filled in: values the Settings page would accept, in place of the example's.
    settings["office"] = {"name": "NOAA Test Laboratory", "abbreviation": "TL", "line_office": "OAR",
                          "fisma_id": "NOAA9999"}
    for role, person in settings["contacts"].items():
        if isinstance(person, dict):
            person.update(name=f"{role.title()} Person", phone="303-555-0100", email=f"{role}@noaa.gov")
    settings["iaa_attachment_b"].update(poc_name="Dana Poc", poc_email="dana.poc@noaa.gov")
    settings["forms_by_path"]["over_micropurchase"] = OLD_SET
    settings["contacts"]["_comment"] = "Pre-filled into the NOAALink Worksheet."
    example_defaults.write_text(json.dumps(settings, indent=2) + "\n")
    defaults.invalidate_cache()
    return example_defaults.read_text()


def _defaults_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "app.defaults" and r.levelno == logging.WARNING]


def test_a_form_set_that_names_the_worksheet_is_used_without_it_and_said_once(
        example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    written = _old_defaults(example_defaults)
    with caplog.at_level(logging.DEBUG):
        first, again = defaults.forms_by_path(), defaults.forms_by_path()
    assert first == again and first["over_micropurchase"] == {
        "always": ["IGCE", "Statement of Need", "Package Summary"], "it": ["Section 508"]}
    warned = _defaults_warnings(caplog)
    assert len(warned) == 1 and "forms_by_path" in warned[0] and "'over_micropurchase'" in warned[0]
    # The setting is named, and nothing that is written in it.
    assert "noaalink" not in caplog.text.lower() and "IGCE" not in caplog.text
    assert example_defaults.read_text() == written                      # reading it changed nothing on disk


def test_the_application_starts_with_such_a_file_and_says_so_once_at_startup(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    written = _old_defaults(example_defaults)
    with caplog.at_level(logging.DEBUG), TestClient(app) as started:
        said_at_startup = len(_defaults_warnings(caplog))
        assert started.get("/api/health").status_code == 200
        shown = started.get("/api/defaults")
        assert shown.status_code == 200
        # Saved from the Settings page as it was shown: accepted, and the form set is kept as it was written.
        assert started.put("/api/defaults", json=shown.json()).status_code == 200
    assert said_at_startup == 1
    assert json.loads(example_defaults.read_text())["forms_by_path"] == json.loads(written)["forms_by_path"]


@pytest.mark.parametrize(("path", "falls_back_to"), [
    ("over_micropurchase", "that path gets the full package"),
    ("micropurchase", "the built-in set for that path is used"),
])
@pytest.mark.parametrize("entry", [
    {"always": ["NOAALink"]},
    {"always": ["NOAALink", "NOAALink"], "it": ["Section 508", "NOAALink"]},
    {"_comment": "the worksheet alone", "always": ["NOAALink"], "it": []},
])
def test_a_form_set_with_nothing_left_in_always_once_the_worksheet_is_out_is_ignored_like_a_faulty_one(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path,
        caplog: pytest.LogCaptureFixture, path: str, falls_back_to: str, entry: dict) -> None:
    """Used without the name it would ask for no document on every request: a package of nothing, which passes."""
    settings = json.loads(_old_defaults(example_defaults))
    settings["forms_by_path"] = {path: entry}
    example_defaults.write_text(json.dumps(settings))
    defaults.invalidate_cache()
    with caplog.at_level(logging.DEBUG):
        first, again = defaults.forms_by_path(), defaults.forms_by_path()
    builtin = {"always": ["Statement of Need", "Package Summary", "IT Compliance Checklist"], "it": ["Section 508"]}
    assert first == again == {"micropurchase": builtin}                   # the path keeps what it has without the entry
    warned = _defaults_warnings(caplog)
    assert len(warned) == 1 and f"forms_by_path entry {path!r} is ignored" in warned[0]
    assert "no document is left in 'always'" in warned[0] and warned[0].endswith(falls_back_to)
    assert "noaalink" not in caplog.text.lower() and "the worksheet alone" not in caplog.text
    _write_intake(temp_output_dir, purchase_path=path)
    _priced_estimate(client)
    pkg = _generate(client)
    assert pkg["documents"] and pkg["validation_issues"] == []
    made = set(fake_filler.calls)
    assert {"fill_statement_of_need", "create_package_summary"} <= made and not _names_the_worksheet(pkg["documents"])
    assert ("fill_igce" in made) is (path == "over_micropurchase")       # the full package there; the card's set here


def test_a_form_set_that_was_written_with_an_empty_always_is_used_as_written(
        example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Only a list emptied by a retired name is the fault: what an administrator wrote empty is theirs to write."""
    settings = json.loads(_old_defaults(example_defaults))
    settings["forms_by_path"] = {"over_micropurchase": {"always": [], "it": ["Section 508"]}}
    example_defaults.write_text(json.dumps(settings))
    defaults.invalidate_cache()
    with caplog.at_level(logging.DEBUG):
        assert defaults.forms_by_path()["over_micropurchase"] == {"always": [], "it": ["Section 508"]}
    assert _defaults_warnings(caplog) == []


def test_an_always_written_empty_is_used_as_written_when_the_worksheet_is_taken_out_of_its_it_list(
        example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The administrator wrote no document for every request: that is not a list the worksheet's going emptied."""
    settings = json.loads(_old_defaults(example_defaults))
    settings["forms_by_path"] = {"over_micropurchase": {"always": [], "it": ["NOAALink", "Section 508"]}}
    example_defaults.write_text(json.dumps(settings))
    defaults.invalidate_cache()
    with caplog.at_level(logging.DEBUG):
        assert defaults.forms_by_path()["over_micropurchase"] == {"always": [], "it": ["Section 508"]}
    assert "no document is left" not in caplog.text


@pytest.mark.parametrize("is_it", [True, False])
def test_a_package_on_a_path_whose_set_names_the_worksheet_is_complete_without_it(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path, is_it: bool) -> None:
    _old_defaults(example_defaults)
    _write_intake(temp_output_dir, purchase_path="over_micropurchase", is_it_purchase=is_it)
    _priced_estimate(client)
    pkg = _generate(client)
    wanted = ["create_package_summary", "fill_igce", "fill_statement_of_need"] + (["fill_section_508"] if is_it else [])
    assert sorted(fake_filler.calls) == sorted(wanted)
    assert pkg["validation_passed"] is True and pkg["validation_issues"] == []
    assert not _names_the_worksheet(pkg["documents"])


# ── a package made while the worksheet was ──────────────────────────────────

def _as_made_before(output_dir: Path, pkg: dict) -> bytes:
    """Put the worksheet into a finished package as an earlier version left it: the file, its record, the ZIP."""
    folder = output_dir / "packages" / pkg["id"]
    content = b"%PDF-1.4 the worksheet as it was made"
    (folder / WORKSHEET).write_bytes(content)
    record = json.loads((folder / "package.json").read_text())
    record["documents"].append({
        "name": "NOAALink", "filename": WORKSHEET, "file_type": "pdf", "file_size": len(content),
        "download_url": f"/api/files/packages/{pkg['id']}/{WORKSHEET}", "generated_at": record["completed_at"]})
    (folder / "package.json").write_text(json.dumps(record))
    with zipfile.ZipFile(folder / f"{pkg['id']}.zip", "a") as zf:
        zf.write(folder / WORKSHEET, WORKSHEET)
    return content


def _zip_names(client: TestClient, pkg: dict) -> list[str]:
    got = client.get(f"/api/packages/{pkg['id']}/download")
    assert got.status_code == 200
    target = Path(get_settings().OUTPUT_DIR) / "downloaded.zip"
    target.write_bytes(got.content)
    with zipfile.ZipFile(target) as zf:
        return zf.namelist()


def test_a_package_that_holds_the_worksheet_is_served_as_stored_until_it_is_generated_again(
        client: TestClient, temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path) -> None:
    _write_intake(temp_output_dir)
    _priced_estimate(client)
    made = _generate(client)
    content = _as_made_before(temp_output_dir, made)
    folder = temp_output_dir / "packages" / made["id"]

    # As stored: listed, downloadable on its own and in the ZIP.
    stored = client.get(f"/api/packages/{made['id']}").json()
    listed = [doc for doc in stored["documents"] if doc["name"] == "NOAALink"]
    assert stored["status"] == "completed" and len(listed) == 1
    assert client.get(listed[0]["download_url"]).content == content
    assert any(p["id"] == made["id"] for p in client.get("/api/packages").json()["packages"])
    assert WORKSHEET in _zip_names(client, made)

    # Generated again: the new package has no worksheet, and the earlier file does not stay in its folder.
    again = _generate(client)
    assert again["id"] == made["id"] and not _names_the_worksheet(again["documents"])
    assert not (folder / WORKSHEET).exists()
    assert not [entry.name for entry in folder.iterdir() if "noaalink" in entry.name.lower()]
    assert client.get(listed[0]["download_url"]).status_code == 404
    assert not _names_the_worksheet(_zip_names(client, made))


def test_the_workflow_app_is_listed_the_worksheet_of_an_earlier_package_and_none_once_it_is_made_again(
        temp_output_dir: Path, fake_filler: FillerSpy, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The service API lists a package's final documents by name; the workflow app copies whatever is listed."""
    s = get_settings()
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    monkeypatch.setattr(s, "RETURN_URL_PREFIX", "https://workflow.example.gov/")
    ref = "PROC-2026-0009"
    with TestClient(app) as live:
        assert live.post("/api/service/intakes", headers=TOKEN, json={
            "external_ref": ref, "owner_email": "pat.lee@noaa.gov", "procurement_name": "Storage array",
            "is_it_purchase": True, "purchase_path": "over_micropurchase", "estimated_value": "90000",
            "return_url": "https://workflow.example.gov/procurement/9"}).status_code == 200
        _priced_estimate(live, ref)
        r = live.post("/api/packages/generate", json={"intake_id": ref})
        assert r.status_code == 200, r.text
        first = live.get(f"/api/service/intakes/{ref}", headers=TOKEN).json()["package"]
        assert first["ready"] is True and first["documents"] and not _names_the_worksheet(first["documents"])
        assert not [call for call in fake_filler.calls if "noaalink" in call]

        # The same package as an earlier version would have left it.
        folder = temp_output_dir / "packages" / first["id"]
        content = b"%PDF-1.4 the worksheet as it was made"
        (folder / f"NOAALink_Worksheet-{ref}.pdf").write_bytes(content)
        record = json.loads((folder / "package.json").read_text())
        record["documents"].append({
            "name": "NOAALink", "filename": f"NOAALink_Worksheet-{ref}.pdf", "file_type": "pdf",
            "file_size": len(content), "generated_at": record["completed_at"],
            "download_url": f"/api/files/packages/{first['id']}/NOAALink_Worksheet-{ref}.pdf"})
        (folder / "package.json").write_text(json.dumps(record))
        stored = live.get(f"/api/service/intakes/{ref}", headers=TOKEN).json()["package"]
        assert [doc["filename"] for doc in stored["documents"] if doc["name"] == "NOAALink"] == [
            f"NOAALink_Worksheet-{ref}.pdf"]
        served = live.get(f"/api/service/intakes/{ref}/documents/NOAALink_Worksheet-{ref}.pdf", headers=TOKEN)
        assert served.status_code == 200 and served.content == content

        assert live.post("/api/packages/generate", json={"intake_id": ref}).status_code == 200
        again = live.get(f"/api/service/intakes/{ref}", headers=TOKEN).json()["package"]
        assert again["ready"] is True and again["documents"] and not _names_the_worksheet(again["documents"])
        gone = live.get(f"/api/service/intakes/{ref}/documents/NOAALink_Worksheet-{ref}.pdf", headers=TOKEN)
        assert gone.status_code == 404


def test_the_example_settings_do_not_name_the_worksheet() -> None:
    example = Path(__file__).resolve().parents[4] / "defaults.example.json"
    assert "worksheet" not in example.read_text().lower()
    names = [name for entry in json.loads(example.read_text())["forms_by_path"].values() if isinstance(entry, dict)
             for key in ("always", "it") for name in entry.get(key, [])]
    assert names and set(names) <= defaults.DOCUMENT_NAMES

