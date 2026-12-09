"""A requisition number that changes hands by a route other than the wizard.

The wizard refuses a number that still has someone else's package or quotes
under it. The service API creates intakes too, and an administrator can set one
up for anybody: neither may hand the earlier person's records to the new
holder, show the new holder's data to the earlier person, or destroy the
earlier person's only copy.

Everything here happens inside pytest's temporary directory: the ``out``
fixture checks where OUTPUT_DIR points before any test sends anything.
"""
import io
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
SECRET = "s3cret-test-token-0123456789-abcdefgh"
TOKEN = {"X-Service-Token": SECRET}
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
TAKEN = {"detail": "That requisition number is already in use."}
LEFT = {"detail": "That reference still has a package or quotes under it that are not known to be this owner's."}
ANNS_DOC = b"%PDF-1.4 ann's own"


@pytest.fixture(autouse=True)
def out(monkeypatch: pytest.MonkeyPatch, example_defaults: Path, temp_output_dir: Path, tmp_path: Path) -> Path:
    """Sign-in and the service API on; the output directory, shown to be pytest's own."""
    s = get_settings()
    base = Path(s.OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    assert tmp_path.resolve() in Path(s.UPLOAD_DIR).resolve().parents, "not a pytest temp dir"
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    return temp_output_dir


def _package(out: Path, intake_id: str, **record: object) -> Path:
    pkg = out / "packages" / f"pkg-{intake_id}"
    pkg.mkdir(parents=True)
    (pkg / "doc.pdf").write_bytes(ANNS_DOC)
    (pkg / f"pkg-{intake_id}.zip").write_bytes(b"PK ann's")
    (pkg / "package.json").write_text(json.dumps({
        "id": f"pkg-{intake_id}", "intake_id": intake_id, "requisition_number": intake_id,
        "procurement_name": "Anns Laptops", "status": "completed", "total_amount": 12200.0,
        "documents": [{"name": "Doc", "filename": "doc.pdf", "file_type": "pdf", "file_size": len(ANNS_DOC),
                       "download_url": f"/api/files/packages/pkg-{intake_id}/doc.pdf",
                       "generated_at": "2026-12-01T00:00:00"}],
        "created_at": "2026-12-01T00:00:00", **record}))
    return pkg


def _quote_record(out: Path, quote_id: str, intake_id: str, owner: str | None) -> Path:
    path = out / "quote-analysis" / f"{quote_id}.json"
    record = {"quote_id": quote_id, "status": "uploaded", "intake_id": intake_id, "filename": "q.pdf"}
    if owner:
        record["owner_email"] = owner
    path.write_text(json.dumps(record))
    return path


def _snapshot(out: Path) -> dict[str, bytes | None]:
    """Every file and folder under the output and upload folders (a folder holds None)."""
    paths = [p for base in (out, out.parent / "uploads") for p in base.rglob("*")]
    return {str(p): (p.read_bytes() if p.is_file() else None) for p in paths}


def _service(client: TestClient, ref: str, owner: str):
    return client.post("/api/service/intakes", headers=TOKEN,
                       json={"external_ref": ref, "owner_email": owner, "procurement_name": "Mice"})


def _intake_for(client: TestClient, out: Path, number: str, owner: str) -> None:
    """An administrator sets the number up and hands it to ``owner``."""
    r = client.post("/api/intake", json={"requisition_number": number, "procurement_name": "Mice"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    path = out / "sessions" / f"intake-{number}.json"
    record = json.loads(path.read_text())
    record["owner_email"] = owner
    path.write_text(json.dumps(record))


def _priced_estimate(client: TestClient, intake_id: str, who: dict) -> None:
    assert client.post(f"/api/estimates/{intake_id}/seed", json={}, headers=who).status_code == 200
    line = client.post(f"/api/estimates/{intake_id}/lines", json={"description": "Laptop", "quantity": 2}, headers=who)
    line_id = line.json()["lines"][0]["id"]
    assert client.post(f"/api/estimates/{intake_id}/lines/{line_id}/sources", json=SOURCE,
                       headers=who).status_code == 200


def _analysed_quote(client: TestClient, out: Path, intake_id: str, who: dict, vendor: str) -> str:
    up = client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                     data={"intake_id": intake_id}, headers=who)
    assert up.status_code == 200, up.text
    quote_id = up.json()["id"]
    path = out / "quote-analysis" / f"{quote_id}.json"
    record = json.loads(path.read_text())
    record.update(status="completed", extracted_data={"vendor_name": vendor, "total_amount": 42.0})
    path.write_text(json.dumps(record))
    return quote_id


# ── N1: the service API creates an intake over what an earlier one left ─────

@pytest.mark.parametrize("stamp", [{}, {"owner_email": "ann@noaa.gov"}, {"owner_email": ""}, {"owner_email": 7}],
                         ids=["unstamped", "another person's", "blank owner", "owner not text"])
def test_the_service_api_does_not_take_a_number_with_a_package_that_is_not_the_owners(
    client: TestClient, out: Path, stamp: dict, caplog: pytest.LogCaptureFixture
) -> None:
    pkg = _package(out, "R1", **stamp)
    before = _snapshot(out)
    with caplog.at_level(logging.DEBUG):
        r = _service(client, "R1", "bob@noaa.gov")
    assert (r.status_code, r.json()) == (409, LEFT)
    assert _snapshot(out) == before                         # nothing made, nothing removed
    assert (pkg / "doc.pdf").read_bytes() == ANNS_DOC
    assert not (out / "sessions" / "intake-R1.json").exists()
    # Nothing of it reaches Bob or the workflow app.
    assert client.get("/api/packages/pkg-R1", headers=BOB).status_code == 404
    assert client.get("/api/files/packages/pkg-R1/doc.pdf", headers=BOB).status_code == 404
    assert client.get("/api/service/intakes/R1", headers=TOKEN).status_code == 404
    assert "bob@noaa.gov" not in caplog.text and "ann@noaa.gov" not in caplog.text


@pytest.mark.parametrize("quote_owner", ["ann@noaa.gov", None])
def test_the_service_api_does_not_take_a_number_with_quotes_that_are_not_the_owners(
    client: TestClient, out: Path, quote_owner: str | None
) -> None:
    _quote_record(out, "abcd1234", "R1", quote_owner)
    _quote_record(out, "bbbb1234", "R1", "bob@noaa.gov")     # one of his own does not make the other his
    before = _snapshot(out)
    r = _service(client, "R1", "bob@noaa.gov")
    assert (r.status_code, r.json()) == (409, LEFT)
    assert _snapshot(out) == before


def test_a_refused_create_leaves_the_estimate_and_sourcing_left_under_the_number(
    client: TestClient, out: Path
) -> None:
    """They go when an intake is created; a refusal creates nothing."""
    _package(out, "R1", owner_email="ann@noaa.gov")
    (out / "estimates").mkdir()
    (out / "estimates" / "estimate-R1.json").write_text("{}")
    before = _snapshot(out)
    assert _service(client, "R1", "bob@noaa.gov").status_code == 409
    assert _snapshot(out) == before


def test_the_service_api_starts_clean_over_what_the_same_owner_left(client: TestClient, out: Path) -> None:
    """Everything left is stamped for this owner (however the address was typed): the stale package goes."""
    pkg = _package(out, "R1", owner_email=" Bob@NOAA.gov ")
    quote = _quote_record(out, "abcd1234", "R1", "BOB@noaa.gov")
    r = _service(client, "R1", "bob@noaa.gov")
    assert r.status_code == 200 and r.json()["created"] is True
    assert not pkg.exists()
    assert quote.is_file()                                  # his quote stays his
    assert client.get("/api/service/intakes/R1", headers=TOKEN).json()["package"] is None


@pytest.mark.parametrize("what", ["a link to a folder with no owner on it", "a stray file"])
def test_the_service_api_leaves_a_leftover_that_is_not_a_package_folder(
    client: TestClient, out: Path, tmp_path: Path, what: str
) -> None:
    leftover = out / "packages" / "pkg-R1"
    if what == "a stray file":
        leftover.write_bytes(ANNS_DOC)
    else:
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "keep.pdf").write_bytes(ANNS_DOC)
        leftover.symlink_to(elsewhere, target_is_directory=True)
    before = _snapshot(out)
    assert _service(client, "R1", "bob@noaa.gov").status_code == 409
    assert _snapshot(out) == before and (leftover.is_symlink() or leftover.is_file())


def test_a_package_under_another_number_does_not_stop_a_create(client: TestClient, out: Path) -> None:
    other = _package(out, "R2", owner_email="ann@noaa.gov")
    _quote_record(out, "abcd1234", "R2", "ann@noaa.gov")
    assert _service(client, "R1", "bob@noaa.gov").status_code == 200
    assert (other / "doc.pdf").read_bytes() == ANNS_DOC


def test_the_service_api_does_not_read_an_unstamped_package_for_an_owned_intake(
    client: TestClient, out: Path
) -> None:
    """A package with no owner on it turned up under the intake's number: nothing says it is this owner's."""
    assert _service(client, "R1", "bob@noaa.gov").status_code == 200
    _package(out, "R1")
    got = client.get("/api/service/intakes/R1", headers=TOKEN)
    assert got.status_code == 200 and got.json()["package"] is None
    doc = client.get("/api/service/intakes/R1/documents/doc.pdf", headers=TOKEN)
    assert (doc.status_code, doc.json()) == (404, {"detail": "No package"})


# ── N2: a stale package does not show its old owner the new holder's data ───

def _anns_stale_package_and_bobs_intake(client: TestClient, out: Path) -> None:
    """Ann's package PR-9 outlived her intake; the number is Bob's now, with his quote and a ticked item."""
    assert client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Laptops"},
                       headers=ANN).status_code == 200
    preview = client.get("/api/intake/PR-9/checklist", headers=ANN).json()["entries"]
    outside = [e["key"] for e in preview if e["source"] == "external" and e["applies"]]
    _package(out, "PR-9", owner_email="ann@noaa.gov", checklist=preview)
    assert client.delete("/api/intake/PR-9", headers=ANN).status_code == 200
    _intake_for(client, out, "PR-9", "bob@noaa.gov")
    quote_id = _analysed_quote(client, out, "PR-9", BOB, "Bobs Secret Vendor Inc")
    assert client.put("/api/intake/PR-9", json={"quote_id": quote_id}, headers=BOB).status_code == 200
    tick = client.patch(f"/api/intake/PR-9/checklist/{outside[0]}",
                        json={"provided": True, "note": "bobs private note"}, headers=BOB)
    assert tick.status_code == 200, tick.text


@pytest.mark.parametrize("who", [ANN, ADMIN], ids=["the package's owner", "an administrator"])
def test_a_stale_package_is_shown_without_the_new_holders_intake(client: TestClient, out: Path, who: dict) -> None:
    _anns_stale_package_and_bobs_intake(client, out)
    got = client.get("/api/packages/pkg-PR-9", headers=who)
    assert got.status_code == 200
    assert got.json()["vendor_name"] is None and got.json()["total_amount"] == 12200.0
    assert "Bobs Secret Vendor" not in got.text and "bobs private note" not in got.text
    assert all(entry["status"] != "provided" for entry in got.json()["checklist"])
    listed = client.get("/api/packages", headers=who)
    assert listed.status_code == 200 and "pkg-PR-9" in listed.text
    assert "Bobs Secret Vendor" not in listed.text and "bobs private note" not in listed.text


def test_a_package_still_shows_its_own_intakes_vendor_and_ticks(client: TestClient, out: Path) -> None:
    """The same records with one owner throughout: the merge is as it was."""
    assert client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Laptops"},
                       headers=ANN).status_code == 200
    preview = client.get("/api/intake/PR-9/checklist", headers=ANN).json()["entries"]
    outside = [e["key"] for e in preview if e["source"] == "external" and e["applies"]]
    _package(out, "PR-9", owner_email="Ann@NOAA.gov", checklist=preview)
    quote_id = _analysed_quote(client, out, "PR-9", ANN, "Anns Vendor Inc")
    assert client.put("/api/intake/PR-9", json={"quote_id": quote_id}, headers=ANN).status_code == 200
    assert client.patch(f"/api/intake/PR-9/checklist/{outside[0]}", json={"provided": True, "note": "anns note"},
                        headers=ANN).status_code == 200
    got = client.get("/api/packages/pkg-PR-9", headers=ANN)
    assert got.json()["vendor_name"] == "Anns Vendor Inc" and "anns note" in got.text
    assert "Anns Vendor Inc" in client.get("/api/packages", headers=ANN).text


# ── N6: an intake file that cannot be read is not free for the taking ───────

CORRUPT = '{"id": "R7", "owner_email": "ann@noaa.gov", "purpose": "half writ'


def test_an_unreadable_intake_file_is_not_taken_over(client: TestClient, out: Path) -> None:
    path = out / "sessions" / "intake-R7.json"
    path.write_text(CORRUPT)
    before = _snapshot(out)
    r = client.post("/api/intake", json={"requisition_number": "R7", "procurement_name": "x"}, headers=BOB)
    assert (r.status_code, r.json()) == (409, TAKEN)
    assert _snapshot(out) == before


def test_an_administrator_may_start_an_unreadable_intake_over(client: TestClient, out: Path) -> None:
    (out / "sessions" / "intake-R7.json").write_text(CORRUPT)
    r = client.post("/api/intake", json={"requisition_number": "R7", "procurement_name": "x"}, headers=ADMIN)
    assert r.status_code == 200


def test_with_sign_in_off_an_unreadable_intake_is_started_over_as_before(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    (out / "sessions" / "intake-R7.json").write_text(CORRUPT)
    r = client.post("/api/intake", json={"requisition_number": "R7", "procurement_name": "x"})
    assert r.status_code == 200
    assert json.loads((out / "sessions" / "intake-R7.json").read_text())["procurement_name"] == "x"


# ── N7: an administrator deleting a stale package ───────────────────────────

def test_an_administrator_deleting_a_stale_package_leaves_the_new_holders_intake(
    client: TestClient, out: Path
) -> None:
    """An administrator may see both records; they still do not belong together."""
    pkg = _package(out, "PR-9", owner_email="ann@noaa.gov")
    _intake_for(client, out, "PR-9", "bob@noaa.gov")
    quote_id = _analysed_quote(client, out, "PR-9", BOB, "Bobs Vendor Inc")
    assert client.put("/api/intake/PR-9", json={"quote_id": quote_id}, headers=BOB).status_code == 200
    _priced_estimate(client, "PR-9", BOB)
    upload = Path(json.loads((out / "quote-analysis" / f"{quote_id}.json").read_text())["upload_path"])

    assert client.delete("/api/packages/pkg-PR-9", headers=ADMIN).status_code == 200
    assert not pkg.exists()
    assert (out / "sessions" / "intake-PR-9.json").is_file()
    assert client.get("/api/intake/PR-9", headers=BOB).status_code == 200
    assert client.get("/api/estimates/PR-9", headers=BOB).json()["lines"]
    assert client.get(f"/api/quotes/{quote_id}", headers=BOB).status_code == 200
    assert upload.is_file()
