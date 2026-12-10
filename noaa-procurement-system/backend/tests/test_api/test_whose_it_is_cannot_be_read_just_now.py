"""A record that could not be read just now is not a record that is not there, for whoever asks.

B-R4: who may see a package, an intake or a quote is decided from its stored
record (``app.identity``). That read took every error of the disk or the
share for "no record": the owner of a package was told that it does not exist
(an administrator, who is not asked for the record, got the 503), the
workflow app was told that its intake does not exist, and a generation that
could not read the earlier record wrote ``generating`` over a package that
was ready. Now only the filesystem saying so makes a record missing; any
other error ends the request with a 503, and nothing is written.

B-R3: the intake shown with a package is read the same way on every Python.

Faults are put on ``os.stat``, ``os.lstat``, the opening of a file or the
listing of a folder (``tests.faults``). Made as in
``test_generation_belongs_to_its_request``, with its stand-in form filler.
"""
import json
import logging
import shutil
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import identity
from app.api.routes import packages
from app.config import get_settings
from tests import faults
from tests.test_api.test_generation_belongs_to_its_request import (
    ADMIN,
    ANN,
    BOB,
    TOKEN,
    _generate,
    _made_by,
    _pkg,
    _record,
    _service_intake,
    _service_package,
    _snapshot,
    out,  # noqa: F401 - the fixture every test here runs under
)

CANNOT_READ = {"detail": "What is stored could not be read just now. Try again shortly."}


def _a_ready_package(client: TestClient, out: Path, ref: str = "PROC-1") -> tuple[Path, dict]:  # noqa: F811
    _service_intake(client, ref)
    assert _generate(client, ANN, ref).status_code == 200
    good = _service_package(client, ref)
    assert good["ready"] is True and good["documents"]
    return _pkg(out, ref), good


def _intake_file(out: Path, ref: str = "PROC-1") -> Path:  # noqa: F811
    return out / "sessions" / f"intake-{ref}.json"


# ── the reads themselves ────────────────────────────────────────────────────

def test_a_record_is_missing_only_when_the_filesystem_says_so(out: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    settings = get_settings()
    _intake_file(out).write_text(json.dumps({"id": "PROC-1", "owner_email": "ann@noaa.gov"}))
    assert identity.intake_record("PROC-1", settings) == {"id": "PROC-1", "owner_email": "ann@noaa.gov"}
    # As before: nothing there, a folder under the name, what is no record.
    assert identity.intake_record("PROC-2", settings) is None
    _intake_file(out, "FOLDER").mkdir()
    assert identity.intake_record("FOLDER", settings) is None
    for number, content in enumerate((b"", b"{", b"[]", b"\xff\xfe", b"[" * 100_000)):
        _intake_file(out, f"BAD-{number}").write_bytes(content)
        assert identity.intake_record(f"BAD-{number}", settings) is None
    _intake_file(out, "LOOP").symlink_to(_intake_file(out, "LOOP"))
    assert identity.intake_record("LOOP", settings) is None

    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out))
    with pytest.raises(HTTPException) as refused:
        identity.intake_record("PROC-1", settings)
    assert (refused.value.status_code, refused.value.detail) == (503, CANNOT_READ["detail"]) and fault.calls == 1
    with pytest.raises(identity.CannotReadError):
        identity.intake_allowed("PROC-1", "ann@noaa.gov", settings)
    assert identity.intake_record("PROC-2", settings) is None           # the others are read as ever


def test_a_name_is_free_only_when_the_filesystem_says_so(out: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    settings = get_settings()
    folder = _pkg(out, "PROC-1")
    assert identity.is_taken(folder) is False
    assert identity.is_taken(out / "packages" / ("x" * 5000)) is False
    folder.mkdir()
    assert identity.is_taken(folder) is True
    (out / "packages" / "pkg-LINK").symlink_to(out / "nowhere")
    assert identity.is_taken(out / "packages" / "pkg-LINK") is True
    # No record in it: an administrator's to look into, not "nothing there" for whoever asks.
    assert identity.package_allowed("pkg-PROC-1", "ann@noaa.gov", settings) is False
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == folder)
    for ask in (lambda: identity.is_taken(folder),
                lambda: identity.package_allowed("pkg-PROC-1", "ann@noaa.gov", settings),
                lambda: identity.left_behind_by_another("PROC-1", "ann@noaa.gov", settings)):
        with pytest.raises(identity.CannotReadError):
            ask()
    assert fault.calls == 3


def test_quotes_that_cannot_be_listed_are_not_no_quotes_left_behind(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Taken for none, the number was handed over with another person's quotes still filed under it."""
    settings = get_settings()
    quotes = out / "quote-analysis"
    (quotes / "abc123.json").write_text(json.dumps({"id": "abc123", "intake_id": "PR-9", "owner_email": "bob@noaa.gov"}))
    assert identity.left_behind_by_another("PR-9", "ann@noaa.gov", settings) is True
    assert identity.left_behind_by_another("PR-9", "bob@noaa.gov", settings) is False
    assert identity.left_behind_by_another("PR-8", "ann@noaa.gov", settings) is False
    fault = faults.fail(monkeypatch, "listdir", lambda p: p == quotes)
    with pytest.raises(identity.CannotReadError):
        identity.left_behind_by_another("PR-8", "ann@noaa.gov", settings)
    fault.over()
    fault = faults.fail(monkeypatch, "open", lambda p: p == quotes / "abc123.json")
    with pytest.raises(identity.CannotReadError):
        identity.left_behind_by_another("PR-8", "ann@noaa.gov", settings)
    fault.over()
    shutil.rmtree(quotes)
    assert identity.left_behind_by_another("PR-9", "ann@noaa.gov", settings) is False


# ── the wizard: the owner is told of an error, as an administrator is ───────

@pytest.mark.parametrize("address", ["/api/packages/pkg-PROC-1", "/api/packages/pkg-PROC-1/download",
                                     "/api/files/packages/pkg-PROC-1/pkg-PROC-1.zip"])
@pytest.mark.parametrize("who", [ANN, BOB, ADMIN], ids=["the owner", "someone else", "an administrator"])
def test_a_package_whose_record_cannot_be_read_is_an_error_for_whoever_asks(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, address: str, who: dict  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    was = client.get(address, headers=who).status_code
    assert was == (404 if who is BOB else 200)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / "package.json")
    got = client.get(address, headers=who)
    assert got.status_code == 503 and "could not be read just now" in got.json()["detail"] and fault.calls >= 1
    fault.over()
    assert client.get(address, headers=who).status_code == was


def test_the_owner_s_list_passes_over_a_package_whose_record_cannot_be_read(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    _a_ready_package(client, out, "PROC-2")
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / "package.json")
    listed = client.get("/api/packages", headers=ANN)
    assert listed.status_code == 200 and fault.calls >= 1
    assert [p["id"] for p in listed.json()["packages"]] == ["pkg-PROC-2"]


def test_a_package_whose_record_cannot_be_read_is_not_removed_by_its_owner(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Taken for a folder without a record, it was an administrator's to remove; for its owner it "did not exist"."""
    pkg, good = _a_ready_package(client, out)
    before = _snapshot(pkg)
    for who in (ANN, ADMIN):
        fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / "package.json")
        got = client.delete("/api/packages/pkg-PROC-1", headers=who)
        assert got.status_code == 503 and fault.calls >= 1
        fault.over()
        assert _snapshot(pkg) == before and _intake_file(out).is_file()
    assert _service_package(client) == good


def test_an_intake_that_cannot_be_read_is_an_error_for_its_owner(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _a_ready_package(client, out)
    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out))
    for address in ("/api/intake/PROC-1", "/api/estimates/PROC-1"):
        got = client.get(address, headers=ANN)
        assert (got.status_code, got.json()) == (503, CANNOT_READ), address
    asked = _generate(client, ANN, "PROC-1")
    assert (asked.status_code, asked.json()) == (503, CANNOT_READ)
    assert fault.calls == 3
    fault.over()
    assert client.get("/api/intake/PROC-1", headers=ANN).status_code == 200
    assert client.get("/api/intake/PROC-NONE", headers=ANN).status_code == 404


# ── a generation is not started over an earlier record it could not read ────

def test_generating_is_not_written_over_a_ready_record_that_could_not_be_read(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package(client, out)
    before = _snapshot(pkg)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / "package.json")
    for who in (ANN, ADMIN):
        asked = _generate(client, who, "PROC-1")
        assert (asked.status_code, asked.json()) == (503, CANNOT_READ)
    assert fault.calls == 2
    fault.over()
    assert _snapshot(pkg) == before and _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")
    assert _service_package(client) == good
    assert not list((out / "packages" / ".building").glob("pkg-PROC-1-*"))


# ── the workflow app ────────────────────────────────────────────────────────

def test_the_workflow_app_is_told_of_an_error_not_that_its_intake_does_not_exist(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package(client, out)
    stored = _intake_file(out).read_bytes()
    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out))
    name = good["documents"][0]["filename"]
    for address in ("/api/service/intakes/PROC-1", f"/api/service/intakes/PROC-1/documents/{name}"):
        got = client.get(address, headers=TOKEN)
        assert (got.status_code, got.json()) == (503, CANNOT_READ), address
    again = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": "PROC-1", "owner_email": "ann@noaa.gov", "procurement_name": "Laptops",
        "purchase_path": "over_micropurchase"})
    assert (again.status_code, again.json()) == (503, CANNOT_READ)
    assert fault.calls == 3
    fault.over()
    assert _intake_file(out).read_bytes() == stored and _service_package(client) == good
    assert client.get("/api/service/intakes/PROC-NONE", headers=TOKEN).status_code == 404


def test_a_leftover_package_whose_record_cannot_be_read_is_not_decided_on(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Read as "nothing says whose", it was refused as someone else's; the workflow app stores that as final."""
    pkg, _ = _a_ready_package(client, out)
    _intake_file(out).unlink()
    before = _snapshot(pkg)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / "package.json")
    made = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": "PROC-1", "owner_email": "ann@noaa.gov", "procurement_name": "Laptops"})
    assert (made.status_code, made.json()) == (503, CANNOT_READ) and fault.calls == 1
    fault.over()
    assert _snapshot(pkg) == before and not _intake_file(out).exists()


# ── removing a package: what is read after the folder has gone ──────────────

def test_an_intake_that_cannot_be_read_once_its_package_has_gone_stays(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture  # noqa: F811
) -> None:
    """The intake is read again just before it goes. Unread, nothing shows that it is still this package's."""
    pkg, _ = _a_ready_package(client, out)
    stored = _intake_file(out).read_bytes()
    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out), armed=False)
    real = shutil.rmtree

    def removed(path: object, *args: object, **kwargs: object) -> None:
        real(path, *args, **kwargs)
        if Path(str(path)) == pkg:
            fault.armed = True

    monkeypatch.setattr(packages.shutil, "rmtree", removed)
    with caplog.at_level(logging.WARNING):
        got = client.delete("/api/packages/pkg-PROC-1", headers=ANN)
    monkeypatch.setattr(packages.shutil, "rmtree", real)
    fault.over()
    assert got.status_code == 200 and fault.calls == 1
    assert not pkg.exists() and _intake_file(out).read_bytes() == stored
    assert (out / "estimates" / "estimate-PROC-1.json").is_file()


def _a_linked_quote(out: Path) -> tuple[Path, Path]:  # noqa: F811
    """A quote uploaded for the intake, and linked from it. Gives its record and its upload."""
    upload = out.parent / "uploads" / "quotes" / "abc123-quote.pdf"
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes(b"%PDF-1.4 a quote")
    record = out / "quote-analysis" / "abc123.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"quote_id": "abc123", "status": "uploaded", "intake_id": "PROC-1",
                                  "filename": "quote.pdf", "upload_path": str(upload),
                                  "owner_email": "ann@noaa.gov"}))
    intake = json.loads(_intake_file(out).read_text())
    _intake_file(out).write_text(json.dumps({**intake, "quote_id": "abc123"}))
    return record, upload


def test_a_quote_that_cannot_be_read_once_its_package_and_intake_have_gone_stays(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Unread, nothing shows that it was uploaded for this intake: it is left, and the removal has still worked."""
    pkg, _ = _a_ready_package(client, out)
    record, upload = _a_linked_quote(out)
    stored = record.read_bytes()
    fault = faults.fail(monkeypatch, "open", lambda p: p == record)
    got = client.delete("/api/packages/pkg-PROC-1", headers=ANN)
    fault.over()
    assert got.status_code == 200 and fault.calls == 1
    assert not pkg.exists() and not _intake_file(out).exists()
    assert record.read_bytes() == stored and upload.read_bytes() == b"%PDF-1.4 a quote"


def test_a_quote_that_can_be_read_goes_with_its_package_and_intake(client: TestClient, out: Path) -> None:  # noqa: F811
    pkg, _ = _a_ready_package(client, out)
    record, upload = _a_linked_quote(out)
    assert client.delete("/api/packages/pkg-PROC-1", headers=ANN).status_code == 200
    assert not pkg.exists() and not _intake_file(out).exists() and not record.exists() and not upload.exists()


def test_a_folder_is_not_removed_as_one_without_a_record_while_its_record_cannot_be_looked_at(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture  # noqa: F811
) -> None:
    """What is in the file is no record. Whether the file is there is asked next, and that look fails: 503."""
    pkg, _ = _a_ready_package(client, out)
    (pkg / "package.json").write_text("not a record")
    before = _snapshot(pkg)
    fault = faults.fail(monkeypatch, "stat", lambda p: p == pkg / "package.json")
    got = client.delete("/api/packages/pkg-PROC-1", headers=ADMIN)
    fault.over()
    assert (got.status_code, got.json()) == (503, {"detail": packages.CANNOT_READ}) and fault.calls == 1
    assert _snapshot(pkg) == before and _intake_file(out).is_file()
    # The lock was let go. Once the file can be looked at, the folder goes as one whose record cannot be read.
    with caplog.at_level(logging.WARNING):
        assert client.delete("/api/packages/pkg-PROC-1", headers=ADMIN).status_code == 200
    assert "deleting dir only" in caplog.text
    assert not pkg.exists() and _intake_file(out).is_file()


# ── B-R3: the intake shown with a package ───────────────────────────────────

def test_the_intake_shown_with_a_package_is_read_without_asking_first_whether_it_is_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Asked with ``exists()``: a look that failed was a 500 on one Python and "the intake is gone" on the other."""
    pkg, _ = _a_ready_package(client, out)
    record = _record(pkg)
    intake = json.loads(_intake_file(out).read_text())
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _intake_file(out))
    assert packages._read_intake(record, out) == intake
    shown = client.get("/api/packages/pkg-PROC-1", headers=ADMIN)
    assert shown.status_code == 200
    assert [p["id"] for p in client.get("/api/packages", headers=ADMIN).json()["packages"]] == ["pkg-PROC-1"]
    fault.over()
    assert client.get("/api/packages/pkg-PROC-1", headers=ADMIN).json() == shown.json()


def test_an_intake_that_cannot_be_read_is_shown_as_none_with_the_package_and_logged(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    record = _record(pkg)
    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out))
    with caplog.at_level(logging.WARNING, logger="app.api.routes.packages"):
        assert packages._read_intake(record, out) is None
        assert client.get("/api/packages/pkg-PROC-1", headers=ADMIN).status_code == 200
    assert fault.calls == 2
    assert len([r for r in caplog.records if "Couldn't read intake PROC-1 (OSError)" in r.getMessage()]) == 2
    fault.over()
    caplog.clear()
    _intake_file(out).unlink()
    with caplog.at_level(logging.WARNING, logger="app.api.routes.packages"):
        assert packages._read_intake(record, out) is None       # gone: nothing to say
    assert not caplog.records
