"""What the disk could not show just now is not taken for what is not there.

B-N1: the Dockerfile and CI run Python 3.14, where ``Path.is_file()``,
``exists()`` and ``is_dir()`` answer False to ANY error of the filesystem;
before 3.13 some of those errors are raised instead. Decided that way, one
look at a disk or a network share that answered with an error (EIO, ESTALE)
made a record "no package", a note "no generation", a document "missing" and a
good package ``failed``, on one Python and not on the other. "Not there" is
now taken only from the filesystem saying so (ENOENT, ENOTDIR); anything else
is "could not be read just now": an error for whoever asked, the safe side
where something is decided, and never a ``failed`` written into a record.

Every fault here is put on ``os.stat``, ``os.lstat`` or the opening of a file
(``tests.faults``), so that a test says the same on both Pythons.

Made as in ``test_generation_belongs_to_its_request``, with its stand-in form filler.
"""
import json
import os
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes import packages
from app.config import get_settings
from tests import faults
from tests.test_api import test_generation_belongs_to_its_request as gen
from tests.test_api.test_generation_belongs_to_its_request import (
    ADMIN,
    ANN,
    LONG_AGO,
    TOKEN,
    _age,
    _generate,
    _killed_during,
    _made_by,
    _nothing_half_built,
    _pkg,
    _record,
    _service_intake,
    _service_package,
    _snapshot,
    out,  # noqa: F401 - the fixture every test here runs under
)

CANNOT_READ = {"detail": "The package could not be read just now. Try again shortly."}


def _a_ready_package(client: TestClient, out: Path, ref: str = "PROC-1") -> tuple[Path, dict]:  # noqa: F811
    _service_intake(client, ref)
    assert _generate(client, ANN, ref).status_code == 200
    good = _service_package(client, ref)
    assert good["ready"] is True and good["documents"]
    return _pkg(out, ref), good


def _armed_during(monkeypatch: pytest.MonkeyPatch, fault: faults.Fault, name: str) -> None:
    """The fault is there only while that function of ``packages`` runs."""
    real = getattr(packages, name)

    def runs(*args: object, **kwargs: object) -> object:
        fault.armed = True
        try:
            return real(*args, **kwargs)
        finally:
            fault.over()

    monkeypatch.setattr(packages, name, runs)


# ── a generation that ends while the record or the note cannot be read ──────

def test_a_failed_generation_does_not_write_failed_over_a_record_it_could_not_read(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Read as "no record", the earlier package was taken for nothing ready, and ``failed`` put in its place."""
    pkg, good = _a_ready_package(client, out)
    earlier = _record(pkg)
    gen.PLAN.fail.add(2)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / "package.json", armed=False)
    _armed_during(monkeypatch, fault, "_record_failure")
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert fault.calls == 1

    assert _record(pkg) == earlier and _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")
    # The note is still there: the attempt reads as one under way, and once it is old as one that did not finish.
    assert _service_package(client) == gen._being_made_again(good)
    _age(pkg, LONG_AGO)
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    assert _nothing_half_built(out)


def test_a_generation_that_cannot_read_its_note_publishes_nothing_and_records_nothing(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Nothing then shows that the package still waits for it: as a generation that was overtaken."""
    pkg, good = _a_ready_package(client, out)
    before = _snapshot(pkg)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / ".pending.json", armed=False)
    _armed_during(monkeypatch, fault, "_still_latest")
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert fault.calls == packages.NOTE_READINGS           # read again before it is given up on (B-R5)

    after = _snapshot(pkg)
    assert {name: content for name, content in after.items() if name != ".pending.json"} == before
    assert _made_by(pkg, 1, "ann@noaa.gov", "PROC-1") and _nothing_half_built(out)
    _age(pkg, LONG_AGO)
    assert _service_package(client) == {**good, "last_attempt_failed": True}


def test_a_generation_is_not_started_over_a_note_that_cannot_be_read(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The note is all that says the folder holds files of two generations: unread, the record would pass as ready."""
    pkg, _ = _a_ready_package(client, out)
    _killed_during(out, ANN, "PROC-1", monkeypatch=monkeypatch)     # died after its first move
    assert _service_package(client)["ready"] is False
    before = _snapshot(pkg)
    assert json.loads(before[".pending.json"])["publishing"] is True

    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / ".pending.json")
    asked = _generate(client, ANN, "PROC-1")
    assert (asked.status_code, asked.json()) == (503, CANNOT_READ) and fault.calls == 1
    fault.over()
    assert _snapshot(pkg) == before
    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == []


@pytest.mark.parametrize("stage", ["recording the document", "building the ZIP"])
def test_a_document_that_cannot_be_looked_at_while_the_package_is_built_fails_the_attempt(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, stage: str  # noqa: F811
) -> None:
    """Taken for a file that is not there, it was recorded with no size and left out of the ZIP of a ready package."""
    pkg, good = _a_ready_package(client, out)
    fault = faults.fail(monkeypatch, "stat", lambda p: p.name == "IGCE-PROC-1.xlsx" and ".building" in p.parts,
                        armed=stage == "recording the document")
    real = zipfile.ZipFile
    if stage == "building the ZIP":

        def opened(*args: object, **kwargs: object) -> zipfile.ZipFile:
            fault.armed = True
            return real(*args, **kwargs)

        monkeypatch.setattr(packages.zipfile, "ZipFile", opened)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    fault.over()
    monkeypatch.setattr(packages.zipfile, "ZipFile", real)
    assert fault.calls >= 1

    assert _made_by(pkg, 1, "ann@noaa.gov", "PROC-1") and _nothing_half_built(out)
    record = _record(pkg)
    assert record["status"] == "completed" and record["last_attempt_failed"] is True
    with zipfile.ZipFile(pkg / "pkg-PROC-1.zip") as held:
        assert "IGCE-PROC-1.xlsx" in held.namelist()


def test_a_word_original_that_cannot_be_looked_at_is_not_left_out_of_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "OUTPUT_DIR", str(tmp_path))
    (tmp_path / "son.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "son.docx").write_bytes(b"docx")

    def recorded() -> list[tuple[str, int]]:
        documents: list[dict] = []
        packages.add_document_with_word_source(documents, tmp_path / "son.pdf", "Statement of Need", get_settings())
        return [(doc["filename"], doc["file_size"]) for doc in documents]

    assert recorded() == [("son.pdf", 8), ("son.docx", 4)]
    fault = faults.fail(monkeypatch, "stat", faults.named("son.docx"))
    with pytest.raises(OSError, match="Input/output error"):
        recorded()
    fault.over()
    (tmp_path / "son.docx").unlink()
    assert recorded() == [("son.pdf", 8)]
    (tmp_path / "son.pdf").unlink()                         # as before: a document that is not there has no size
    assert recorded() == [("son.pdf", 0)]


# ── start-up ────────────────────────────────────────────────────────────────

def test_a_folder_left_under_building_is_not_swept_while_a_file_in_it_cannot_be_looked_at(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Its age is that of the newest thing in it: a file that cannot be looked at may be that one."""
    left = out / "packages" / ".building" / "pkg-PROC-1-left"
    left.mkdir(parents=True)
    (left / "old.pdf").write_bytes(b"old")
    (left / "may-be-new.pdf").write_bytes(b"new")
    long_ago = os.stat(left).st_mtime - LONG_AGO
    for path in (left / "old.pdf", left / "may-be-new.pdf", left):
        os.utime(path, (long_ago, long_ago))
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == left / "may-be-new.pdf")
    assert packages.sweep_building(out) == 0 and fault.calls == 1
    assert sorted(entry.name for entry in left.iterdir()) == ["may-be-new.pdf", "old.pdf"]
    fault.over()
    assert packages.sweep_building(out) == 1 and not left.exists()


# ── the wizard's routes ─────────────────────────────────────────────────────

@pytest.mark.parametrize(("call", "name"), [("stat", "package.json"), ("open", "package.json"),
                                            ("open", ".pending.json")])
def test_a_package_whose_record_cannot_be_read_just_now_is_an_error_not_a_package_that_is_not_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, call: str, name: str  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    _killed_during(out, ANN, "PROC-1", monkeypatch=monkeypatch)     # a note beside it: files of two generations
    shown = client.get("/api/packages/pkg-PROC-1", headers=ADMIN)
    assert shown.status_code == 200 and shown.json()["status"] == "generating"
    assert client.get("/api/packages/pkg-PROC-1/download", headers=ADMIN).status_code == 404

    fault = faults.fail(monkeypatch, call, lambda p: p == pkg / name)
    # The ZIP's route does not ask whether the record is there before it reads it.
    addresses = ["/api/packages/pkg-PROC-1"] + ["/api/packages/pkg-PROC-1/download"] * (call == "open")
    for address in addresses:
        got = client.get(address, headers=ADMIN)
        assert (got.status_code, got.json()) == (503, CANNOT_READ), address
    assert fault.calls >= len(addresses)
    fault.over()
    assert client.get("/api/packages/pkg-PROC-1", headers=ADMIN).json() == shown.json()


def test_a_zip_that_cannot_be_looked_at_is_an_error_not_a_zip_that_is_not_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    faults.fail(monkeypatch, "stat", lambda p: p == pkg / "pkg-PROC-1.zip", times=1)
    got = client.get("/api/packages/pkg-PROC-1/download", headers=ANN)
    assert (got.status_code, got.json()) == (503, CANNOT_READ)
    assert client.get("/api/packages/pkg-PROC-1/download", headers=ANN).status_code == 200


@pytest.mark.parametrize(("call", "name"), [("stat", ""), ("stat", "package.json"), ("open", "package.json"),
                                            ("open", ".pending.json")])
def test_the_list_passes_over_a_package_that_cannot_be_read_just_now(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, call: str, name: str  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    _a_ready_package(client, out, "PROC-2")
    _killed_during(out, ANN, "PROC-1", monkeypatch=monkeypatch)
    assert sorted(p["id"] for p in client.get("/api/packages", headers=ADMIN).json()["packages"]) == [
        "pkg-PROC-1", "pkg-PROC-2"]
    fault = faults.fail(monkeypatch, call, lambda p: p == (pkg / name if name else pkg))
    listed = client.get("/api/packages", headers=ADMIN)
    assert listed.status_code == 200 and fault.calls >= 1
    assert [(p["id"], p["status"]) for p in listed.json()["packages"]] == [("pkg-PROC-2", "completed")]


def test_a_package_that_cannot_be_looked_at_is_not_said_to_be_gone_and_is_not_removed(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package(client, out)
    before = _snapshot(pkg)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == pkg)
    got = client.delete("/api/packages/pkg-PROC-1", headers=ANN)
    assert (got.status_code, got.json()) == (503, CANNOT_READ) and fault.calls == 1
    fault.over()
    assert _snapshot(pkg) == before and _service_package(client) == good
    assert client.delete("/api/packages/pkg-PROC-1", headers=ANN).status_code == 200 and not pkg.exists()


def test_an_intake_that_cannot_be_read_just_now_is_not_an_intake_that_is_gone(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package(client, out)
    before = _snapshot(pkg)
    # An administrator: for anyone else, whose intake it is is read first, and that read is not this one.
    fault = faults.fail(monkeypatch, "open", lambda p: p == out / "sessions" / "intake-PROC-1.json")
    asked = _generate(client, ADMIN, "PROC-1")
    assert asked.status_code == 503 and fault.calls == 1
    assert asked.json() == {"detail": "The intake could not be read just now. Try again shortly."}
    fault.over()
    assert _snapshot(pkg) == before and _service_package(client) == good
    assert _generate(client, ADMIN, "PROC-NONE").status_code == 404


def test_the_workflow_app_is_told_of_an_error_when_a_generated_package_cannot_be_read(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """End to end, on a package that generation made: the record, then one of its documents."""
    pkg, good = _a_ready_package(client, out)
    for call, name in (("open", "package.json"), ("stat", good["documents"][0]["filename"])):
        fault = faults.fail(monkeypatch, call, lambda p, name=name: p == pkg / name)
        got = client.get("/api/service/intakes/PROC-1", headers=TOKEN)
        assert got.status_code == 503 and "package" not in got.json(), name
        fault.over()
