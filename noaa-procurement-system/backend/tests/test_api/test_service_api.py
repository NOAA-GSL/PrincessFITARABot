"""The workflow app's private API: create an intake for a request, read its package, fetch documents."""
import hashlib
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.estimates import store as estimate_store
from tests import faults

# Long enough to count: a token setting under 32 characters switches the API off.
SECRET = "s3cret-test-token-0123456789-abcdefgh"
TOKEN = {"X-Service-Token": SECRET}
NEW = {"external_ref": "PROC-2026-0001", "owner_email": "Ann@noaa.gov", "procurement_name": "Laptops",
       "is_it_purchase": True, "purchase_path": "micropurchase", "estimated_value": "4200.00",
       "return_url": "https://workflow.example.gov/procurement/1"}
SECRET_FILE = b"not for the workflow app"


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch, example_defaults: Path) -> None:
    """The service API switched on. Creating an intake reads the defaults, so the example file stands in."""
    s = get_settings()
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    monkeypatch.setattr(s, "RETURN_URL_PREFIX", "https://workflow.example.gov/")


def _package(output_dir: Path, status: str = "completed", **changes: object) -> Path:
    """A package as generation leaves it for NEW's owner: stamped with that owner (``owner_email=...`` for none)."""
    pkg = output_dir / "packages" / "pkg-PROC-2026-0001"
    pkg.mkdir(parents=True)
    (pkg / "son.pdf").write_bytes(b"%PDF-1.4 statement")
    (pkg / "son.docx").write_bytes(b"docx")
    docs = [
        {"name": "Statement of Need", "filename": "son.pdf", "file_type": "pdf", "file_size": 18,
         "download_url": "/api/files/packages/pkg-PROC-2026-0001/son.pdf", "generated_at": "2026-12-01T00:00:00"},
        {"name": "Statement of Need (Word)", "filename": "son.docx", "file_type": "docx", "file_size": 4,
         "download_url": "/api/files/packages/pkg-PROC-2026-0001/son.docx", "generated_at": "2026-12-01T00:00:00"},
    ]
    record = {
        "id": "pkg-PROC-2026-0001", "intake_id": "PROC-2026-0001", "requisition_number": "PROC-2026-0001",
        "procurement_name": "Laptops", "status": status, "documents": docs, "created_at": "2026-12-01T00:00:00",
        "purchase_path": "micropurchase", "total_amount": 4200.0, "validation_issues": [],
        "owner_email": "ann@noaa.gov",
        "validation_warnings": ["No estimated delivery date; FITARA shows TBD."], **changes}
    (pkg / "package.json").write_text(json.dumps({k: v for k, v in record.items() if v is not ...}))
    return pkg


def _doc(filename: str, download_url: str, name: str = "Planted") -> dict:
    return {"name": name, "filename": filename, "file_type": "pdf", "file_size": 1, "download_url": download_url,
            "generated_at": "2026-12-01T00:00:00"}


# ── switched off, and the token ─────────────────────────────────────────────

def test_the_api_does_not_exist_without_a_token_setting(client: TestClient) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 404
    assert client.post("/api/service/intakes", content=b"{not json", headers=TOKEN).status_code == 404
    assert client.post("/api/service/intakes", json={}, headers=TOKEN).status_code == 404
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).status_code == 404
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 404


def test_an_empty_token_setting_is_off_and_an_empty_token_does_not_match_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", "")
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": ""}).status_code == 404
    assert client.post("/api/service/intakes", json=NEW).status_code == 404


def test_wrong_or_missing_token_is_401(client: TestClient, on: None, temp_output_dir: Path) -> None:
    assert client.post("/api/service/intakes", json=NEW).status_code == 401
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": "nope"}).status_code == 401
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": SECRET + " x"}).status_code == 401
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": SECRET.upper()}).status_code == 401
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": SECRET.replace("e", "é").encode()}).status_code == 401
    assert client.get("/api/service/intakes/PROC-2026-0001", headers={"X-Service-Token": ""}).status_code == 401
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf").status_code == 401
    assert not list((temp_output_dir / "sessions").iterdir())


def test_the_token_is_checked_before_the_body_is_read(client: TestClient, on: None) -> None:
    assert client.post("/api/service/intakes", content=b"{not json").status_code == 401
    assert client.post("/api/service/intakes", json={"external_ref": "../x"}).status_code == 401
    assert client.get("/api/service/intakes/..%2Fx", headers={"X-Service-Token": "nope"}).status_code == 401


def test_the_token_in_another_place_does_not_count(client: TestClient, on: None) -> None:
    assert client.post(f"/api/service/intakes?x_service_token={SECRET}", json=NEW).status_code == 401
    assert client.post("/api/service/intakes", json=NEW, headers={"Authorization": f"Bearer {SECRET}"}).status_code == 401


def test_the_api_is_not_listed_in_the_published_schema(client: TestClient, on: None) -> None:
    assert not [p for p in client.get("/api/openapi.json").json()["paths"] if "service" in p]


def test_nothing_about_a_call_is_logged(client: TestClient, on: None, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        client.post("/api/service/intakes", json=NEW, headers=TOKEN)
        client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": "wrong-token-value"})
        client.post("/api/service/intakes", json={**NEW, "owner_email": "nobody"}, headers=TOKEN)
        client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    logged = caplog.text.lower()
    for private in (SECRET, "s3cret", "wrong-token-value", "ann@noaa.gov", "laptops", "workflow.example.gov"):
        assert private not in logged


# ── creating and reading ────────────────────────────────────────────────────

def test_create_then_read(client: TestClient, on: None, temp_output_dir: Path) -> None:
    r = client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    assert r.status_code == 200
    assert r.json() == {"id": "PROC-2026-0001", "created": True, "wizard_path": "/new/PROC-2026-0001"}
    stored = json.loads((temp_output_dir / "sessions" / "intake-PROC-2026-0001.json").read_text())
    assert stored["owner_email"] == "ann@noaa.gov" and stored["requisition_number"] == "PROC-2026-0001"
    assert stored["is_it_purchase"] is True and stored["purchase_path"] == "micropurchase"
    assert stored["estimated_value"] == "4200.00" and stored["return_url"] == NEW["return_url"]
    assert stored["procurement_name"] == "Laptops" and stored["id"] == "PROC-2026-0001"
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()
    assert got == {"id": "PROC-2026-0001", "status": "draft", "purchase_path": "micropurchase", "package": None}


def test_the_new_intake_is_the_owners_in_the_wizard(
    client: TestClient, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    mine = client.get("/api/intake/PROC-2026-0001", headers={"X-User": "ann@noaa.gov"})
    assert mine.status_code == 200 and mine.json()["data"]["return_url"] == NEW["return_url"]
    assert client.get("/api/intake/PROC-2026-0001", headers={"X-User": "bob@noaa.gov"}).status_code == 404


def test_the_service_api_needs_no_sign_in_header(
    client: TestClient, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).status_code == 200
    # ...and a signed-in person without the token gets nothing from it
    assert client.get("/api/service/intakes/PROC-2026-0001", headers={"X-User": "ann@noaa.gov"}).status_code == 401


def test_what_the_workflow_app_really_sends_is_accepted(client: TestClient, on: None, temp_output_dir: Path) -> None:
    """The IT answer is always true or false; the estimate is as typed, or null; the link may be null."""
    body = {"external_ref": "PROC-2026-0007", "owner_email": "pat.lee@noaa.gov",
            "procurement_name": "A label printer for the mail room " + "x" * 221,     # the app cuts a title at 255
            "is_it_purchase": False, "purchase_path": "micropurchase", "estimated_value": None, "return_url": None}
    assert len(body["procurement_name"]) == 255
    r = client.post("/api/service/intakes", json=body, headers=TOKEN)
    assert r.status_code == 200 and r.json()["wizard_path"] == "/new/PROC-2026-0007"
    stored = json.loads((temp_output_dir / "sessions" / "intake-PROC-2026-0007.json").read_text())
    assert stored["is_it_purchase"] is False and stored["estimated_value"] is None and stored["return_url"] is None
    assert stored["procurement_name"] == body["procurement_name"]


@pytest.mark.parametrize(("typed", "kept"), [("$4,200", "$4,200"), (" 420 ", "420"), ("", None), (420, "420"),
                                             (420.5, "420.5")])
def test_the_estimate_is_kept_as_typed(client: TestClient, on: None, temp_output_dir: Path,
                                       typed: object, kept: str | None) -> None:
    assert client.post("/api/service/intakes", json={**NEW, "estimated_value": typed}, headers=TOKEN).status_code == 200
    stored = json.loads((temp_output_dir / "sessions" / "intake-PROC-2026-0001.json").read_text())
    assert stored["estimated_value"] == kept


def test_create_again_keeps_the_work_and_updates_path_and_link(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    path = temp_output_dir / "sessions" / "intake-PROC-2026-0001.json"
    data = json.loads(path.read_text())
    data["purpose"] = "Typed by the requestor"
    path.write_text(json.dumps(data))
    # The same owner, written differently: still the same person.
    again = {**NEW, "procurement_name": "Changed", "owner_email": " ANN@noaa.gov ",
             "purchase_path": "over_micropurchase", "return_url": "https://workflow.example.gov/procurement/1?x=1"}
    r = client.post("/api/service/intakes", json=again, headers=TOKEN)
    assert r.json()["created"] is False
    data = json.loads(path.read_text())
    # The name is still the one this API gave and nobody changed: it follows the request's new title.
    assert data["purpose"] == "Typed by the requestor" and data["procurement_name"] == "Changed"
    assert data["owner_email"] == "ann@noaa.gov"
    assert data["purchase_path"] == "over_micropurchase" and data["return_url"].endswith("?x=1")


def _stored(output_dir: Path) -> dict:
    return json.loads((output_dir / "sessions" / "intake-PROC-2026-0001.json").read_text())


def _post(client: TestClient, name: str) -> None:
    r = client.post("/api/service/intakes", json={**NEW, "procurement_name": name}, headers=TOKEN)
    assert r.status_code == 200, r.text


def test_a_name_nobody_changed_follows_each_new_title_and_the_intake_records_what_was_written(
        client: TestClient, on: None, temp_output_dir: Path) -> None:
    _post(client, "Laptops")
    assert _stored(temp_output_dir)["service_wrote"] == {"procurement_name": "Laptops", "posted_name": "Laptops"}
    _post(client, "Laptops  for the field\x0bcrew")
    stored = _stored(temp_output_dir)
    assert stored["procurement_name"] == "Laptops  for the field crew"       # as typed, and cleaned
    assert stored["service_wrote"] == {"procurement_name": "Laptops  for the field crew",
                                       "posted_name": "Laptops  for the field crew"}
    # This call never gives a reason, and records none.
    assert stored.get("purpose") is None


def test_a_name_changed_in_the_wizard_stays_whatever_title_is_posted_afterwards(
        client: TestClient, on: None, temp_output_dir: Path) -> None:
    _post(client, "Laptops")
    assert client.put("/api/intake/PROC-2026-0001", json={"procurement_name": "Field laptops, rugged"}).status_code == 200
    # The save neither drops the record nor moves it to the new name: it no longer says what the intake holds.
    assert _stored(temp_output_dir)["service_wrote"]["procurement_name"] == "Laptops"
    for title in ("Changed", "Laptops", "Changed again"):
        _post(client, title)
        assert _stored(temp_output_dir)["procurement_name"] == "Field laptops, rugged"
        assert _stored(temp_output_dir)["service_wrote"]["procurement_name"] == "Laptops"


@pytest.mark.parametrize("sent", [
    {"service_wrote": {"procurement_name": "Field laptops", "purpose": "x"}, "procurement_name": "Field laptops"},
    {"service_wrote": None, "procurement_name": "Field laptops"},
    {"service_wrote": {}, "procurement_name": "Field laptops"},
    {"service_wrote": "Field laptops", "procurement_name": "Field laptops"},
    {"data": {"service_wrote": {"procurement_name": "Field laptops"}}, "procurement_name": "Field laptops"},
], ids=["set to the new name", "cleared", "emptied", "not a record", "inside data"])
def test_the_record_of_what_the_service_wrote_is_not_the_wizard_s_to_set_carry_or_see(
        client: TestClient, on: None, temp_output_dir: Path, sent: dict) -> None:
    _post(client, "Laptops")
    record = _stored(temp_output_dir)["service_wrote"]
    # The wizard is never given it, so it has nothing to send back...
    got = client.get("/api/intake/PROC-2026-0001")
    assert got.status_code == 200 and "service_wrote" not in got.text and "posted_name" not in got.text
    assert "service_wrote" not in client.get("/api/intake").text
    # ...and what a browser sends under its name is not taken: the record stays as the service left it.
    saved = client.put("/api/intake/PROC-2026-0001", json=sent)
    assert saved.status_code == 200 and "service_wrote" not in saved.text
    assert _stored(temp_output_dir)["service_wrote"] == record
    assert _stored(temp_output_dir)["procurement_name"] == "Field laptops"
    assert client.patch("/api/intake/PROC-2026-0001/checklist/eo_14222", json={"provided": False}).status_code == 200
    assert _stored(temp_output_dir)["service_wrote"] == record
    # So the name the person wrote is a name changed by hand, and stays.
    _post(client, "Changed")
    assert _stored(temp_output_dir)["procurement_name"] == "Field laptops"


def test_an_intake_started_over_in_the_wizard_has_no_record_and_keeps_the_name_typed_there(
        client: TestClient, on: None, temp_output_dir: Path) -> None:
    _post(client, "Laptops")
    over = client.post("/api/intake", json={"requisition_number": "PROC-2026-0001", "procurement_name": "Laptops",
                                            "service_wrote": {"procurement_name": "Laptops"}})
    assert over.status_code == 200 and "service_wrote" not in over.text
    # The same name as the service wrote, but typed in the wizard now: nothing records it as the service's.
    assert "service_wrote" not in _stored(temp_output_dir)
    _post(client, "Changed")
    assert _stored(temp_output_dir)["procurement_name"] == "Laptops"
    assert "procurement_name" not in _stored(temp_output_dir)["service_wrote"]
    _post(client, "Changed again")
    assert _stored(temp_output_dir)["procurement_name"] == "Laptops"


def test_an_intake_from_before_there_was_a_record_keeps_its_name(
        client: TestClient, on: None, temp_output_dir: Path) -> None:
    _post(client, "Laptops")
    path = temp_output_dir / "sessions" / "intake-PROC-2026-0001.json"
    path.write_text(json.dumps({key: value for key, value in _stored(temp_output_dir).items() if key != "service_wrote"}))
    for title in ("Changed", "Changed again"):
        _post(client, title)
        assert _stored(temp_output_dir)["procurement_name"] == "Laptops"


def test_a_new_intake_starts_without_a_leftover_estimate_or_sourcing(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    estimate = estimate_store.estimate_path(temp_output_dir, "PROC-2026-0001")
    estimate.parent.mkdir(parents=True, exist_ok=True)
    estimate.write_text("{}")
    sourcing = temp_output_dir / "sourcing" / "sourcing-PROC-2026-0001.json"
    sourcing.parent.mkdir(parents=True, exist_ok=True)
    sourcing.write_text("{}")
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is True
    assert not estimate.exists() and not sourcing.exists()


def test_create_again_leaves_the_estimate_and_sourcing_alone(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    estimate = estimate_store.estimate_path(temp_output_dir, "PROC-2026-0001")
    estimate.parent.mkdir(parents=True, exist_ok=True)
    estimate.write_text("{}")
    sourcing = temp_output_dir / "sourcing" / "sourcing-PROC-2026-0001.json"
    sourcing.parent.mkdir(parents=True, exist_ok=True)
    sourcing.write_text("{}")
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is False
    assert estimate.exists() and sourcing.exists()


# ── what is refused ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("change", [
    {"return_url": "https://evil.example/"},
    {"return_url": "https://workflow.example.gov.evil.example/"},
    {"return_url": "https://workflow.example.gov@evil.example/"},
    {"return_url": "http://workflow.example.gov/procurement/1"},
    {"return_url": "//workflow.example.gov/procurement/1"},
    {"return_url": "javascript:alert(1)//https://workflow.example.gov/"},
    {"return_url": " https://workflow.example.gov/procurement/1"},
    {"return_url": "https://workflow.example.gov/a\nb"},
    {"return_url": "https://workflow.example.gov/a b"},
    {"return_url": "https://workflow.example.gov/a\\b"},
    {"return_url": "https://workflow.example.gov/" + "a" * 2100},
    {"return_url": 7},
    {"external_ref": "../x"},
    {"external_ref": ".."},
    {"external_ref": "."},
    {"external_ref": ".hidden"},
    {"external_ref": "a b"},
    {"external_ref": "a/b"},
    {"external_ref": "a\\b"},
    {"external_ref": "/etc/passwd"},
    {"external_ref": "a%2Fb"},
    {"external_ref": "a\x00b"},
    {"external_ref": "PROC-2026-0001\n"},
    {"external_ref": "PROC-2026-0001\r\n"},
    {"external_ref": ""},
    {"external_ref": "a" * 65},
    {"external_ref": "ａｂｃ"},
    {"external_ref": 7},
    {"external_ref": None},
    {"owner_email": "not-an-address"},
    {"owner_email": "ann@noaa.gov\nbob@noaa.gov"},
    {"owner_email": "ann@noaa.gov, bob@noaa.gov"},
    {"owner_email": "a@b"},
    {"owner_email": "x" * 250 + "@noaa.gov"},
    {"owner_email": None},
    {"purchase_path": "sideways"},
    {"procurement_name": ""},
    {"procurement_name": "   "},
    {"procurement_name": "x" * 2001},
    {"procurement_name": None},
    {"is_it_purchase": "perhaps"},
    {"estimated_value": ["4200"]},
    {"estimated_value": True},
    {"estimated_value": "9" * 60},
])
def test_bad_input_is_422(client: TestClient, on: None, temp_output_dir: Path, change: dict) -> None:
    assert client.post("/api/service/intakes", json={**NEW, **change}, headers=TOKEN).status_code == 422
    assert not list((temp_output_dir / "sessions").iterdir())
    assert not list(temp_output_dir.parent.glob("intake-*")) and not list(temp_output_dir.glob("intake-*"))


@pytest.mark.parametrize("body", [b"{not json", b"", b"[]", b'"text"', b"null", b"\xff\xfe"])
def test_a_body_that_is_not_a_json_object_is_422(client: TestClient, on: None, body: bytes) -> None:
    r = client.post("/api/service/intakes", content=body, headers={**TOKEN, "Content-Type": "application/json"})
    assert r.status_code == 422


def test_a_refusal_does_not_repeat_what_was_sent(client: TestClient, on: None) -> None:
    r = client.post("/api/service/intakes", json={**NEW, "owner_email": "not-an-address"}, headers=TOKEN)
    assert r.status_code == 422 and "not-an-address" not in r.text and "Laptops" not in r.text


def test_a_return_link_needs_a_configured_prefix(client: TestClient, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "RETURN_URL_PREFIX", None)
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 422
    assert client.post("/api/service/intakes", json={**NEW, "return_url": None}, headers=TOKEN).status_code == 200


@pytest.mark.parametrize("prefix", ["https://workflow.example.gov", "", "/", "https:/", "workflow.example.gov/", "https://"])
def test_a_prefix_that_does_not_pin_the_site_accepts_no_link(
    client: TestClient, on: None, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    monkeypatch.setattr(get_settings(), "RETURN_URL_PREFIX", prefix)
    for url in (NEW["return_url"], prefix + "x", "https://workflow.example.gov.evil.example/", "/procurement/1"):
        assert client.post("/api/service/intakes", json={**NEW, "return_url": url}, headers=TOKEN).status_code == 422


# ── the package ─────────────────────────────────────────────────────────────

def test_package_summary_and_documents(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir)
    pkg = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert pkg["id"] == "pkg-PROC-2026-0001"
    assert pkg["ready"] is True and pkg["status"] == "completed" and pkg["total_amount"] == 4200.0
    assert pkg["purchase_path"] == "micropurchase"                  # the path the documents were generated for
    assert pkg["issues"] == [] and len(pkg["warnings"]) == 1
    assert pkg["documents"] == [{"name": "Statement of Need", "filename": "son.pdf", "file_type": "pdf", "file_size": 18,
                                 "sha256": hashlib.sha256(b"%PDF-1.4 statement").hexdigest()}]   # no Word sibling
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert doc.status_code == 200 and doc.content == b"%PDF-1.4 statement"
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/package.json", headers=TOKEN).status_code == 404
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.docx", headers=TOKEN).status_code == 404


def test_the_package_keeps_the_path_it_was_generated_for(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir)
    client.post("/api/service/intakes", json={**NEW, "purchase_path": "over_micropurchase"}, headers=TOKEN)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()
    assert got["purchase_path"] == "over_micropurchase" and got["package"]["purchase_path"] == "micropurchase"


def test_a_validated_package_is_ready_too(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir, status="validated")
    pkg = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert pkg["ready"] is True and len(pkg["documents"]) == 1


@pytest.mark.parametrize("status", ["generating", "pending", "failed", None, 7])
def test_a_package_still_generating_is_not_ready(client: TestClient, on: None, temp_output_dir: Path,
                                                 status: object) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir, status=status)
    pkg = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert pkg["ready"] is False and pkg["documents"] == []
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 404


def test_unknown_intake_is_404(client: TestClient, on: None) -> None:
    assert client.get("/api/service/intakes/PROC-2026-0404", headers=TOKEN).status_code == 404
    assert client.get("/api/service/intakes/PROC-2026-0404/documents/son.pdf", headers=TOKEN).status_code == 404


def test_a_package_record_without_an_id_is_handled(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir, id=...)
    r = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert r.status_code == 200
    assert r.json()["package"]["id"] == "pkg-PROC-2026-0001" and r.json()["package"]["ready"] is True


@pytest.mark.parametrize("text", ["", "{not json", "[]", '"text"', "null", "7"])
def test_an_unreadable_package_record_reads_as_no_package(
    client: TestClient, on: None, temp_output_dir: Path, text: str
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _package(temp_output_dir)
    (pkg / "package.json").write_text(text)
    r = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert r.status_code == 200 and r.json()["package"] is None
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 404


@pytest.mark.parametrize("changes", [
    {"documents": None},
    {"documents": "son.pdf"},
    {"documents": {"filename": "son.pdf"}},
    {"documents": [None, 7, "son.pdf", [], {}, {"filename": 7}, {"name": "No file"}, {"filename": "son.pdf"},
                   {"name": "x", "filename": "son.pdf", "file_type": "pdf", "download_url": 7},
                   {"name": 7, "filename": "son.pdf", "file_type": "pdf",
                    "download_url": "/api/files/packages/pkg-PROC-2026-0001/son.pdf"}]},
    {"total_amount": "a lot", "validation_issues": "none", "validation_warnings": {"a": 1}},
    {"total_amount": float("nan"), "validation_issues": [None, 7, "Real issue"]},
    {"total_amount": True, "purchase_path": ["x"], "id": 7},
])
def test_a_damaged_package_record_is_never_a_500(client: TestClient, on: None, temp_output_dir: Path,
                                                 changes: dict) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir, **changes)
    r = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert r.status_code == 200
    pkg = r.json()["package"]
    assert isinstance(pkg["id"], str) and isinstance(pkg["documents"], list)
    assert all(isinstance(v, str) for v in pkg["issues"] + pkg["warnings"])
    assert pkg["total_amount"] is None or isinstance(pkg["total_amount"], (int, float))
    assert pkg["total_amount"] is not True
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/nothing.pdf", headers=TOKEN).status_code == 404


# ── nothing outside the package's own folder ────────────────────────────────

@pytest.mark.parametrize("ref", [
    "%2e%2e", "%2e", "..%2F..%2Fx", "%2e%2e%2f%2e%2e%2fx", "..%5C..%5Cx", "a%2Fb", "a%5Cb", "%2Fetc%2Fpasswd",
    "a%00b", "PROC-2026-0001%00", "PROC-2026-0001%0A", "PROC-2026-0001%0D%0A", "%20PROC-2026-0001", ".hidden",
    "a" * 65, "a" * 5000, "%252e%252e", "OTHER%2F..%2FPROC-2026-0001", "%EF%BC%8E%EF%BC%8E", "%ff",
    "PROC-2026-0001%2F..%2F..%2Fsessions%2Fintake-PROC-2026-0001",
])
def test_a_reference_cannot_leave_its_folder(client: TestClient, on: None, temp_output_dir: Path, ref: str) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir)
    (temp_output_dir.parent / "secret.pdf").write_bytes(SECRET_FILE)
    for url in (f"/api/service/intakes/{ref}", f"/api/service/intakes/{ref}/documents/son.pdf",
                f"/api/service/intakes/{ref}/documents/secret.pdf"):
        r = client.get(url, headers=TOKEN, follow_redirects=False)
        assert r.status_code in (404, 422), url
        assert SECRET_FILE not in r.content and b"statement" not in r.content


@pytest.mark.parametrize("filename", [
    "%2e%2e", "%2e", "..%2Fpackage.json", "%2e%2e%2fpackage.json", "..%2F..%2F..%2Fsecret.pdf", "..%5Csecret.pdf",
    "%2E%2E%2F%2E%2E%2F%2E%2E%2Fsecret.pdf", "..%2F..%2Fsessions%2Fintake-PROC-2026-0001.json",
    "..%2Fpkg-OTHER%2Fother.pdf", "%2Fetc%2Fpasswd", "son.pdf%00", "son.pdf%00.txt", "%00", "son.pdf%2F", "son.pdf%2F..",
    ".%2Fson.pdf", "son.pdf%0A", "%20son.pdf", "SON.PDF", "son", "package.json", "PACKAGE.JSON", ".package.json.tmp",
    "son.docx", "%252e%252e%252fpackage.json", "a" * 5000, "%ff", "secret.pdf", "other.pdf",
])
def test_a_file_name_cannot_leave_the_package(client: TestClient, on: None, temp_output_dir: Path, filename: str) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir)
    (temp_output_dir.parent / "secret.pdf").write_bytes(SECRET_FILE)
    other = temp_output_dir / "packages" / "pkg-OTHER"
    other.mkdir()
    (other / "other.pdf").write_bytes(SECRET_FILE)
    r = client.get(f"/api/service/intakes/PROC-2026-0001/documents/{filename}", headers=TOKEN,
                   follow_redirects=False)
    # 307 is the framework offering the same address without its trailing slash; it carries no content
    assert r.status_code in (404, 422) or (r.status_code == 307 and filename.endswith("%2F"))
    assert SECRET_FILE not in r.content and b"owner_email" not in r.content and b"statement" not in r.content


def test_a_record_cannot_list_a_file_outside_its_package(client: TestClient, on: None, temp_output_dir: Path) -> None:
    """The package record is only a file on disk: what it lists is still held to the package's own folder."""
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    (temp_output_dir.parent / "secret.pdf").write_bytes(SECRET_FILE)
    other = temp_output_dir / "packages" / "pkg-OTHER"
    other.mkdir()
    (other / "other.pdf").write_bytes(SECRET_FILE)
    planted = [
        _doc("secret.pdf", "/api/files/../secret.pdf"),
        _doc("secret.pdf", "/api/files/packages/pkg-PROC-2026-0001/../../../secret.pdf"),
        _doc("../../../secret.pdf", "/api/files/packages/pkg-PROC-2026-0001/son.pdf"),
        _doc("other.pdf", "/api/files/packages/pkg-OTHER/other.pdf"),
        _doc("intake-PROC-2026-0001.json", "/api/files/sessions/intake-PROC-2026-0001.json"),
        _doc("secret.pdf", str(temp_output_dir.parent / "secret.pdf")),
        _doc("secret.pdf", "/api/files/" + str(temp_output_dir.parent / "secret.pdf")),
        _doc("package.json", "/api/files/packages/pkg-PROC-2026-0001/package.json"),
        _doc("link.pdf", "/api/files/packages/pkg-PROC-2026-0001/link.pdf"),
        _doc("sub", "/api/files/packages/pkg-PROC-2026-0001/sub"),
        _doc("inner.pdf", "/api/files/packages/pkg-PROC-2026-0001/sub/inner.pdf"),
        _doc("renamed.pdf", "/api/files/packages/pkg-PROC-2026-0001/son.pdf"),
        _doc("nul\x00.pdf", "/api/files/packages/pkg-PROC-2026-0001/nul\x00.pdf"),
        _doc("gone.pdf", "/api/files/packages/pkg-PROC-2026-0001/gone.pdf"),
    ]
    pkg = _package(temp_output_dir, documents=planted)
    (pkg / "link.pdf").symlink_to(temp_output_dir.parent / "secret.pdf")
    (pkg / "sub").mkdir()
    (pkg / "sub" / "inner.pdf").write_bytes(SECRET_FILE)
    r = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert r.status_code == 200 and r.json()["package"]["documents"] == []
    for name in ("secret.pdf", "other.pdf", "intake-PROC-2026-0001.json", "package.json", "link.pdf", "sub",
                 "inner.pdf", "renamed.pdf", "gone.pdf", "son.pdf", "nul%00.pdf", "..%2F..%2F..%2Fsecret.pdf"):
        got = client.get(f"/api/service/intakes/PROC-2026-0001/documents/{name}", headers=TOKEN)
        assert got.status_code == 404, name


def test_one_request_cannot_read_anothers_package(client: TestClient, on: None, temp_output_dir: Path) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    client.post("/api/service/intakes", json={**NEW, "external_ref": "PROC-2026-0002"}, headers=TOKEN)
    _package(temp_output_dir)
    assert client.get("/api/service/intakes/PROC-2026-0002", headers=TOKEN).json()["package"] is None
    assert client.get("/api/service/intakes/PROC-2026-0002/documents/son.pdf", headers=TOKEN).status_code == 404


@pytest.mark.parametrize("ref", ["..", ".", "../x", "../../x", "a/b", "a\\b", "/etc/passwd", "a\x00b", "PROC-2026-0001\n",
                                 "PROC-2026-0001/../PROC-2026-0001", "", " ", "a" * 65])
def test_the_routes_themselves_refuse_a_reference_that_is_not_one_plain_name(
    client: TestClient, on: None, temp_output_dir: Path, ref: str
) -> None:
    """Called directly, so that no client or server tidies the address first."""
    from fastapi import HTTPException

    from app.api.routes import service

    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir)
    for call in (lambda: service.read(ref, get_settings()), lambda: service.document(ref, "son.pdf", get_settings())):
        with pytest.raises(HTTPException) as refused:
            call()
        assert refused.value.status_code == 404


@pytest.mark.parametrize("filename", ["..", ".", "", "../package.json", "../../sessions/intake-PROC-2026-0001.json",
                                      "./son.pdf", "son.pdf/", "son.pdf\x00", "\x00", "/etc/passwd", "..\\son.pdf",
                                      "package.json", "son.docx"])
def test_the_document_route_itself_serves_only_a_listed_name(
    client: TestClient, on: None, temp_output_dir: Path, filename: str
) -> None:
    from fastapi import HTTPException

    from app.api.routes import service

    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir)
    with pytest.raises(HTTPException) as refused:
        service.document("PROC-2026-0001", filename, get_settings())
    assert refused.value.status_code == 404
    assert Path(service.document("PROC-2026-0001", "son.pdf", get_settings()).path).name == "son.pdf"


# ── a reference that is already someone else's intake ───────────────────────

REF_TAKEN = {"detail": "That reference is already in use by an intake that belongs to someone else."}


def test_a_reference_that_is_someone_elses_intake_is_refused_and_nothing_changes(
    client: TestClient, on: None, temp_output_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    path = temp_output_dir / "sessions" / "intake-PROC-2026-0001.json"
    estimate_store.mutate(temp_output_dir, "PROC-2026-0001", lambda current: _empty_estimate())
    before = path.read_bytes()
    other = {**NEW, "owner_email": "bob@noaa.gov", "procurement_name": "Mice", "purchase_path": "over_micropurchase",
             "is_it_purchase": False, "return_url": "https://workflow.example.gov/procurement/2"}
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/service/intakes", json=other, headers=TOKEN)
    assert (r.status_code, r.json()) == (409, REF_TAKEN)
    assert path.read_bytes() == before
    assert estimate_store.exists(temp_output_dir, "PROC-2026-0001")
    assert "bob@noaa.gov" not in caplog.text and "ann@noaa.gov" not in caplog.text


@pytest.mark.parametrize("stored_owner", [None, "", "   ", 7])
def test_an_intake_with_no_owner_counts_as_someone_elses(
    client: TestClient, on: None, temp_output_dir: Path, stored_owner: object
) -> None:
    """One made in the wizard with sign-in off, say."""
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    path = temp_output_dir / "sessions" / "intake-PROC-2026-0001.json"
    data = json.loads(path.read_text())
    data["owner_email"] = stored_owner
    path.write_text(json.dumps(data))
    before = path.read_bytes()
    r = client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    assert (r.status_code, r.json()) == (409, REF_TAKEN)
    assert path.read_bytes() == before


def test_the_same_owner_stored_differently_is_still_the_same_owner(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    path = temp_output_dir / "sessions" / "intake-PROC-2026-0001.json"
    data = json.loads(path.read_text())
    data["owner_email"] = " Ann@NOAA.gov "
    path.write_text(json.dumps(data))
    r = client.post("/api/service/intakes", json={**NEW, "purchase_path": "over_micropurchase"}, headers=TOKEN)
    assert r.status_code == 200 and r.json()["created"] is False
    assert json.loads(path.read_text())["purchase_path"] == "over_micropurchase"


def test_a_repeat_post_still_leaves_the_it_answer_alone(client: TestClient, on: None, temp_output_dir: Path) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    assert client.post("/api/service/intakes", json={**NEW, "is_it_purchase": False}, headers=TOKEN).status_code == 200
    stored = json.loads((temp_output_dir / "sessions" / "intake-PROC-2026-0001.json").read_text())
    assert stored["is_it_purchase"] is True


def test_a_package_left_by_another_owner_is_not_this_intakes_package(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    """Someone else's package is on disk under the intake's id (the number was theirs once).

    The package appears after the intake: a create over it is refused outright
    (tests/test_api/test_number_changes_hands.py).
    """
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    _package(temp_output_dir, owner_email="bob@noaa.gov")
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert got.status_code == 200 and got.json()["package"] is None
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert (doc.status_code, doc.json()) == (404, {"detail": "No package"})


def test_a_package_stamped_for_the_intakes_owner_is_read_as_before(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    _package(temp_output_dir, owner_email="Ann@NOAA.gov")       # generated after the intake was made
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()
    assert got["package"]["ready"] is True and [d["filename"] for d in got["package"]["documents"]] == ["son.pdf"]
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 200


def _empty_estimate():
    from app.models.estimate import Estimate
    return Estimate(intake_id="PROC-2026-0001", lines=[], created_at="2026-12-01T00:00:00",
                    updated_at="2026-12-01T00:00:00")


# ── only the intakes this API made ──────────────────────────────────────────

INTAKE_FILE = "sessions/intake-PROC-2026-0001.json"


def _missing(ref: str = "PROC-2026-0001") -> dict:
    return {"detail": f"Intake session not found: {ref}"}


def _wizard_intake(client: TestClient, monkeypatch: pytest.MonkeyPatch, owner: str | None = "ann@noaa.gov") -> None:
    """An intake made in the wizard under the reference the workflow app will use."""
    settings = get_settings()
    monkeypatch.setattr(settings, "IDENTITY_HEADER", "X-User" if owner else None)
    made = client.post("/api/intake", json={"requisition_number": "PROC-2026-0001", "procurement_name": "Wizard work"},
                       headers={"X-User": owner} if owner else {})
    assert made.status_code == 200
    monkeypatch.setattr(settings, "IDENTITY_HEADER", None)


def _not_the_services(client: TestClient, output_dir: Path) -> None:
    """Read, documents and a repeat POST all leave the intake alone, answering as for one that is not there."""
    path = output_dir / INTAKE_FILE
    before = path.read_bytes()
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert (got.status_code, got.json()) == (404, _missing())
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert (doc.status_code, doc.json()) == (404, _missing())
    again = client.post("/api/service/intakes", json={**NEW, "purchase_path": "over_micropurchase"}, headers=TOKEN)
    assert (again.status_code, again.json()) == (409, REF_TAKEN)
    assert path.read_bytes() == before


def test_an_intake_that_is_missing_answers_the_same_on_both_read_routes(client: TestClient, on: None) -> None:
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert (got.status_code, got.json()) == (doc.status_code, doc.json()) == (404, _missing())


def test_create_stamps_the_intake_as_the_services(client: TestClient, on: None, temp_output_dir: Path) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    assert json.loads((temp_output_dir / INTAKE_FILE).read_text())["source"] == "service"


@pytest.mark.parametrize("owner", ["ann@noaa.gov", "bob@noaa.gov", None])
def test_a_wizard_made_intake_is_not_there_for_the_service_api(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, owner: str | None
) -> None:
    """Even the same person's: the workflow app reads and writes only what it made."""
    _wizard_intake(client, monkeypatch, owner)
    _package(temp_output_dir, **({"owner_email": owner} if owner else {}))
    _not_the_services(client, temp_output_dir)
    assert (temp_output_dir / "packages" / "pkg-PROC-2026-0001" / "son.pdf").exists()


@pytest.mark.parametrize("stamp", [..., None, "", "Service", "service ", "wizard", True, 1, ["service"], {"service": 1}])
def test_an_intake_without_the_exact_stamp_is_not_the_services(
    client: TestClient, on: None, temp_output_dir: Path, stamp: object
) -> None:
    """``...`` is a record with no stamp at all, as every intake written before the stamp existed."""
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    path = temp_output_dir / INTAKE_FILE
    data = json.loads(path.read_text())
    del data["source"]
    if stamp is not ...:
        data["source"] = stamp
    path.write_text(json.dumps(data))
    _package(temp_output_dir)
    _not_the_services(client, temp_output_dir)


def test_saving_in_the_wizard_keeps_the_stamp_whatever_the_browser_sends(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    path = temp_output_dir / INTAKE_FILE
    for sent in ({"procurement_name": "Better laptops", "current_step": 2}, {"source": None}, {"source": "wizard"},
                 {"source": "", "purpose": "Field work"}):
        assert client.put("/api/intake/PROC-2026-0001", json=sent).status_code == 200
        assert json.loads(path.read_text())["source"] == "service", sent
    assert client.patch("/api/intake/PROC-2026-0001/checklist/eo_14222", json={"provided": False}).status_code == 200
    stored = json.loads(path.read_text())
    assert stored["source"] == "service" and stored["procurement_name"] == "Better laptops"
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).status_code == 200
    again = client.post("/api/service/intakes", json={**NEW, "purchase_path": "over_micropurchase"}, headers=TOKEN)
    assert again.status_code == 200 and again.json()["created"] is False


def test_starting_over_in_the_wizard_leaves_the_intake_the_services(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    """POST /api/intake for a number in use writes the intake afresh; what the server set stays."""
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    over = client.post("/api/intake", json={"requisition_number": "PROC-2026-0001", "procurement_name": "Again",
                                            "source": "wizard", "purchase_path": None, "return_url": "https://evil.example/"})
    assert over.status_code == 200
    assert (over.json()["data"]["source"], over.json()["data"]["purchase_path"]) == ("service", "micropurchase")
    stored = json.loads((temp_output_dir / INTAKE_FILE).read_text())
    assert (stored["source"], stored["purchase_path"], stored["return_url"], stored["owner_email"]) == (
        "service", "micropurchase", NEW["return_url"], "ann@noaa.gov")
    assert stored["procurement_name"] == "Again"
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).status_code == 200


def test_a_browser_cannot_stamp_an_intake(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _wizard_intake(client, monkeypatch, owner=None)
    path = temp_output_dir / INTAKE_FILE
    assert client.put("/api/intake/PROC-2026-0001", json={"source": "service", "purpose": "x"}).status_code == 200
    assert json.loads(path.read_text()).get("source") is None
    over = client.post("/api/intake", json={"requisition_number": "PROC-2026-0001", "procurement_name": "Again",
                                            "source": "service", "purchase_path": "micropurchase"})
    assert over.status_code == 200
    stored = json.loads(path.read_text())
    assert stored.get("source") is None and stored.get("purchase_path") is None and stored.get("return_url") is None
    _not_the_services(client, temp_output_dir)


# ── the intake is checked before its package, and the package must be this intake's ──

def test_documents_checks_the_intake_before_the_package(client: TestClient, on: None, temp_output_dir: Path) -> None:
    """A package folder with no intake: there is nothing to say whose documents these are."""
    _package(temp_output_dir)
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert (doc.status_code, doc.json()) == (404, _missing())


@pytest.mark.parametrize("named", ["PROC-2026-0002", "proc-2026-0001", "", None, 7, ["PROC-2026-0001"], ...])
def test_a_package_that_names_another_intake_is_not_this_intakes(
    client: TestClient, on: None, temp_output_dir: Path, named: object
) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    _package(temp_output_dir, intake_id=named)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert got.status_code == 200 and got.json()["package"] is None
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert (doc.status_code, doc.json()) == (404, {"detail": "No package"})


# ── create starts clean ─────────────────────────────────────────────────────

def test_create_does_not_report_a_package_left_under_the_reference(
    client: TestClient, on: None, temp_output_dir: Path, tmp_path: Path
) -> None:
    """Same id, the same owner on it, ready: everything the read route would accept."""
    leftover = _package(temp_output_dir)
    assert tmp_path in leftover.parents                 # what create removes is inside this test's own folder
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is True
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert got.status_code == 200 and got.json()["package"] is None
    doc = client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN)
    assert (doc.status_code, doc.json()) == (404, {"detail": "No package"})
    assert not leftover.exists()
    assert (temp_output_dir / "packages").is_dir()


def test_create_removes_a_leftover_link_but_not_what_it_points_at(
    client: TestClient, on: None, temp_output_dir: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.pdf").write_bytes(SECRET_FILE)
    # What the link shows is stamped for the same owner; anything else is refused, link and all.
    (elsewhere / "package.json").write_text(json.dumps({"id": "pkg-PROC-2026-0001", "owner_email": "ann@noaa.gov"}))
    link = temp_output_dir / "packages" / "pkg-PROC-2026-0001"
    assert tmp_path in link.parents and tmp_path in elsewhere.parents
    link.symlink_to(elsewhere, target_is_directory=True)
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is True
    assert not link.is_symlink() and (elsewhere / "keep.pdf").read_bytes() == SECRET_FILE
    assert (elsewhere / "package.json").is_file()
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"] is None


def test_a_refused_or_repeated_post_removes_no_package(
    client: TestClient, on: None, temp_output_dir: Path, tmp_path: Path
) -> None:
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    pkg = _package(temp_output_dir)
    assert tmp_path in pkg.parents
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is False
    assert client.post("/api/service/intakes", json={**NEW, "owner_email": "bob@noaa.gov"}, headers=TOKEN).status_code == 409
    assert (pkg / "son.pdf").exists() and (pkg / "package.json").exists()


# ── a settled "this is IT" reaches the intake ───────────────────────────────

@pytest.mark.parametrize(("first", "held", "again", "kept"), [
    (None, None, True, True),          # not answered at create, settled later
    (False, False, True, True),        # created as not IT, then settled as IT
    (True, False, True, True),         # the requestor said no in the wizard; the settled yes wins
    (True, True, False, True),         # a no never undoes a yes
    (True, True, None, True),
    (False, False, None, False),       # no answer leaves a no alone
    (None, None, False, None),         # ...and a no leaves "not answered" alone
    (None, None, None, None),
])
def test_a_repeat_post_carries_a_yes_to_the_it_question_and_nothing_else(
    client: TestClient, on: None, temp_output_dir: Path, first: bool | None, held: bool | None,
    again: bool | None, kept: bool | None,
) -> None:
    path = temp_output_dir / INTAKE_FILE
    assert client.post("/api/service/intakes", json={**NEW, "is_it_purchase": first}, headers=TOKEN).status_code == 200
    assert json.loads(path.read_text())["is_it_purchase"] is first       # the first POST stores what is sent
    if held is not first:
        assert client.put("/api/intake/PROC-2026-0001", json={"is_it_purchase": held}).status_code == 200
    assert json.loads(path.read_text())["is_it_purchase"] is held
    r = client.post("/api/service/intakes", json={**NEW, "is_it_purchase": again}, headers=TOKEN)
    assert r.status_code == 200 and r.json()["created"] is False
    assert json.loads(path.read_text())["is_it_purchase"] is kept


def test_a_repeat_post_without_the_it_field_leaves_the_answer_alone(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    assert client.post("/api/service/intakes", json={**NEW, "is_it_purchase": False}, headers=TOKEN).status_code == 200
    body = {k: v for k, v in NEW.items() if k != "is_it_purchase"}
    assert client.post("/api/service/intakes", json=body, headers=TOKEN).status_code == 200
    assert json.loads((temp_output_dir / INTAKE_FILE).read_text())["is_it_purchase"] is False


# ── an intake file that does not hold a record ──────────────────────────────

@pytest.mark.parametrize("content", [b"{not json", b"[]", b"null", b'"x"', b"", b"7", b"\xff\xfe\x00"])
def test_a_corrupt_intake_file_is_refused_not_a_500(
    client: TestClient, on: None, temp_output_dir: Path, content: bytes
) -> None:
    path = temp_output_dir / INTAKE_FILE
    path.write_bytes(content)
    _package(temp_output_dir)
    _not_the_services(client, temp_output_dir)
    assert path.read_bytes() == content


# ── the whole of /api/service is behind the switch and the token ────────────

# Requests no route answers with its handler: a wrong method (405 from the router),
# a trailing slash (307), nothing at that address at all, and a CORS preflight.
OFF_ROUTE = [
    ("GET", "/api/service"), ("GET", "/api/service/"), ("POST", "/api/service"),
    ("GET", "/api/service/intakes"), ("PUT", "/api/service/intakes"), ("DELETE", "/api/service/intakes"),
    ("POST", "/api/service/intakes/"), ("GET", "/api/service/intakes/PROC-2026-0001/"),
    ("POST", "/api/service/intakes/PROC-2026-0001"), ("DELETE", "/api/service/intakes/PROC-2026-0001"),
    ("PATCH", "/api/service/intakes/PROC-2026-0001"), ("HEAD", "/api/service/intakes/PROC-2026-0001"),
    ("OPTIONS", "/api/service/intakes"),
    ("POST", "/api/service/intakes/PROC-2026-0001/documents/son.pdf"),
    ("GET", "/api/service/intakes/PROC-2026-0001/documents/son.pdf/"),
    ("GET", "/api/service/intakes/PROC-2026-0001/documents"),
    ("GET", "/api/service/nothing"), ("GET", "/api/service/nothing/here/at/all"), ("GET", "/api/service/openapi.json"),
]
PREFLIGHT = {"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
             "Access-Control-Request-Headers": "x-service-token"}


def _ask(client: TestClient, method: str, path: str, headers: dict) -> tuple[int, bytes]:
    extra = PREFLIGHT if method == "OPTIONS" else {}
    r = client.request(method, path, headers={**extra, **headers}, follow_redirects=False)
    return r.status_code, r.content


@pytest.mark.parametrize(("method", "path"), OFF_ROUTE)
@pytest.mark.parametrize("setting", [None, "", "  \n", "too-short-to-count"])
def test_switched_off_everything_under_the_prefix_is_404(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, method: str, path: str, setting: str | None
) -> None:
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", setting)
    for headers in ({}, TOKEN, {"X-Service-Token": setting or ""}):
        status, content = _ask(client, method, path, headers)
        assert status == 404, (method, path, headers)
        assert content == (b"" if method == "HEAD" else b'{"detail":"Not Found"}')


@pytest.mark.parametrize(("method", "path"), OFF_ROUTE)
def test_switched_on_the_token_is_asked_for_before_anything_else(
    client: TestClient, on: None, method: str, path: str
) -> None:
    for headers in ({}, {"X-Service-Token": "nope"}, {"X-Service-Token": ""}):
        assert _ask(client, method, path, headers)[0] == 401, (method, path, headers)


def test_with_the_token_the_router_answers_as_usual(client: TestClient, on: None) -> None:
    assert _ask(client, "GET", "/api/service/intakes", TOKEN)[0] == 405
    assert _ask(client, "POST", "/api/service/intakes/", TOKEN)[0] == 307
    assert _ask(client, "GET", "/api/service/nothing", TOKEN)[0] == 404


def test_the_gate_covers_only_the_service_prefix(client: TestClient, on: None) -> None:
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/intake").status_code == 200
    assert client.get("/api/services").status_code == 404           # not 401: not under /api/service/
    assert client.get("/api/service-desk").status_code == 404


def test_a_token_sent_twice_is_refused(client: TestClient, on: None) -> None:
    for pair in ([("X-Service-Token", "nope"), ("X-Service-Token", SECRET)],
                 [("X-Service-Token", SECRET), ("X-Service-Token", "nope")]):
        assert client.get("/api/service/intakes/PROC-2026-0001", headers=pair).status_code == 401


# ── the token setting ───────────────────────────────────────────────────────

@pytest.mark.parametrize("setting", [SECRET + "\n", SECRET + "\r\n", "  " + SECRET + " ", "\t" + SECRET])
def test_space_around_the_token_setting_is_not_part_of_the_token(
    client: TestClient, on: None, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    """A secret read from a file or pasted into an env file often ends with a line break."""
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", setting)
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).status_code == 200
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).status_code == 200
    assert client.get("/api/service/intakes/PROC-2026-0001", headers={"X-Service-Token": "nope"}).status_code == 401


def test_a_token_under_32_characters_is_off_and_one_of_32_is_on(
    client: TestClient, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    short, enough = "a" * 31, "a" * 32
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", short)
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": short}).status_code == 404
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", " " * 8 + short + "\n")      # padding does not count
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": short}).status_code == 404
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", enough)
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": short}).status_code == 401
    assert client.post("/api/service/intakes", json=NEW, headers={"X-Service-Token": enough}).status_code == 200


def test_the_route_guard_itself_applies_the_same_rule(on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Called directly: the routes stay closed even if the gate in front of them were taken away."""
    from fastapi import HTTPException

    from app.api.routes import service

    settings = get_settings()
    assert service.require_service(SECRET, settings) is None
    for setting, sent, status in ((SECRET, "nope", 401), (SECRET, None, 401), (SECRET + "\n", SECRET, None),
                                  ("a" * 31, "a" * 31, 404), (None, SECRET, 404), ("  ", "  ", 404)):
        monkeypatch.setattr(settings, "SERVICE_API_TOKEN", setting)
        if status is None:
            assert service.require_service(sent, settings) is None
            continue
        with pytest.raises(HTTPException) as refused:
            service.require_service(sent, settings)
        assert refused.value.status_code == status


# ── what a body may hold ────────────────────────────────────────────────────

LIMIT = 64 * 1024


def _padded(size: int) -> bytes:
    """A valid body of exactly ``size`` bytes: JSON may be followed by white space."""
    body = json.dumps(NEW).encode()
    return body + b" " * (size - len(body))


def test_a_body_at_the_limit_is_read_and_one_byte_more_is_413(client: TestClient, on: None, temp_output_dir: Path) -> None:
    over = client.post("/api/service/intakes", content=_padded(LIMIT + 1), headers=TOKEN)
    assert over.status_code == 413 and len(over.content) < 200
    assert not list((temp_output_dir / "sessions").iterdir())
    assert client.post("/api/service/intakes", content=_padded(LIMIT), headers=TOKEN).status_code == 200


def test_a_body_with_no_declared_length_is_cut_off_at_the_limit(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    def pieces(total: int):
        body = _padded(total)
        for start in range(0, total, 4096):
            yield body[start:start + 4096]

    sent = client.build_request("POST", "/api/service/intakes", content=pieces(LIMIT + 1), headers=TOKEN)
    assert "content-length" not in sent.headers
    assert client.send(sent).status_code == 413
    assert not list((temp_output_dir / "sessions").iterdir())
    assert client.post("/api/service/intakes", content=pieces(LIMIT), headers=TOKEN).status_code == 200


class _Sent:
    """A request as the body reader sees it: headers, and the body arriving in pieces."""

    def __init__(self, pieces: list[bytes], declared: str | None) -> None:
        self.headers = {} if declared is None else {"content-length": declared}
        self.pieces, self.read = pieces, 0

    async def stream(self):
        for piece in self.pieces:
            self.read += len(piece)
            yield piece


@pytest.mark.parametrize("declared", ["10", None, "0", "nonsense", "-5", ""])
def test_the_read_is_capped_whatever_length_was_declared(declared: str | None) -> None:
    import asyncio

    from fastapi import HTTPException

    from app.api.routes import service

    sent = _Sent([b" " * 8192] * 64, declared)           # eight times the limit
    with pytest.raises(HTTPException) as refused:
        asyncio.run(service._body(sent))
    assert refused.value.status_code == 413
    assert sent.read <= LIMIT + 8192                      # stopped at the first piece past the limit


@pytest.mark.parametrize("declared", [str(LIMIT + 1), "99999999999999999999999999", "9" * 5000])
def test_a_declared_length_over_the_limit_is_refused_before_anything_is_read(declared: str) -> None:
    import asyncio

    from fastapi import HTTPException

    from app.api.routes import service

    sent = _Sent([json.dumps(NEW).encode()], declared)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(service._body(sent))
    assert refused.value.status_code == 413 and sent.read == 0


def test_the_token_still_comes_before_the_size(client: TestClient, on: None) -> None:
    assert client.post("/api/service/intakes", content=_padded(LIMIT + 1)).status_code == 401


@pytest.mark.parametrize("owner", [
    "ann@noaa.gov.", "ann@noaa..gov", "ann..lee@noaa.gov", "..@noaa.gov", 'a"b@noaa.gov', '"ann"@noaa.gov',
    "ánn@noaa.gov", "ann@nöaa.gov", "ann@noaa.gov\x7f", "ann\x01@noaa.gov", "ann\x00@noaa.gov", "ann@noaa\u200b.gov",
    "ann\u00a0lee@noaa.gov", "ａnn@noaa.gov", "ann\u2028@noaa.gov", "ann\tlee@noaa.gov",
])
def test_an_owner_address_is_plain_printable_ascii(client: TestClient, on: None, temp_output_dir: Path, owner: str) -> None:
    r = client.post("/api/service/intakes", json={**NEW, "owner_email": owner}, headers=TOKEN)
    assert r.status_code == 422
    assert not list((temp_output_dir / "sessions").iterdir())


@pytest.mark.parametrize("owner", ["o'brien+card@sub.noaa.gov", "a.b_c-d@noaa.gov", " Ann.Lee@NOAA.gov ", "x!#$%&*/=?^`{|}~@noaa.gov"])
def test_ordinary_owner_addresses_are_still_accepted(client: TestClient, on: None, temp_output_dir: Path, owner: str) -> None:
    assert client.post("/api/service/intakes", json={**NEW, "owner_email": owner}, headers=TOKEN).status_code == 200
    assert json.loads((temp_output_dir / INTAKE_FILE).read_text())["owner_email"] == owner.strip().lower()


# Every control character but the three that are ordinary in typed text: tab, line feed, carriage return.
STRAY = [chr(code) for code in (*range(0x00, 0x09), 0x0b, 0x0c, *range(0x0e, 0x20), *range(0x7f, 0xa0))]


@pytest.mark.parametrize("stray", STRAY, ids=[f"U+{ord(stray):04X}" for stray in STRAY])
def test_a_stray_control_character_in_a_pasted_name_is_taken_as_one_space(
        client: TestClient, on: None, temp_output_dir: Path, stray: str) -> None:
    """The workflow app posts the intake before it asks for a preparation: a pasted title is not refused here either."""
    r = client.post("/api/service/intakes", json={**NEW, "procurement_name": f"Lap{stray}tops{stray}{stray}x"},
                    headers=TOKEN)
    assert r.status_code == 200
    stored = json.loads((temp_output_dir / INTAKE_FILE).read_text())
    assert stored["procurement_name"] == "Lap tops  x"
    # What the service is recorded to have written is the name as it is kept.
    assert stored["service_wrote"]["procurement_name"] == "Lap tops  x"


def test_the_stray_control_characters_of_a_name_are_those_of_a_title_and_a_reason() -> None:
    import unicodedata

    from app.api.routes.preparations import PreparationRequest
    from app.api.routes.service import ServiceIntake
    from app.models.text import pasted

    assert STRAY == [chr(code) for code in range(0x110000)
                     if unicodedata.category(chr(code)) == "Cc" and chr(code) not in "\t\n\r"]
    text = "".join(map(chr, range(0x3000)))
    assert pasted(text) == "".join(" " if char in STRAY else char for char in text)
    # One rule, said once: the name and the title and reason of a preparation are cleaned by it.
    body = {"external_ref": "PROC-2026-0001", "owner_email": "ann@noaa.gov", "what": "a\x0bb", "why": "c\x85d",
            "estimated_cost": 1, "purchase_path": "micropurchase"}
    taken = PreparationRequest.model_validate(body)
    assert (taken.what, taken.why) == ("a b", "c d")
    assert ServiceIntake.model_validate({**NEW, "procurement_name": "a\x0bb\x85"}).procurement_name == "a b "


@pytest.mark.parametrize("name", ["\x0b", "\x00\x1b\x7f", " \x85 ", "\x0c\t\n"])
def test_a_name_of_nothing_but_stray_control_characters_is_still_refused_as_empty(
        client: TestClient, on: None, temp_output_dir: Path, name: str) -> None:
    r = client.post("/api/service/intakes", json={**NEW, "procurement_name": name}, headers=TOKEN)
    assert r.status_code == 422 and "A name is needed." in r.text
    assert not list((temp_output_dir / "sessions").iterdir())


@pytest.mark.parametrize("name", ["Lap\rtops", "Lap\r\ntops", "Lap\x0btops\r", "x" * 2000 + "\x0b"])
def test_a_name_with_a_carriage_return_or_over_its_length_is_422_as_before(
        client: TestClient, on: None, temp_output_dir: Path, name: str) -> None:
    """A stray character is a character of the name still: it is counted, and the name is not trimmed."""
    r = client.post("/api/service/intakes", json={**NEW, "procurement_name": name}, headers=TOKEN)
    assert r.status_code == 422
    assert not list((temp_output_dir / "sessions").iterdir())


@pytest.mark.parametrize("name", ["Laptops\tfor the field", "Laptops\nsecond line", "Câbles — 3 m", "ラップトップ"])
def test_a_name_may_hold_tabs_line_feeds_and_any_letters(client: TestClient, on: None, temp_output_dir: Path, name: str) -> None:
    assert client.post("/api/service/intakes", json={**NEW, "procurement_name": name}, headers=TOKEN).status_code == 200
    assert json.loads((temp_output_dir / INTAKE_FILE).read_text())["procurement_name"] == name


# ── a record that lists a file twice ────────────────────────────────────────

def test_a_file_listed_twice_is_reported_once_and_the_first_record_wins(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    url = "/api/files/packages/pkg-PROC-2026-0001/son.pdf"
    listed = [_doc("son.pdf", url, name="Statement of Need"), _doc("son.pdf", url, name="A second record"),
              _doc("igce.pdf", "/api/files/packages/pkg-PROC-2026-0001/igce.pdf", name="IGCE"),
              {**_doc("son.pdf", url, name="A third"), "file_type": "docx"}]
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _package(temp_output_dir, documents=listed)
    (pkg / "igce.pdf").write_bytes(b"%PDF-1.4 estimate")
    documents = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]["documents"]
    assert [(d["name"], d["filename"], d["file_type"]) for d in documents] == [
        ("Statement of Need", "son.pdf", "pdf"), ("IGCE", "igce.pdf", "pdf")]
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 200


def test_a_record_that_cannot_be_served_does_not_take_the_name_from_one_that_can(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    listed = [_doc("son.pdf", "/api/files/packages/pkg-OTHER/son.pdf", name="Elsewhere"),
              _doc("son.pdf", "/api/files/packages/pkg-PROC-2026-0001/son.pdf", name="Statement of Need")]
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _package(temp_output_dir, documents=listed)
    documents = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]["documents"]
    assert [d["name"] for d in documents] == ["Statement of Need"]


# ── a ready package whose documents are not all there ───────────────────────

def _two_documents(output_dir: Path) -> Path:
    """A ready package that lists two documents of the submission set, both on disk."""
    url = "/api/files/packages/pkg-PROC-2026-0001/"
    listed = [_doc("son.pdf", url + "son.pdf", name="Statement of Need"),
              {**_doc("son.docx", url + "son.docx", name="Statement of Need (Word)"), "file_type": "docx"},
              _doc("igce.pdf", url + "igce.pdf", name="IGCE")]
    pkg = _package(output_dir, documents=listed)
    (pkg / "igce.pdf").write_bytes(b"%PDF-1.4 estimate")
    return pkg


NOT_READ = "A document of this package could not be read on the server; generate the package again if this persists."


def _not_whole(client: TestClient, issues: tuple[str, ...] = ()) -> None:
    """Told as a package whose generation failed: nothing ready, nothing listed, nothing under way, and why."""
    package = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert package["ready"] is False and package["documents"] == [] and package["status"] == "failed"
    assert package["regenerating"] is False and package["last_attempt_failed"] is False
    assert package["id"] == "pkg-PROC-2026-0001" and package["total_amount"] == 4200.0
    assert package["issues"] == [*issues, NOT_READ]


@pytest.mark.parametrize("gone", ["igce.pdf", "son.pdf"])
def test_a_ready_package_with_a_listed_document_missing_is_not_ready(
    client: TestClient, on: None, temp_output_dir: Path, gone: str
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    whole = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert whole["ready"] is True and [d["filename"] for d in whole["documents"]] == ["son.pdf", "igce.pdf"]
    (pkg / gone).unlink()
    _not_whole(client)
    # Not a package to copy from: the document that is still there is not handed on by itself.
    for name in ("son.pdf", "igce.pdf"):
        assert client.get(f"/api/service/intakes/PROC-2026-0001/documents/{name}", headers=TOKEN).status_code == 404
    # The wizard shows the record as it is; this API's answer changes nothing on disk.
    assert json.loads((pkg / "package.json").read_text())["status"] == "completed"
    (pkg / gone).write_bytes(b"%PDF-1.4 back")
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]["ready"] is True


def test_what_a_generation_found_is_still_reported_when_a_listed_document_is_missing(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    record = json.loads((pkg / "package.json").read_text())
    (pkg / "package.json").write_text(json.dumps({**record, "validation_issues": ["IGCE was not generated."]}))
    (pkg / "igce.pdf").unlink()
    _not_whole(client, issues=("IGCE was not generated.",))


# ── a listed document that is there but cannot be read just now (B2) ────────

CANNOT_READ = {"detail": "A document of this package could not be read just now. Ask again shortly."}


def _fails(monkeypatch: pytest.MonkeyPatch, call: str, times: int | None, error: OSError) -> faults.Fault:
    """Make reading igce.pdf (``open``) or looking at it (``stat``) fail: that often, or always.

    The call underneath is failed, not ``Path.is_file``: from Python 3.13 on
    that answers False to every error, which is what B-N1 is about.
    """
    return faults.fail(monkeypatch, call, faults.named("igce.pdf"), times=times, error=lambda: error)


def _readings(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """How often the documents of a package are looked up: once for every reading that is taken."""
    from app.api.routes import service

    real, taken = service._final_documents, []

    def counted(*args: object) -> object:
        taken.append(1)
        return real(*args)

    monkeypatch.setattr(service, "_final_documents", counted)
    return taken


@pytest.mark.parametrize("method", ["open", "stat"])
@pytest.mark.parametrize("times", [1, 2])
def test_a_document_that_cannot_be_read_once_is_read_again_and_the_package_is_ready(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, method: str, times: int
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    fault, readings = _fails(monkeypatch, method, times, OSError(5, "Input/output error")), _readings(monkeypatch)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    fault.over()
    assert got.status_code == 200 and len(readings) == times + 1
    package = got.json()["package"]
    assert package["ready"] is True and package["status"] == "completed" and package["issues"] == []
    assert [(d["filename"], d["sha256"]) for d in package["documents"]] == [
        (name, hashlib.sha256((pkg / name).read_bytes()).hexdigest()) for name in ("son.pdf", "igce.pdf")]


@pytest.mark.parametrize("method", ["open", "stat"])
@pytest.mark.parametrize("error", [PermissionError(13, "Permission denied"), OSError(5, "Input/output error"),
                                   OSError(116, "Stale file handle")], ids=["EACCES", "EIO", "ESTALE"])
def test_a_document_that_still_cannot_be_read_is_an_error_not_a_failed_package(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, method: str, error: OSError
) -> None:
    from app.api.routes import service

    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    record = (pkg / "package.json").read_bytes()
    fault, readings = _fails(monkeypatch, method, None, error), _readings(monkeypatch)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    # No package is described at all: nothing for the caller to store as this package's state.
    assert (got.status_code, got.json()) == (503, CANNOT_READ)
    assert len(readings) == service.READINGS                # it gives up; it does not go on for ever
    assert (pkg / "package.json").read_bytes() == record
    fault.over()
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]["ready"] is True


def test_a_document_that_went_while_it_was_being_read_is_a_document_that_is_missing(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There when the folder was looked at, gone when it was read: the next reading finds it missing."""
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _two_documents(temp_output_dir)
    real = Path.read_bytes

    def goes(self: Path) -> bytes:
        if self.name == "igce.pdf":
            self.unlink()
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", goes)
    _not_whole(client)


def test_the_document_address_says_so_when_the_folder_cannot_be_looked_at(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _two_documents(temp_output_dir)
    fault = _fails(monkeypatch, "stat", None, OSError(5, "Input/output error"))
    for name in ("son.pdf", "igce.pdf"):
        got = client.get(f"/api/service/intakes/PROC-2026-0001/documents/{name}", headers=TOKEN)
        assert (got.status_code, got.json()) == (503, CANNOT_READ)
    fault.over()
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/igce.pdf", headers=TOKEN).status_code == 200


def test_a_word_original_that_is_missing_does_not_make_the_package_unready(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    """It is not in the set that is handed on."""
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    (pkg / "son.docx").unlink()
    package = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert package["ready"] is True and [d["filename"] for d in package["documents"]] == ["son.pdf", "igce.pdf"]


def test_a_package_that_keeps_what_the_last_attempt_left_says_so_when_a_document_is_missing(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    record = json.loads((pkg / "package.json").read_text())
    (pkg / "package.json").write_text(json.dumps({**record, "last_attempt_failed": True}))
    (pkg / "igce.pdf").unlink()
    package = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert package["ready"] is False and package["documents"] == [] and package["status"] == "failed"
    assert package["last_attempt_failed"] is True


# ── an entry for a document of this package that cannot be handed on (B5) ───

HERE = "/api/files/packages/pkg-PROC-2026-0001/"


@pytest.mark.parametrize("entry", [
    _doc("igce.pdf", "/api/files/packages/pkg-OTHER/igce.pdf", name="IGCE"),
    _doc("igce.pdf", "/api/files/sessions/igce.pdf", name="IGCE"),
    _doc("igce.pdf", "/api/files/../igce.pdf", name="IGCE"),
    _doc("igce.pdf", HERE + "sub/igce.pdf", name="IGCE"),
    _doc("igce.pdf", HERE + "son.pdf", name="IGCE"),
    _doc("igce.pdf", "igce.pdf", name="IGCE"),
    {**_doc("igce.pdf", HERE + "igce.pdf", name="IGCE"), "file_type": ""},
    {key: value for key, value in _doc("igce.pdf", HERE + "igce.pdf", name="IGCE").items() if key != "file_type"},
    {**_doc("igce.pdf", HERE + "igce.pdf", name="IGCE"), "download_url": ""},
    {**_doc("igce.pdf", HERE + "igce.pdf"), "name": ""},
    _doc("link.pdf", HERE + "link.pdf", name="IGCE"),
], ids=["another package", "another folder", "above the output folder", "a folder inside", "another name's file",
        "no address under the folder", "no file type", "file type left out", "no address", "no name",
        "a link that leads out"])
def test_a_plain_named_document_that_cannot_be_handed_on_makes_the_package_not_whole(
    client: TestClient, on: None, temp_output_dir: Path, entry: dict
) -> None:
    """It is in the record as a document of this package, and the list without it would be copied as the package."""
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _package(temp_output_dir, documents=[_doc("son.pdf", HERE + "son.pdf", name="Statement of Need"), entry])
    (temp_output_dir.parent / "secret.pdf").write_bytes(SECRET_FILE)
    for folder in (pkg, pkg / "sub", temp_output_dir / "packages" / "pkg-OTHER", temp_output_dir / "sessions",
                   temp_output_dir.parent):
        folder.mkdir(exist_ok=True)
        if not (folder / "igce.pdf").exists():
            (folder / "igce.pdf").write_bytes(b"%PDF-1.4 estimate")
    (pkg / "link.pdf").symlink_to(temp_output_dir.parent / "secret.pdf")
    _not_whole(client)
    for name in ("son.pdf", "igce.pdf", "link.pdf"):
        got = client.get(f"/api/service/intakes/PROC-2026-0001/documents/{name}", headers=TOKEN)
        assert got.status_code == 404 and SECRET_FILE not in got.content


@pytest.mark.parametrize("entry", [
    None, 7, "igce.pdf", [], {}, {"name": "No file"}, {"filename": 7}, {"filename": ""},
    _doc("../../../secret.pdf", HERE + "son.pdf"),
    _doc("sub/inner.pdf", HERE + "sub/inner.pdf"),
    _doc("..", HERE + ".."),
    _doc("package.json", HERE + "package.json"),
    _doc(".pending.json", HERE + ".pending.json"),
    _doc(".hidden.pdf", HERE + ".hidden.pdf"),
    _doc("nul\x00.pdf", HERE + "nul\x00.pdf"),
    _doc("a" * 5000 + ".pdf", HERE + "a" * 5000 + ".pdf"),
    _doc("son.pdf", "/api/files/packages/pkg-OTHER/son.pdf", name="The same name, elsewhere"),
    {**_doc("son.pdf", HERE + "son.pdf", name="The same name, no type"), "file_type": ""},
], ids=["null", "a number", "text", "a list", "empty", "no file name", "a number for a name", "an empty name",
        "a name that climbs", "a name with a folder", "dot-dot", "the record", "the note", "a dot-name", "a NUL",
        "an over-long name", "a name that is served by another entry", "a second entry of a served name"])
def test_an_entry_that_could_be_no_document_of_this_package_is_passed_over_as_before(
    client: TestClient, on: None, temp_output_dir: Path, entry: object
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _package(temp_output_dir,
                   documents=[entry, _doc("son.pdf", HERE + "son.pdf", name="Statement of Need"), entry])
    (pkg / ".hidden.pdf").write_bytes(SECRET_FILE)
    # A note that leaves the package ready: of an attempt that ended long ago and had moved nothing in.
    # (One that cannot be used, "{}" for one, is a publish that says nothing of itself: not ready.)
    (pkg / ".pending.json").write_text(json.dumps({"generation": "0" * 32, "started_at": "2020-01-01T00:00:00+00:00"}))
    package = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert package["ready"] is True and package["status"] == "completed" and package["issues"] == []
    assert [(d["name"], d["filename"]) for d in package["documents"]] == [("Statement of Need", "son.pdf")]
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 200



# ── what cannot be read just now is not what is not there (B-N1) ────────────

def _a_note_of_a_publish_that_moved_a_file_in(pkg: Path) -> None:
    """The note of a publish that died after its first move: the folder holds files of two generations."""
    from datetime import UTC, datetime

    (pkg / ".pending.json").write_text(json.dumps({
        "generation": "the-one-that-died", "intake_id": "PROC-2026-0001", "owner_email": "ann@noaa.gov",
        "started_at": datetime.now(UTC).isoformat(), "publishing": True,
        "before": {"son.pdf": [1, 2, 3], "igce.pdf": None}}))


@pytest.mark.parametrize("times", [1, 2])
def test_a_record_that_cannot_be_read_once_is_read_again_and_the_package_is_ready(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, times: int
) -> None:
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _two_documents(temp_output_dir)
    faults.fail(monkeypatch, "open", lambda p: p.name == "package.json" and p.parent.parent.name == "packages",
                times=times)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert got.status_code == 200 and got.json()["package"]["ready"] is True
    assert [d["filename"] for d in got.json()["package"]["documents"]] == ["son.pdf", "igce.pdf"]


@pytest.mark.parametrize("unread", ["package.json", ".pending.json"])
def test_a_record_or_a_note_that_still_cannot_be_read_is_an_error_and_not_a_package_that_is_not_there(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, unread: str
) -> None:
    """Told "no package", the workflow app would drop what it holds; told "no note", it would copy a mixed folder."""
    from app.api.routes import service

    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    _a_note_of_a_publish_that_moved_a_file_in(pkg)
    as_it_is = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert as_it_is["ready"] is False and as_it_is["documents"] == [] and as_it_is["status"] == "generating"
    kept = {entry.name: entry.read_bytes() for entry in pkg.iterdir()}
    slept: list[float] = []
    monkeypatch.setattr(service.time, "sleep", slept.append)

    fault = faults.fail(monkeypatch, "open", lambda p: p.name == unread and p.parent == pkg)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert (got.status_code, got.json()) == (503, CANNOT_READ)
    assert fault.calls == service.READINGS and slept == [service.PAUSE_SECONDS] * (service.READINGS - 1)
    for name in ("son.pdf", "igce.pdf"):
        sent = client.get(f"/api/service/intakes/PROC-2026-0001/documents/{name}", headers=TOKEN)
        assert (sent.status_code, sent.json()) == (503, CANNOT_READ)
    fault.over()
    assert {entry.name: entry.read_bytes() for entry in pkg.iterdir()} == kept
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"] == as_it_is


@pytest.mark.parametrize("error", [OSError(5, "Input/output error"), OSError(116, "Stale file handle"),
                                   PermissionError(13, "Permission denied")], ids=["EIO", "ESTALE", "EACCES"])
def test_a_file_a_stale_note_speaks_of_that_cannot_be_looked_at_does_not_make_the_package_failed(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    """A publish that moved nothing left its note; one look at a file that fails must not read as "moved in"."""
    from app.api.routes import packages

    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    (pkg / ".pending.json").write_text(json.dumps({
        "generation": "the-one-that-died", "intake_id": "PROC-2026-0001", "owner_email": "ann@noaa.gov",
        "started_at": "2026-12-01T00:00:00+00:00", "publishing": True,
        "before": {name: packages._fingerprint(pkg / name) for name in ("son.pdf", "igce.pdf", "new.pdf")}}))
    whole = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]
    assert whole["ready"] is True and whole["last_attempt_failed"] is True
    kept = {entry.name: entry.read_bytes() for entry in pkg.iterdir()}

    fault = faults.fail(monkeypatch, "lstat", lambda p: p == pkg / "igce.pdf", error=lambda: error)
    got = client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN)
    assert (got.status_code, got.json()) == (503, CANNOT_READ)
    with TestClient(client.app):                            # start-up writes nothing down that it does not know
        pass
    assert fault.calls > 0
    fault.over()
    assert {entry.name: entry.read_bytes() for entry in pkg.iterdir()} == kept
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"] == whole


def test_a_name_the_note_speaks_of_that_is_under_a_file_is_a_name_with_nothing_under_it(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    """ENOTDIR says, as ENOENT does, that there is no such file: nothing was moved in under that name."""
    from app.api.routes import packages

    pkg = _two_documents(temp_output_dir)
    assert packages._fingerprint(pkg / "son.pdf" / "inside.pdf") is None
    assert packages._fingerprint(pkg / "not-there.pdf") is None


def test_no_pause_is_made_when_nothing_went_wrong_and_one_before_each_reading_taken_again(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import service

    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    _two_documents(temp_output_dir)
    slept: list[float] = []
    monkeypatch.setattr(service.time, "sleep", slept.append)
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]["ready"] is True
    assert slept == []
    assert 0.01 <= service.PAUSE_SECONDS <= 0.1             # tens of milliseconds: three readings stay well under a second
    for times in (1, 2):
        del slept[:]
        fault = _fails(monkeypatch, "stat", times, OSError(5, "Input/output error"))
        assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"]["ready"] is True
        fault.over()
        assert slept == [service.PAUSE_SECONDS] * times
    del slept[:]
    fault = _fails(monkeypatch, "open", None, OSError(5, "Input/output error"))
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).status_code == 503
    fault.over()
    assert slept == [service.PAUSE_SECONDS] * (service.READINGS - 1)     # none after the last reading


def test_an_intake_that_cannot_be_looked_at_is_not_made_anew(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taken for a reference that is free, what the requestor entered would be written over with an empty intake."""
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is True
    stored = temp_output_dir / "sessions" / "intake-PROC-2026-0001.json"
    entered = {**json.loads(stored.read_text()), "delivery_schedule": "what the requestor entered"}
    stored.write_text(json.dumps(entered))
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == stored)
    got = client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    assert got.status_code == 503 and fault.calls == 1
    assert got.json() == {"detail": "What is stored under that reference could not be read just now. Ask again shortly."}
    assert json.loads(stored.read_text()) == entered
    fault.over()
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is False
    assert json.loads(stored.read_text())["delivery_schedule"] == "what the requestor entered"


def test_a_leftover_package_that_cannot_be_looked_at_is_not_left_beside_a_new_intake(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taken for nothing there, the earlier intake's package would stay and be reported as the new intake's."""
    pkg = _two_documents(temp_output_dir)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == pkg)
    got = client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    assert got.status_code == 503 and fault.calls >= 1
    assert not (temp_output_dir / "sessions" / "intake-PROC-2026-0001.json").exists()
    assert (pkg / "igce.pdf").is_file()
    fault.over()
    assert client.post("/api/service/intakes", json=NEW, headers=TOKEN).json()["created"] is True
    assert not pkg.exists()
    assert client.get("/api/service/intakes/PROC-2026-0001", headers=TOKEN).json()["package"] is None


def test_a_leftover_that_cannot_be_looked_at_once_the_lock_is_held_is_an_error_and_stays(
    client: TestClient, on: None, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import service

    pkg = _two_documents(temp_output_dir)

    def cannot_look(base: Path, package_id: str) -> bool:
        raise OSError(116, "Stale file handle")

    monkeypatch.setattr(service, "_is_package_dir", cannot_look)
    got = client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    assert got.status_code == 503
    assert got.json() == {"detail": "What is stored under that reference could not be read just now. Ask again shortly."}
    assert (pkg / "igce.pdf").is_file() and not (temp_output_dir / "sessions" / "intake-PROC-2026-0001.json").exists()


def test_a_listed_document_that_is_a_link_leading_round_in_a_circle_makes_the_package_not_whole(
    client: TestClient, on: None, temp_output_dir: Path
) -> None:
    """Nothing about it changes by asking again: a document that is not there, not one that cannot be read just now."""
    client.post("/api/service/intakes", json=NEW, headers=TOKEN)
    pkg = _two_documents(temp_output_dir)
    (pkg / "igce.pdf").unlink()
    (pkg / "igce.pdf").symlink_to(pkg / "igce.pdf")
    _not_whole(client)
    assert client.get("/api/service/intakes/PROC-2026-0001/documents/son.pdf", headers=TOKEN).status_code == 404
