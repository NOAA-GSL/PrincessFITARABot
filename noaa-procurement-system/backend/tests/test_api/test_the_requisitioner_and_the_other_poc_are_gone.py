"""The Requisitioner and the Other POC are no longer team contacts, and a file that still holds them works.

They were printed on the NOAALink Worksheet alone, which is no longer made.
The settings need, show and save three contacts: the Task Manager, the ISSO
and the ITSO. A ``defaults.json`` written earlier may hold the other two, or
any contact the application does not read: it loads, and a save from the
Settings page leaves every such entry exactly as it is stored, whatever is
written in it. Nothing looks into one: not the rule for a contact, not the
step that adds a missing title, not the startup's search for placeholders.
"""
import json
import logging
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import defaults
from app.config import get_settings
from app.main import EXAMPLE_DEFAULTS_IN_USE, app
from app.models.defaults import Defaults

ROLES = {"task_manager", "isso", "itso"}
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
# As a file written while they were asked for may hold them. The second was never filled in,
# has no title and holds a note of the administrator's: nothing of it would pass as a contact.
REQUISITIONER = {"name": "Riley Requisitioner", "title": "Requisitioner", "phone": "303-555-0102",
                 "email": "riley.requisitioner@noaa.gov"}
OTHER_POC = {"_comment": "ask the front office", "name": "First Last", "phone": "XXX-XXX-XXXX", "email": "nobody"}


def _old_defaults(example_defaults: Path, **contacts: object) -> dict:
    """A deployment's file, filled in, that still holds the two contacts. Returns what was written."""
    settings = json.loads(example_defaults.read_text())
    settings["office"] = {"name": "NOAA Test Laboratory", "abbreviation": "TL", "line_office": "OAR",
                          "fisma_id": "NOAA9999"}
    people = {role: {"name": f"{role.title()} Person", "title": role, "phone": "303-555-0100",
                     "email": f"{role}@noaa.gov"} for role in ("task_manager", "isso", "itso")}
    settings["contacts"] = {"task_manager": people["task_manager"], "requisitioner": dict(REQUISITIONER),
                            "other_poc": dict(OTHER_POC), "isso": people["isso"], "itso": people["itso"], **contacts}
    settings["iaa_attachment_b"].update(
        poc_name="Dana Poc", poc_email="dana.poc@noaa.gov", ppa_title="Test PPA",
        statutory_requirement="A statute.", maintain_improve_operations="A paragraph.")
    example_defaults.write_text(json.dumps(settings, indent=2) + "\n")
    defaults.invalidate_cache()
    return settings


def _payload(client: TestClient) -> dict:
    """What the Settings page sends: what it was given, edited."""
    body = client.get("/api/defaults").json()
    body["office"]["name"] = "NOAA Renamed Laboratory"
    body["contacts"]["task_manager"]["phone"] = "303-555-0199"
    return body


def test_the_example_and_the_model_have_three_contacts(example_defaults: Path) -> None:
    held = json.loads(example_defaults.read_text())["contacts"]
    assert {key for key in held if not key.startswith("_")} == ROLES == set(defaults.CONTACT_ROLES)
    person = {"name": "A Person", "phone": "303-555-0100", "email": "a.person@noaa.gov"}
    rest = {"office": {"name": "Lab", "line_office": "OAR", "fisma_id": "NOAA0001"},
            "iaa_attachment_b": {"poc_name": "P", "poc_email": "p@noaa.gov", "ppa_title": "T", "fy25_carryover": "No",
                                 "bil_ira_funds": "No", "solicitation_procedures": "FAR PART 12",
                                 "protech_nmits": "No", "statutory_requirement": "S",
                                 "maintain_improve_operations": "M"},
            "itia": {"default_number": "ITIA-0-26-0001", "threshold_usd": 1}}
    assert set(Defaults(**rest, contacts=dict.fromkeys(ROLES, person)).contacts) == ROLES
    for role in ROLES:                                   # each of the three is still needed
        with pytest.raises(ValidationError, match=role):
            Defaults(**rest, contacts=dict.fromkeys(ROLES - {role}, person))
    # A contact the application does not read is not part of what is saved, so nothing is asked of it.
    taken = Defaults(**rest, contacts={**dict.fromkeys(ROLES, person), "requisitioner": OTHER_POC, "other_poc": 7})
    assert set(taken.contacts) == ROLES


def test_a_fresh_copy_of_the_example_shows_and_saves_three_contacts(client: TestClient, example_defaults: Path) -> None:
    assert set(client.get("/api/defaults").json()["contacts"]) == ROLES


def test_an_old_file_loads_and_shows_the_three_contacts_that_are_read(client: TestClient, example_defaults: Path) -> None:
    written = _old_defaults(example_defaults)
    before = example_defaults.read_text()
    got = client.get("/api/defaults")
    assert got.status_code == 200 and set(got.json()["contacts"]) == ROLES
    assert got.json()["contacts"]["task_manager"] == written["contacts"]["task_manager"]
    assert example_defaults.read_text() == before        # reading it changed nothing on disk: no title was added
    assert defaults.contacts()["task_manager"]["name"] == "Task_Manager Person"


@pytest.mark.parametrize("sent_by_an_old_page", [False, True])
def test_a_save_leaves_the_contacts_it_does_not_show_exactly_as_stored(
        client: TestClient, example_defaults: Path, sent_by_an_old_page: bool) -> None:
    _old_defaults(example_defaults, backup={"name": "Someone the administrator added"}, note="a word")
    stored = json.loads(example_defaults.read_text())
    payload = _payload(client)
    if sent_by_an_old_page:
        # A page loaded before the change sends the two with the rest; what it sends for them is not taken.
        payload["contacts"]["requisitioner"] = {"name": "Typed Over", "phone": "303-555-0177", "email": "t@noaa.gov"}
        payload["contacts"]["other_poc"] = {"name": "", "phone": "none", "email": "none"}
    saved = client.put("/api/defaults", json=payload)
    assert saved.status_code == 200, saved.text
    assert set(saved.json()["contacts"]) == ROLES
    on_disk = json.loads(example_defaults.read_text())
    for key in ("requisitioner", "other_poc", "backup", "note"):
        assert on_disk["contacts"][key] == stored["contacts"][key]
    assert on_disk["contacts"]["requisitioner"] == REQUISITIONER and on_disk["contacts"]["other_poc"] == OTHER_POC
    assert list(on_disk["contacts"]) == list(stored["contacts"])          # and in the order they were written
    # What was edited is saved, and is what is read from then on.
    assert on_disk["office"]["name"] == "NOAA Renamed Laboratory"
    assert on_disk["contacts"]["task_manager"]["phone"] == "303-555-0199"
    assert on_disk["contacts"]["isso"] == stored["contacts"]["isso"]
    again = client.get("/api/defaults").json()
    assert set(again["contacts"]) == ROLES and again["contacts"]["task_manager"]["phone"] == "303-555-0199"
    assert client.put("/api/defaults", json=again).status_code == 200     # and it can be saved again
    # An edit to either officer reaches the file too: what is stored for them does not win over what is sent.
    again["contacts"]["isso"]["phone"], again["contacts"]["itso"]["name"] = "303-555-0155", "Renamed Officer"
    assert client.put("/api/defaults", json=again).status_code == 200
    officers = json.loads(example_defaults.read_text())["contacts"]
    assert (officers["isso"]["phone"], officers["itso"]["name"]) == ("303-555-0155", "Renamed Officer")


def test_a_save_still_refuses_a_fault_in_a_contact_that_is_read(client: TestClient, example_defaults: Path) -> None:
    _old_defaults(example_defaults)
    before = example_defaults.read_bytes()
    for role in sorted(ROLES):
        payload = _payload(client)
        payload["contacts"][role]["phone"] = "5550100"
        assert client.put("/api/defaults", json=payload).status_code == 422
        payload = _payload(client)
        del payload["contacts"][role]
        assert client.put("/api/defaults", json=payload).status_code == 422
    assert example_defaults.read_bytes() == before


def test_a_missing_title_is_added_to_the_contacts_that_are_read_and_to_no_other(example_defaults: Path) -> None:
    settings = _old_defaults(example_defaults)
    for person in settings["contacts"].values():
        person.pop("title", None)
    example_defaults.write_text(json.dumps(settings))
    defaults.invalidate_cache()
    loaded = defaults.load_defaults()
    on_disk = json.loads(example_defaults.read_text())
    for held in (loaded, on_disk):
        assert all(held["contacts"][role]["title"] == "" for role in ROLES)
        assert held["contacts"]["requisitioner"] == {k: v for k, v in REQUISITIONER.items() if k != "title"}
        assert held["contacts"]["other_poc"] == OTHER_POC


def test_a_placeholder_left_in_a_contact_that_is_not_read_is_not_warned_about(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    _old_defaults(example_defaults)                      # the Other POC holds "First Last" and "XXX-XXX-XXXX"
    assert not defaults.holds_example_placeholders()
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert EXAMPLE_DEFAULTS_IN_USE not in caplog.text
    assert not [r for r in caplog.records if r.name == "app.defaults" and r.levelno >= logging.WARNING]
    # In one that is read, it still is.
    _old_defaults(example_defaults, itso={"name": "First Last", "title": "ITSO", "phone": "303-555-0100",
                                          "email": "itso@noaa.gov"})
    assert defaults.holds_example_placeholders()


def test_an_old_file_starts_an_intake_with_the_task_manager_and_gets_a_package(
        client: TestClient, temp_output_dir: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the real forms. No record holds either contact: an intake takes the Task Manager alone."""
    monkeypatch.setattr(get_settings(), "TEMPLATES_DIR", str(TEMPLATES))
    _old_defaults(example_defaults)
    made = client.post("/api/intake", json={"requisition_number": "PR-1", "procurement_name": "Rack servers"})
    assert made.status_code in (200, 201), made.text
    data = made.json()["data"]
    assert (data["contact_name"], data["contact_phone"], data["contact_email"]) == (
        "Task_Manager Person", "303-555-0100", "task_manager@noaa.gov")
    stored = (temp_output_dir / "sessions" / "intake-PR-1.json").read_text()
    assert "Requisitioner" not in stored and "other_poc" not in stored and "requisitioner" not in stored
    assert client.put("/api/intake/PR-1", json={
        "is_it_purchase": True, "delivery_schedule": "2026-07-01", "psc_code": "7025", "naics_code": "334111",
        "checked_agency_inventory": True, "checked_excess_property": True}).status_code == 200
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post("/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 2}).json()
    assert client.post(f"/api/estimates/PR-1/lines/{body['lines'][0]['id']}/sources", json=SOURCE).status_code == 200
    r = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert r.status_code == 200, r.text
    pkg = client.get(f"/api/packages/{r.json()['id']}").json()
    assert pkg["status"] == "completed" and pkg["validation_issues"] == [], pkg
    assert {"IGCE", "Statement of Need", "IAA Attachment B", "Section 508", "FITARA Checklist",
            "IT Compliance Checklist", "Package Summary"} <= {doc["name"] for doc in pkg["documents"]}
    folder = temp_output_dir / "packages" / pkg["id"]
    with zipfile.ZipFile(folder / f"{pkg['id']}.zip") as zf:
        assert zf.namelist()
    assert "Riley" not in (folder / "PACKAGE_SUMMARY.md").read_text()
