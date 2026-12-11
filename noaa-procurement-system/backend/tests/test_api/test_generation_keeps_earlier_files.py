"""Generating a package never destroys what was there before the new documents exist.

Another person's package under the same number is moved aside, where only an
administrator can reach it. An earlier package of the same person (or one with
no owner on it) stays exactly as it was until the new generation has
succeeded; when generation fails it is still there, ZIP, record and all.
When it succeeds, what it did not make is removed.

Everything here happens inside pytest's temporary directory: the ``out``
fixture checks where OUTPUT_DIR points before any test sends anything.
"""
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import identity
from app.config import get_settings
from tests import faults

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
OLD_DOC, OLD_ZIP, OLD_IGCE = b"%PDF-1.4 the earlier one", b"PK the earlier zip", b"the earlier workbook"
NEW_IGCE, NEW_SUMMARY = b"the new workbook", b"# the new summary"


@pytest.fixture(autouse=True)
def out(monkeypatch: pytest.MonkeyPatch, example_defaults: Path, temp_output_dir: Path, tmp_path: Path) -> Path:
    """Sign-in on; the output directory, shown to be pytest's own."""
    s = get_settings()
    base = Path(s.OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])
    return temp_output_dir


class _Filler:
    """Stands in for the form filler: writes an IGCE and a summary where it is told to, nothing else."""
    fail = False

    def __init__(self, intake_data: dict, output_dir: Path, templates_dir: Path) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def fill_igce(self) -> Path:
        path = self.output_dir / "IGCE-PR-9.xlsx"
        path.write_bytes(NEW_IGCE)
        return path

    def create_package_summary(self) -> Path:
        if self.fail:
            raise RuntimeError("the last document could not be made")
        path = self.output_dir / "PACKAGE_SUMMARY.md"
        path.write_bytes(NEW_SUMMARY)
        return path

    def __getattr__(self, name: str):
        if name.startswith("fill_"):
            return lambda: None
        raise AttributeError(name)


class _FailingFiller(_Filler):
    fail = True


@pytest.fixture
def works(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", _Filler)


@pytest.fixture
def fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", _FailingFiller)


def _intake(client: TestClient, out: Path, owner: str | None, who: dict | None) -> None:
    """Intake PR-9 with a priced estimate, belonging to ``owner``."""
    r = client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Laptops"}, headers=who)
    assert r.status_code == 200, r.text
    if owner is not None:
        path = out / "sessions" / "intake-PR-9.json"
        record = json.loads(path.read_text())
        record["owner_email"] = owner
        path.write_text(json.dumps(record))
    assert client.post("/api/estimates/PR-9/seed", json={}, headers=who).status_code == 200
    line = client.post("/api/estimates/PR-9/lines", json={"description": "Laptop", "quantity": 2}, headers=who)
    line_id = line.json()["lines"][0]["id"]
    assert client.post(f"/api/estimates/PR-9/lines/{line_id}/sources", json=SOURCE, headers=who).status_code == 200


def _earlier(out: Path, **record: object) -> Path:
    """A finished package pkg-PR-9 from an earlier generation."""
    pkg = out / "packages" / "pkg-PR-9"
    pkg.mkdir(parents=True)
    (pkg / "doc.pdf").write_bytes(OLD_DOC)
    (pkg / "IGCE-PR-9.xlsx").write_bytes(OLD_IGCE)       # the name the new generation writes too
    (pkg / "pkg-PR-9.zip").write_bytes(OLD_ZIP)
    (pkg / "package.json").write_text(json.dumps({
        "id": "pkg-PR-9", "intake_id": "PR-9", "requisition_number": "PR-9", "procurement_name": "Laptops",
        "status": "completed", "documents": [], "created_at": "2026-12-01T00:00:00", **record}))
    return pkg


def _generate(client: TestClient, who: dict | None):
    return client.post("/api/packages/generate", json={"intake_id": "PR-9", "convert_to_pdf": False}, headers=who)


def _record(pkg: Path) -> dict:
    return json.loads((pkg / "package.json").read_text())


def _nothing_half_built(out: Path) -> bool:
    building = out / "packages" / ".building"       # the packages' lock files are kept there too
    return not building.exists() or not any(p.is_dir() for p in building.iterdir())


# ── N3: another person's package is moved aside, not deleted ────────────────

def test_generating_over_another_persons_package_moves_theirs_aside(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    pkg = _earlier(out, owner_email="ann@noaa.gov")
    _intake(client, out, "bob@noaa.gov", ADMIN)

    assert _generate(client, BOB).status_code == 200
    assert sorted(f.name for f in pkg.iterdir()) == [".pending.json", "package.json"]
    assert _record(pkg)["owner_email"] == "bob@noaa.gov"

    kept = list((out / "packages" / ".replaced").iterdir())
    assert len(kept) == 1 and kept[0].name.startswith("pkg-PR-9-")
    assert (kept[0] / "doc.pdf").read_bytes() == OLD_DOC and (kept[0] / "pkg-PR-9.zip").read_bytes() == OLD_ZIP
    assert _record(kept[0])["owner_email"] == "ann@noaa.gov"

    # Only an administrator can reach what was moved aside.
    url = f"/api/files/packages/.replaced/{kept[0].name}/doc.pdf"
    assert client.get(url, headers=BOB).status_code == 404
    assert client.get(url, headers=ANN).status_code == 404
    admin = client.get(url, headers=ADMIN)
    assert admin.status_code == 200 and admin.content == OLD_DOC
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).status_code == 404     # the live one is Bob's now


def test_generating_twice_over_keeps_only_the_copy_moved_aside_last(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second move does not land on the first, and of the two copies only the later one is kept."""
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    monkeypatch.setattr("app.api.routes.packages._stamp", lambda: "20261208T000000000000Z")
    _earlier(out, owner_email="ann@noaa.gov")
    _intake(client, out, "bob@noaa.gov", ADMIN)
    assert _generate(client, BOB).status_code == 200
    first = list((out / "packages" / ".replaced").iterdir())
    assert len(first) == 1 and _record(first[0])["owner_email"] == "ann@noaa.gov"
    # The number goes back to Ann; Bob's package is now the one in the way.
    path = out / "sessions" / "intake-PR-9.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "owner_email": "ann@noaa.gov"}))
    assert _generate(client, ANN).status_code == 200
    kept = list((out / "packages" / ".replaced").iterdir())
    assert len(kept) == 1 and kept[0].name != first[0].name
    assert _record(kept[0])["owner_email"] == "bob@noaa.gov"


def _hand_to(out: Path, owner: str) -> None:
    """The number comes to be that person's: the intake says so from now on."""
    path = out / "sessions" / "intake-PR-9.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "owner_email": owner}))


def test_a_number_that_changes_hands_twice_leaves_one_copy_the_latest(
    client: TestClient, out: Path, works: None
) -> None:
    """Ann, then Bob, then Carol, each with a package made for real: Ann's copy goes when Bob's is moved aside."""
    carol = {"X-User": "carol@noaa.gov"}
    _intake(client, out, "ann@noaa.gov", ADMIN)
    assert _generate(client, ANN).status_code == 200
    pkg = out / "packages" / "pkg-PR-9"
    assert _record(pkg)["status"] == "completed" and _record(pkg)["owner_email"] == "ann@noaa.gov"
    assert not (out / "packages" / ".replaced").exists()

    _hand_to(out, "bob@noaa.gov")
    assert _generate(client, BOB).status_code == 200
    first = list((out / "packages" / ".replaced").iterdir())
    assert len(first) == 1 and _record(first[0])["owner_email"] == "ann@noaa.gov"
    assert (first[0] / "IGCE-PR-9.xlsx").read_bytes() == NEW_IGCE       # whole, with its documents
    assert _record(pkg)["status"] == "completed" and _record(pkg)["owner_email"] == "bob@noaa.gov"

    _hand_to(out, "carol@noaa.gov")
    assert _generate(client, carol).status_code == 200
    kept = list((out / "packages" / ".replaced").iterdir())
    assert len(kept) == 1 and kept[0].name != first[0].name
    assert _record(kept[0])["owner_email"] == "bob@noaa.gov" and _record(kept[0])["status"] == "completed"
    assert (kept[0] / "IGCE-PR-9.xlsx").read_bytes() == NEW_IGCE
    assert not first[0].exists()                                        # Ann's only copy has gone
    assert _record(pkg)["status"] == "completed" and _record(pkg)["owner_email"] == "carol@noaa.gov"
    assert _nothing_half_built(out)


def test_a_place_aside_that_cannot_be_looked_at_is_not_taken_to_be_free(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The move would land on whatever is there. 503, with the earlier package where it was and nothing started."""
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    monkeypatch.setattr("app.api.routes.packages._stamp", lambda: "20261208T000000000000Z")
    pkg = _earlier(out, owner_email="ann@noaa.gov")
    _intake(client, out, "bob@noaa.gov", ADMIN)
    fault = faults.fail(monkeypatch, "lstat", faults.named("pkg-PR-9-20261208T000000000000Z"))
    answer = _generate(client, BOB)
    assert answer.status_code == 503 and fault.calls == 1
    fault.over()
    assert _record(pkg)["owner_email"] == "ann@noaa.gov" and (pkg / "doc.pdf").read_bytes() == OLD_DOC
    assert not (pkg / ".pending.json").exists()
    assert list((out / "packages" / ".replaced").iterdir()) == []
    # The lock was let go: the same request then goes through.
    assert _generate(client, BOB).status_code == 200
    assert len(list((out / "packages" / ".replaced").iterdir())) == 1


@pytest.mark.parametrize("name", [".replaced", ".building"])
def test_the_folders_beside_the_packages_are_not_packages(
    client: TestClient, out: Path, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    aside = out / "packages" / name / "pkg-PR-9-20261208T000000000000Z"
    aside.mkdir(parents=True)
    (aside / "doc.pdf").write_bytes(OLD_DOC)
    (aside / "package.json").write_text(json.dumps({"id": "pkg-PR-9", "intake_id": "PR-9",
                                                    "owner_email": "ann@noaa.gov"}))
    # Even with a record of its own, planted to make it look like Ann's package.
    (out / "packages" / name / "package.json").write_text(json.dumps({
        "id": name, "intake_id": "PR-9", "requisition_number": "PR-9", "procurement_name": "x",
        "status": "completed", "documents": [], "created_at": "2026-12-01T00:00:00", "owner_email": "ann@noaa.gov"}))
    s = get_settings()
    assert not identity.package_allowed(name, "ann@noaa.gov", s)
    assert identity.package_record(name, s) is None
    for who in (ANN, BOB, ADMIN):
        assert client.get(f"/api/packages/{name}", headers=who).status_code == 404
        assert client.get(f"/api/packages/{name}/download", headers=who).status_code == 404
        assert client.delete(f"/api/packages/{name}", headers=who).status_code == 404
        assert client.get("/api/packages", headers=who).json()["total"] == 0
    for who in (ANN, BOB):
        assert client.get(f"/api/files/packages/{name}/{aside.name}/doc.pdf", headers=who).status_code == 404
        assert client.get(f"/api/files/packages/{name}/package.json", headers=who).status_code == 404
    assert (aside / "doc.pdf").read_bytes() == OLD_DOC
    # With sign-in off the one user is not offered it as a package to delete either.
    monkeypatch.setattr(s, "IDENTITY_HEADER", None)
    assert client.delete(f"/api/packages/{name}").status_code == 404
    assert client.get("/api/packages").json()["total"] == 0
    assert (aside / "doc.pdf").read_bytes() == OLD_DOC


# ── N4: nothing earlier is removed before the new generation has succeeded ──

@pytest.mark.parametrize("stamp", [{}, {"owner_email": "ann@noaa.gov"}], ids=["no owner on it yet", "the same owner's"])
def test_a_failed_generation_leaves_the_earlier_package_and_zip(
    client: TestClient, out: Path, fails: None, stamp: dict
) -> None:
    _intake(client, out, None, ANN)
    pkg = _earlier(out, **stamp)
    before = _record(pkg)
    assert _generate(client, ANN).status_code == 200
    # The record is the earlier one again, as it was (no owner is put on it by
    # an attempt that made nothing), with a note that the last attempt failed.
    after = _record(pkg)
    assert after.pop("last_attempt_failed") is True
    assert after.pop("last_attempt_at") and after.pop("last_attempt_error")
    assert after == before
    assert (pkg / "doc.pdf").read_bytes() == OLD_DOC
    assert (pkg / "IGCE-PR-9.xlsx").read_bytes() == OLD_IGCE     # not half replaced either
    assert (pkg / "pkg-PR-9.zip").read_bytes() == OLD_ZIP
    assert not (pkg / "PACKAGE_SUMMARY.md").exists()
    assert _nothing_half_built(out)
    got = client.get("/api/packages/pkg-PR-9/download", headers=ANN)
    assert got.status_code == 200 and got.content == OLD_ZIP


def test_the_note_of_a_failed_attempt_on_a_ready_package_names_the_error_by_its_type_and_not_by_its_text(
    client: TestClient, out: Path, fails: None
) -> None:
    """The error is none of the application's own: its text can repeat what the documents were made from."""
    _intake(client, out, None, ANN)
    pkg = _earlier(out, owner_email="ann@noaa.gov")
    assert _generate(client, ANN).status_code == 200
    after = _record(pkg)
    assert after["status"] == "completed" and after["last_attempt_failed"] is True
    assert after["last_attempt_error"] == "The documents could not be made (RuntimeError)."
    assert "the last document could not be made" not in json.dumps(after)


def test_the_first_generation_for_an_owner_clears_an_unowned_folder_only_after_it_succeeds(
    client: TestClient, out: Path, works: None
) -> None:
    _intake(client, out, None, ANN)
    pkg = _earlier(out)
    assert _generate(client, ANN).status_code == 200
    record = _record(pkg)
    assert record["status"] == "completed" and record["owner_email"] == "ann@noaa.gov"
    assert sorted(f.name for f in pkg.iterdir()) == [
        "IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md", "package.json", "pkg-PR-9.zip"]
    assert (pkg / "IGCE-PR-9.xlsx").read_bytes() == NEW_IGCE
    assert _nothing_half_built(out)


def test_what_a_successful_generation_records_is_where_the_files_are(
    client: TestClient, out: Path, works: None
) -> None:
    _intake(client, out, None, ANN)
    assert _generate(client, ANN).status_code == 200
    pkg = out / "packages" / "pkg-PR-9"
    record = _record(pkg)
    assert record["status"] == "completed"
    urls = {d["filename"]: d["download_url"] for d in record["documents"]}
    assert urls == {"IGCE-PR-9.xlsx": "/api/files/packages/pkg-PR-9/IGCE-PR-9.xlsx",
                    "PACKAGE_SUMMARY.md": "/api/files/packages/pkg-PR-9/PACKAGE_SUMMARY.md"}
    assert client.get(urls["IGCE-PR-9.xlsx"], headers=ANN).content == NEW_IGCE
    assert {d["filename"]: d["file_size"] for d in record["documents"]} == {
        "IGCE-PR-9.xlsx": len(NEW_IGCE), "PACKAGE_SUMMARY.md": len(NEW_SUMMARY)}
    with zipfile.ZipFile(pkg / "pkg-PR-9.zip") as zf:
        assert sorted(zf.namelist()) == ["IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md"]
        assert zf.read("IGCE-PR-9.xlsx") == NEW_IGCE
    assert _nothing_half_built(out)


def test_generating_again_for_the_same_owner_leaves_only_what_it_made(
    client: TestClient, out: Path, works: None
) -> None:
    """A file the new generation does not make is no longer part of the package: it goes once the new ones are in."""
    _intake(client, out, None, ANN)
    pkg = _earlier(out, owner_email="ann@noaa.gov")
    assert _generate(client, ANN).status_code == 200
    assert _record(pkg)["status"] == "completed"
    assert sorted(f.name for f in pkg.iterdir()) == [
        "IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md", "package.json", "pkg-PR-9.zip"]
    assert (pkg / "IGCE-PR-9.xlsx").read_bytes() == NEW_IGCE
    assert zipfile.ZipFile(pkg / "pkg-PR-9.zip").namelist()


@pytest.mark.parametrize("outcome", ["fails", "works"])
def test_with_sign_in_off_generation_treats_the_earlier_files_the_same_way(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, outcome: str
) -> None:
    request.getfixturevalue(outcome)
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    _intake(client, out, None, None)
    pkg = _earlier(out)
    assert _generate(client, None).status_code == 200
    assert "owner_email" not in _record(pkg)
    if outcome == "fails":
        assert _record(pkg)["status"] == "completed" and _record(pkg)["last_attempt_failed"] is True
        assert (pkg / "doc.pdf").read_bytes() == OLD_DOC
        assert (pkg / "IGCE-PR-9.xlsx").read_bytes() == OLD_IGCE and (pkg / "pkg-PR-9.zip").read_bytes() == OLD_ZIP
    else:
        assert _record(pkg)["status"] == "completed" and (pkg / "IGCE-PR-9.xlsx").read_bytes() == NEW_IGCE
        assert not (pkg / "doc.pdf").exists() and "last_attempt_failed" not in _record(pkg)
    assert not (out / "packages" / ".replaced").exists()
    assert _nothing_half_built(out)


# ── a folder a PDF conversion left beside the documents is no part of the package ──

class _LeavesAFolder(_Filler):
    """A conversion's own folder (.pdf-…) could not be removed: it is still there when every document is made."""

    def create_package_summary(self) -> Path:
        left = self.output_dir / ".pdf-left"
        left.mkdir()
        (left / "late.pdf").write_bytes(b"%PDF-1.4 written late")
        (self.output_dir / ".PR-9-notes.txt").write_bytes(b"a file, as a document of a number that starts with a dot")
        return super().create_package_summary()


def test_a_folder_a_pdf_conversion_left_is_never_published_into_the_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It was moved in with the documents: a folder in the package that no record lists."""
    from app.api.routes import packages

    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", _LeavesAFolder)
    pkg = out / "packages" / "pkg-PR-9"
    notes: list[dict] = []
    real = packages._publish

    def publish(staging: Path, package_dir: Path, moved: list[str]) -> None:
        assert (staging / ".pdf-left" / "late.pdf").exists()        # it is there to be moved
        notes.append(json.loads((package_dir / ".pending.json").read_text()))
        real(staging, package_dir, moved)

    monkeypatch.setattr(packages, "_publish", publish)
    _intake(client, out, None, ANN)
    assert _generate(client, ANN).status_code == 200
    # A file whose name starts with a dot goes in as before: only a folder is left out.
    assert sorted(f.name for f in pkg.iterdir()) == [
        ".PR-9-notes.txt", "IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md", "package.json", "pkg-PR-9.zip"]
    assert _record(pkg)["status"] == "completed"
    # Nor is it among the names the note says are about to be moved in.
    assert len(notes) == 1 and sorted(notes[0]["before"]) == [
        ".PR-9-notes.txt", "IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md", "pkg-PR-9.zip"]
    assert _nothing_half_built(out)

    # Generated again, with the folder still made each time: the package stays free of it.
    assert _generate(client, ANN).status_code == 200
    assert not (pkg / ".pdf-left").exists() and _record(pkg)["status"] == "completed"
