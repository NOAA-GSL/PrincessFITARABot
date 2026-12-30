"""Ways one signed-in person could reach another person's quotes and packages."""
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
TAKEN = {"detail": "That requisition number is already in use."}


@pytest.fixture(autouse=True)
def identity_on(monkeypatch: pytest.MonkeyPatch, example_defaults: Path) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])


def _intake(client: TestClient, number: str, who: dict) -> None:
    r = client.post("/api/intake", json={"requisition_number": number, "procurement_name": "Laptops"}, headers=who)
    assert r.status_code == 200, r.text


def _quote(client: TestClient, output_dir: Path, intake_id: str, who: dict) -> str:
    """An analysed quote with one priced item, uploaded for ``intake_id``."""
    up = client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                     data={"intake_id": intake_id}, headers=who)
    assert up.status_code == 200, up.text
    quote_id = up.json()["id"]
    path = output_dir / "quote-analysis" / f"{quote_id}.json"
    record = json.loads(path.read_text())
    record.update(status="completed", extracted_data={
        "vendor_name": "Secret Vendor Inc", "total_amount": 99.0,
        "line_items": [{"description": "Secret item", "quantity": 1, "unit_price": 99.0, "total": 99.0}]})
    path.write_text(json.dumps(record))
    return quote_id


def _package_dir(output_dir: Path, intake_id: str, **record: object) -> Path:
    pkg = output_dir / "packages" / f"pkg-{intake_id}"
    pkg.mkdir(parents=True)
    (pkg / "doc.pdf").write_bytes(b"%PDF-1.4 x")
    (pkg / f"pkg-{intake_id}.zip").write_bytes(b"PK")
    if record.pop("with_record", True):
        (pkg / "package.json").write_text(json.dumps({
            "id": f"pkg-{intake_id}", "intake_id": intake_id, "requisition_number": intake_id,
            "procurement_name": "Laptops", "status": "completed", "documents": [],
            "created_at": "2026-12-01T00:00:00", **record}))
    return pkg


def _priced_estimate(client: TestClient, intake_id: str, who: dict) -> None:
    assert client.post(f"/api/estimates/{intake_id}/seed", json={}, headers=who).status_code == 200
    line = client.post(f"/api/estimates/{intake_id}/lines", json={"description": "Laptop", "quantity": 2}, headers=who)
    line_id = line.json()["lines"][0]["id"]
    assert client.post(f"/api/estimates/{intake_id}/lines/{line_id}/sources", json=SOURCE,
                       headers=who).status_code == 200


def _stored(output_dir: Path, intake_id: str) -> dict:
    return json.loads((output_dir / "sessions" / f"intake-{intake_id}.json").read_text())


# ── C2: another person's quote ──────────────────────────────────────────────

def test_an_intake_cannot_be_linked_to_someone_elses_quote(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    _intake(client, "PR-10", BOB)
    anns = _quote(client, temp_output_dir, "PR-9", ANN)
    r = client.put("/api/intake/PR-10", json={"quote_id": anns}, headers=BOB)
    assert r.status_code == 404
    assert _stored(temp_output_dir, "PR-10").get("quote_id") is None
    assert "Secret" not in client.get("/api/intake/PR-10", headers=BOB).text
    # Her own link, and sending it again with other changes, still work.
    assert client.put("/api/intake/PR-9", json={"quote_id": anns}, headers=ANN).status_code == 200
    assert client.put("/api/intake/PR-9", json={"quote_id": anns, "purpose": "x"}, headers=ANN).status_code == 200
    assert _stored(temp_output_dir, "PR-9")["quote_id"] == anns


def test_an_estimate_cannot_be_seeded_from_someone_elses_quote(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    _intake(client, "PR-10", BOB)
    anns = _quote(client, temp_output_dir, "PR-9", ANN)
    r = client.post("/api/estimates/PR-10/seed", json={"quote_id": anns}, headers=BOB)
    assert r.status_code == 404 and "Secret" not in r.text
    assert client.get("/api/estimates/PR-10", headers=BOB).status_code == 404       # nothing was created
    ok = client.post("/api/estimates/PR-9/seed", json={"quote_id": anns}, headers=ANN)
    assert ok.status_code == 200 and ok.json()["lines"][0]["description"] == "Secret item"


def test_deleting_a_package_leaves_a_quote_that_belongs_to_another_intake(
    client: TestClient, temp_output_dir: Path
) -> None:
    _intake(client, "PR-9", ANN)
    _intake(client, "PR-10", BOB)
    anns = _quote(client, temp_output_dir, "PR-9", ANN)
    bobs = _quote(client, temp_output_dir, "PR-10", BOB)
    anns_file = temp_output_dir / "quote-analysis" / f"{anns}.json"
    anns_pdf = Path(json.loads(anns_file.read_text())["upload_path"])
    before = anns_file.read_bytes()
    # A link that got onto Bob's intake some other way (an older record, say).
    record = _stored(temp_output_dir, "PR-10")
    record["quote_id"] = anns
    (temp_output_dir / "sessions" / "intake-PR-10.json").write_text(json.dumps(record))
    _package_dir(temp_output_dir, "PR-10")

    assert client.delete("/api/packages/pkg-PR-10", headers=BOB).status_code == 200
    assert anns_file.read_bytes() == before and anns_pdf.is_file()
    assert client.get(f"/api/quotes/{anns}", headers=ANN).status_code == 200
    assert (temp_output_dir / "quote-analysis" / f"{bobs}.json").is_file()   # not linked, so not touched


def test_deleting_a_package_still_removes_its_own_intakes_quote(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-10", BOB)
    bobs = _quote(client, temp_output_dir, "PR-10", BOB)
    bobs_file = temp_output_dir / "quote-analysis" / f"{bobs}.json"
    bobs_pdf = Path(json.loads(bobs_file.read_text())["upload_path"])
    assert client.put("/api/intake/PR-10", json={"quote_id": bobs}, headers=BOB).status_code == 200
    _package_dir(temp_output_dir, "PR-10")
    assert client.delete("/api/packages/pkg-PR-10", headers=BOB).status_code == 200
    assert not bobs_file.exists() and not bobs_pdf.exists()
    assert not (temp_output_dir / "sessions" / "intake-PR-10.json").exists()


# ── C3: a package directory without a readable record ───────────────────────

@pytest.mark.parametrize("record", [None, "{not json", "[1, 2]"])
def test_a_package_without_a_readable_record_is_for_administrators(
    client: TestClient, temp_output_dir: Path, record: str | None
) -> None:
    pkg = _package_dir(temp_output_dir, "LOST", with_record=False)
    if record is not None:
        (pkg / "package.json").write_text(record)
    assert client.get("/api/files/packages/pkg-LOST/doc.pdf", headers=BOB).status_code == 404
    assert client.get("/api/packages/pkg-LOST/download", headers=BOB).status_code == 404
    assert client.get("/api/packages/pkg-LOST", headers=BOB).status_code == 404
    assert client.delete("/api/packages/pkg-LOST", headers=BOB).status_code == 404
    assert (pkg / "doc.pdf").is_file()
    assert client.get("/api/files/packages/pkg-LOST/doc.pdf", headers=ADMIN).status_code == 200
    assert client.get("/api/packages/pkg-LOST/download", headers=ADMIN).status_code == 200
    assert client.delete("/api/packages/pkg-LOST", headers=ADMIN).status_code == 200
    assert not pkg.exists()


# ── C4: a requisition number used again ─────────────────────────────────────

def test_generation_stamps_the_intakes_owner_on_the_package(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    _intake(client, "PR-9", ANN)
    _priced_estimate(client, "PR-9", ANN)
    # An administrator generates it: the package is still Ann's.
    r = client.post("/api/packages/generate", json={"intake_id": "PR-9", "convert_to_pdf": False}, headers=ADMIN)
    assert r.status_code == 200, r.text
    record = json.loads((temp_output_dir / "packages" / "pkg-PR-9" / "package.json").read_text())
    assert record["owner_email"] == "ann@noaa.gov"


def test_generating_into_a_directory_left_by_another_owner_removes_their_documents(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    pkg = _package_dir(temp_output_dir, "PR-9", owner_email="ann@noaa.gov")
    (pkg / "Statement_Of_Need-old.pdf").write_bytes(b"%PDF-1.4 ann's")
    _intake(client, "PR-9", ADMIN)
    record = _stored(temp_output_dir, "PR-9")
    record["owner_email"] = "bob@noaa.gov"
    (temp_output_dir / "sessions" / "intake-PR-9.json").write_text(json.dumps(record))
    _priced_estimate(client, "PR-9", BOB)

    r = client.post("/api/packages/generate", json={"intake_id": "PR-9", "convert_to_pdf": False}, headers=BOB)
    assert r.status_code == 200, r.text
    # Bob's record, and the note of the generation it waits for: nothing of Ann's.
    assert sorted(f.name for f in pkg.iterdir()) == [".pending.json", "package.json"]
    assert json.loads((pkg / "package.json").read_text())["owner_email"] == "bob@noaa.gov"
    assert client.get("/api/files/packages/pkg-PR-9/Statement_Of_Need-old.pdf", headers=BOB).status_code == 404


def test_generating_when_the_place_aside_cannot_be_listed_is_503_with_nothing_changed_and_works_the_next_time(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another owner's package has to be moved aside first; under which name is not known just now."""
    from tests import faults

    queued: list[tuple] = []
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: queued.append(a))
    pkg = _package_dir(temp_output_dir, "PR-9", owner_email="ann@noaa.gov")
    (pkg / "Statement_Of_Need-old.pdf").write_bytes(b"%PDF-1.4 ann's")
    _intake(client, "PR-9", ADMIN)
    record = _stored(temp_output_dir, "PR-9")
    record["owner_email"] = "bob@noaa.gov"
    (temp_output_dir / "sessions" / "intake-PR-9.json").write_text(json.dumps(record))
    _priced_estimate(client, "PR-9", BOB)
    aside = temp_output_dir / "packages" / ".replaced"
    before = {f.name: f.read_bytes() for f in pkg.iterdir()}
    assert "Statement_Of_Need-old.pdf" in before and "package.json" in before

    fault = faults.fail(monkeypatch, "listdir", lambda path: path == aside)
    r = client.post("/api/packages/generate", json={"intake_id": "PR-9", "convert_to_pdf": False}, headers=BOB)
    assert r.status_code == 503, r.text
    assert fault.calls >= 1
    # Ann's package is where it was, whole and unchanged: no note of a generation, nothing of Bob's.
    assert {f.name: f.read_bytes() for f in pkg.iterdir()} == before
    assert json.loads((pkg / "package.json").read_text())["owner_email"] == "ann@noaa.gov"
    fault.over()
    assert not aside.exists() or list(aside.iterdir()) == []
    # Nothing was queued: no generation runs for a request that was answered with an error.
    assert queued == []

    r = client.post("/api/packages/generate", json={"intake_id": "PR-9", "convert_to_pdf": False}, headers=BOB)
    assert r.status_code == 200, r.text
    assert len(queued) == 1
    assert sorted(f.name for f in pkg.iterdir()) == [".pending.json", "package.json"]
    assert json.loads((pkg / "package.json").read_text())["owner_email"] == "bob@noaa.gov"
    [moved] = list(aside.iterdir())
    assert {f.name: f.read_bytes() for f in moved.iterdir()} == before


def test_generating_again_for_the_same_owner_keeps_the_directory(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    _intake(client, "PR-9", ANN)
    _priced_estimate(client, "PR-9", ANN)
    pkg = _package_dir(temp_output_dir, "PR-9", owner_email="Ann@NOAA.gov ")
    r = client.post("/api/packages/generate", json={"intake_id": "PR-9", "convert_to_pdf": False}, headers=ANN)
    assert r.status_code == 200, r.text
    assert (pkg / "doc.pdf").is_file()


def test_a_stamped_package_stays_with_its_owner_when_the_number_changes_hands(
    client: TestClient, temp_output_dir: Path
) -> None:
    """Ann's package outlives her intake; the number is then Bob's (an administrator set it up)."""
    _package_dir(temp_output_dir, "PR-9", owner_email="ann@noaa.gov")
    (temp_output_dir / "sessions" / "intake-PR-9.json").write_text(json.dumps({
        "id": "PR-9", "requisition_number": "PR-9", "procurement_name": "Mice", "status": "draft",
        "created_at": "2026-12-02T00:00:00", "updated_at": "2026-12-02T00:00:00", "owner_email": "bob@noaa.gov"}))
    assert client.get("/api/packages/pkg-PR-9", headers=BOB).status_code == 404
    assert client.get("/api/packages/pkg-PR-9/download", headers=BOB).status_code == 404
    assert client.get("/api/files/packages/pkg-PR-9/doc.pdf", headers=BOB).status_code == 404
    assert client.get("/api/packages", headers=BOB).json()["total"] == 0
    assert client.delete("/api/packages/pkg-PR-9", headers=BOB).status_code == 404
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).status_code == 200
    assert client.get("/api/files/packages/pkg-PR-9/doc.pdf", headers=ANN).status_code == 200
    assert client.get("/api/packages/pkg-PR-9", headers=ADMIN).status_code == 200


def test_an_owner_deleting_her_stale_package_leaves_the_new_owners_intake(
    client: TestClient, temp_output_dir: Path
) -> None:
    pkg = _package_dir(temp_output_dir, "PR-9", owner_email="ann@noaa.gov")
    _intake(client, "PR-9", ADMIN)
    record = _stored(temp_output_dir, "PR-9")
    record["owner_email"] = "bob@noaa.gov"
    (temp_output_dir / "sessions" / "intake-PR-9.json").write_text(json.dumps(record))
    bobs = _quote(client, temp_output_dir, "PR-9", BOB)
    assert client.put("/api/intake/PR-9", json={"quote_id": bobs}, headers=BOB).status_code == 200
    assert client.post("/api/estimates/PR-9/seed", json={}, headers=BOB).status_code == 200

    assert client.delete("/api/packages/pkg-PR-9", headers=ANN).status_code == 200
    assert not pkg.exists()
    assert client.get("/api/intake/PR-9", headers=BOB).status_code == 200
    assert client.get("/api/estimates/PR-9", headers=BOB).status_code == 200
    assert client.get(f"/api/quotes/{bobs}", headers=BOB).status_code == 200


def test_an_unstamped_package_follows_the_intakes_owner_as_before(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    _package_dir(temp_output_dir, "PR-9")
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).status_code == 200
    assert client.get("/api/packages/pkg-PR-9", headers=BOB).status_code == 404


def test_a_freed_number_with_a_package_left_behind_cannot_be_taken(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    pkg = _package_dir(temp_output_dir, "PR-9", owner_email="ann@noaa.gov")
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    r = client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Mice"}, headers=BOB)
    assert (r.status_code, r.json()) == (409, TAKEN)
    assert not (temp_output_dir / "sessions" / "intake-PR-9.json").exists()
    assert (pkg / "doc.pdf").is_file()
    assert client.get("/api/files/packages/pkg-PR-9/doc.pdf", headers=BOB).status_code == 404


def test_a_freed_number_with_quotes_left_behind_cannot_be_taken(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    anns = _quote(client, temp_output_dir, "PR-9", ANN)
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    r = client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Mice"}, headers=BOB)
    assert (r.status_code, r.json()) == (409, TAKEN)
    assert client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=BOB).json()["quotes"] == []
    assert client.get(f"/api/quotes/{anns}", headers=BOB).status_code == 404


def test_the_same_answer_as_for_a_number_in_use(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-8", ANN)
    in_use = client.post("/api/intake", json={"requisition_number": "PR-8", "procurement_name": "Mice"}, headers=BOB)
    assert (in_use.status_code, in_use.json()) == (409, TAKEN)


def test_what_was_left_behind_does_not_stop_its_owner_or_an_administrator(
    client: TestClient, temp_output_dir: Path
) -> None:
    _intake(client, "PR-9", ANN)
    _quote(client, temp_output_dir, "PR-9", ANN)
    _package_dir(temp_output_dir, "PR-9", owner_email="ann@noaa.gov")
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    _intake(client, "PR-9", ANN)                      # all of it is provably hers
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    _intake(client, "PR-9", ADMIN)


def test_an_unstamped_package_left_behind_stops_everyone_but_an_administrator(
    client: TestClient, temp_output_dir: Path
) -> None:
    """Nothing says whose it was."""
    _package_dir(temp_output_dir, "PR-9")
    for who in (ANN, BOB):
        r = client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Mice"}, headers=who)
        assert (r.status_code, r.json()) == (409, TAKEN)
    _intake(client, "PR-9", ADMIN)


# ── C5: quotes whose intake is gone ─────────────────────────────────────────

def test_quotes_of_a_deleted_intake_are_not_listed_for_others(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    anns = _quote(client, temp_output_dir, "PR-9", ANN)
    mine = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=ANN).json()
    assert [q["quote_id"] for q in mine["quotes"]] == [anns]
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    r = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=BOB)
    assert (r.status_code, r.json()) == (200, {"quotes": [], "total": 0})
    assert client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=ADMIN).json()["total"] == 1


def test_listing_quotes_does_not_tell_whether_an_intake_exists(client: TestClient, temp_output_dir: Path) -> None:
    _intake(client, "PR-9", ANN)
    _quote(client, temp_output_dir, "PR-9", ANN)
    theirs = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=BOB)
    missing = client.get("/api/quotes", params={"intake_id": "PR-NONE"}, headers=BOB)
    assert (theirs.status_code, theirs.content) == (missing.status_code, missing.content)
    assert theirs.json() == {"quotes": [], "total": 0}


def test_quotes_left_under_a_number_are_not_listed_for_its_next_owner(
    client: TestClient, temp_output_dir: Path
) -> None:
    """An administrator (or the workflow app) may give a freed number to someone else."""
    _intake(client, "PR-9", ANN)
    anns = _quote(client, temp_output_dir, "PR-9", ANN)
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    _intake(client, "PR-9", ADMIN)
    record = _stored(temp_output_dir, "PR-9")
    record["owner_email"] = "bob@noaa.gov"
    (temp_output_dir / "sessions" / "intake-PR-9.json").write_text(json.dumps(record))
    bobs = _quote(client, temp_output_dir, "PR-9", BOB)
    listed = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=BOB).json()
    assert [q["quote_id"] for q in listed["quotes"]] == [bobs] and "Secret" in json.dumps(listed)
    assert listed["total"] == 1
    everything = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=ADMIN).json()
    assert sorted(q["quote_id"] for q in everything["quotes"]) == sorted([anns, bobs])
