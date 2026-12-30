"""Who owns a record is decided by the record, not by whoever touched it last."""
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import identity
from app.config import get_settings

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
NEW = {"requisition_number": "PR-9", "procurement_name": "Laptops"}


@pytest.fixture
def identity_on(monkeypatch: pytest.MonkeyPatch, example_defaults: Path) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])


def _upload(client: TestClient, intake_id: str | None, who: dict | None) -> str:
    r = client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                    data={"intake_id": intake_id} if intake_id else {}, headers=who or {})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _quote(output_dir: Path, quote_id: str) -> dict:
    return json.loads((output_dir / "quote-analysis" / f"{quote_id}.json").read_text())


def _intake(output_dir: Path, intake_id: str = "PR-9") -> dict:
    return json.loads((output_dir / "sessions" / f"intake-{intake_id}.json").read_text())


# ── I2 ──────────────────────────────────────────────────────────────────────

def test_an_administrator_starting_an_intake_over_leaves_it_with_its_owner(
    client: TestClient, temp_output_dir: Path, identity_on: None
) -> None:
    assert client.post("/api/intake", json=NEW, headers=ANN).status_code == 200
    again = client.post("/api/intake", json=NEW, headers=ADMIN)
    assert again.status_code == 200 and again.json()["data"]["owner_email"] == "ann@noaa.gov"
    assert _intake(temp_output_dir)["owner_email"] == "ann@noaa.gov"
    assert client.get("/api/intake/PR-9", headers=ANN).status_code == 200
    assert [i["id"] for i in client.get("/api/intake", headers=ANN).json()["intakes"]] == ["PR-9"]


def test_an_administrators_own_new_intake_is_theirs(
    client: TestClient, temp_output_dir: Path, identity_on: None
) -> None:
    assert client.post("/api/intake", json=NEW, headers=ADMIN).json()["data"]["owner_email"] == "admin@noaa.gov"
    assert _intake(temp_output_dir)["owner_email"] == "admin@noaa.gov"


def test_a_quote_uploaded_for_an_intake_belongs_to_the_intakes_owner(
    client: TestClient, temp_output_dir: Path, identity_on: None
) -> None:
    assert client.post("/api/intake", json=NEW, headers=ANN).status_code == 200
    quote_id = _upload(client, "PR-9", ADMIN)
    assert _quote(temp_output_dir, quote_id)["owner_email"] == "ann@noaa.gov"
    assert client.get(f"/api/quotes/{quote_id}", headers=ANN).status_code == 200
    listed = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=ANN).json()
    assert [q["quote_id"] for q in listed["quotes"]] == [quote_id]
    assert client.put("/api/intake/PR-9", json={"quote_id": quote_id}, headers=ANN).status_code == 200
    assert client.get(f"/api/quotes/{quote_id}", headers=BOB).status_code == 404


def test_a_quote_uploaded_for_no_intake_belongs_to_the_uploader(
    client: TestClient, temp_output_dir: Path, identity_on: None
) -> None:
    assert _quote(temp_output_dir, _upload(client, None, BOB))["owner_email"] == "bob@noaa.gov"


def test_with_sign_in_off_an_owner_already_on_the_record_is_kept(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    """The service API gives intakes an owner whether or not sign-in is on."""
    assert client.post("/api/intake", json=NEW).status_code == 200
    record = _intake(temp_output_dir)
    assert record.get("owner_email") is None                # nobody is signed in: no owner
    record["owner_email"] = "ann@noaa.gov"
    (temp_output_dir / "sessions" / "intake-PR-9.json").write_text(json.dumps(record))
    quote_id = _upload(client, "PR-9", None)
    assert _quote(temp_output_dir, quote_id)["owner_email"] == "ann@noaa.gov"
    assert client.post("/api/intake", json=NEW).status_code == 200
    assert _intake(temp_output_dir)["owner_email"] == "ann@noaa.gov"


def test_with_sign_in_off_a_quote_has_no_owner_field(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    """As the intake does: an owner is written only when there is one."""
    assert client.post("/api/intake", json=NEW).status_code == 200
    assert "owner_email" not in _quote(temp_output_dir, _upload(client, "PR-9", None))
    assert "owner_email" not in _quote(temp_output_dir, _upload(client, None, None))


# ── I5 ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("number", ["", "..", ".", "a\x00b", "a\\b"])
def test_a_number_that_cannot_be_an_id_is_refused(
    client: TestClient, temp_output_dir: Path, example_defaults: Path, number: str
) -> None:
    r = client.post("/api/intake", json={"requisition_number": number, "procurement_name": "Laptops"})
    assert r.status_code == 422
    assert list((temp_output_dir / "sessions").iterdir()) == []


def test_an_empty_number_is_refused_with_sign_in_on(
    client: TestClient, temp_output_dir: Path, identity_on: None
) -> None:
    r = client.post("/api/intake", json={"requisition_number": "", "procurement_name": "Laptops"}, headers=BOB)
    assert r.status_code == 422
    assert not (temp_output_dir / "sessions" / "intake-.json").exists()


def test_numbers_that_were_always_usable_still_are(
    client: TestClient, temp_output_dir: Path, example_defaults: Path
) -> None:
    for number, intake_id in (("PR 9/a", "PR-9-a"), ("PR#9 (rev 2)", "PR#9-(rev-2)"), (" ", "-")):
        r = client.post("/api/intake", json={"requisition_number": number, "procurement_name": "Laptops"})
        assert (r.status_code, r.json()["id"]) == (200, intake_id)


@pytest.mark.parametrize("named", [{}, {"intake_id": ""}, {"intake_id": None}, {"intake_id": 0}, {"intake_id": ["PR-9"]}])
def test_a_package_that_names_no_intake_is_for_administrators(
    client: TestClient, temp_output_dir: Path, identity_on: None, named: dict
) -> None:
    """Even for the owner of an intake whose id is the empty string (older data could hold one)."""
    (temp_output_dir / "sessions" / "intake-.json").write_text(json.dumps({
        "id": "", "requisition_number": "", "procurement_name": "x", "status": "draft",
        "created_at": "2026-12-01T00:00:00", "updated_at": "2026-12-01T00:00:00", "owner_email": "bob@noaa.gov"}))
    pkg = temp_output_dir / "packages" / "pkg-OLD"
    pkg.mkdir()
    (pkg / "doc.pdf").write_bytes(b"%PDF-1.4 x")
    (pkg / "package.json").write_text(json.dumps({
        "id": "pkg-OLD", "requisition_number": "OLD", "procurement_name": "Old", "status": "completed",
        "documents": [], "created_at": "2026-12-01T00:00:00", **named}))
    settings = get_settings()
    assert not identity.package_allowed("pkg-OLD", "bob@noaa.gov", settings)
    assert identity.package_allowed("pkg-OLD", "admin@noaa.gov", settings)
    assert client.get("/api/files/packages/pkg-OLD/doc.pdf", headers=BOB).status_code == 404
    assert client.get("/api/packages", headers=BOB).json()["total"] == 0
    assert client.delete("/api/packages/pkg-OLD", headers=BOB).status_code == 404
    assert client.get("/api/files/packages/pkg-OLD/doc.pdf", headers=ADMIN).status_code == 200
