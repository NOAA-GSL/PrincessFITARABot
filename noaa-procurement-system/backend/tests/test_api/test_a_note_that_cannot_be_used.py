"""A note that is there and cannot be used is never taken for no note.

B-R2: the note beside a package's record (``.pending.json``) is all that says
a publish had begun to move its files in. A note that was there but did not
parse (empty, cut short, ``null``, NUL bytes: what a host that went down
during a publish can leave, the note being written without a sync), or that
did not say which generation it was of, read as "no note": the ready record
then stood over files of two generations, and the package was handed on as
ready. Such a note now reads as a publish that says nothing about itself:
something may have been moved, nothing vouches for when, so the package is
not ready and its generation did not finish. The safe side, whoever asks.

Made as in ``test_generation_belongs_to_its_request``, with its stand-in form filler.
"""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import json_file
from app.api.routes import packages
from app.main import app
from tests.test_api.test_generation_belongs_to_its_request import (
    ADMIN,
    ANN,
    TOKEN,
    _generate,
    _killed_during,
    _made_by,
    _pkg,
    _record,
    _service_intake,
    _service_package,
    out,  # noqa: F401 - the fixture every test here runs under
)

# What can stand under the note's name without being a note that can be used.
UNUSABLE = {
    "an empty file": b"",
    "cut short": b"{",
    "null": b"null",
    "NUL bytes": b"\x00" * 64,
    "no generation": json.dumps({"intake_id": "PROC-1", "started_at": "2026-12-09T10:00:00+00:00"}).encode(),
    "a generation that is no text": json.dumps({"generation": 7, "publishing": False}).encode(),
    "a list": b"[]",
    "not text": b"\xff\xfe{",
}
shapes = pytest.mark.parametrize("content", list(UNUSABLE.values()), ids=list(UNUSABLE))


def _two_generations_under_a_note(client: TestClient, out: Path, content: bytes,  # noqa: F811
                                  monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict]:
    """A ready package whose second publish died after its first move, and whose note is then ``content``."""
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    good = _service_package(client)
    assert good["ready"] is True and good["documents"]
    pkg = _pkg(out, "PROC-1")
    _killed_during(out, ANN, "PROC-1", monkeypatch=monkeypatch)
    assert _record(pkg)["status"] == "completed" and not _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")
    (pkg / ".pending.json").write_bytes(content)
    return pkg, good


@shapes
def test_the_workflow_app_is_not_told_that_files_of_two_generations_are_a_ready_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, content: bytes  # noqa: F811
) -> None:
    _, good = _two_generations_under_a_note(client, out, content, monkeypatch)
    served = _service_package(client)
    assert (served["ready"], served["status"], served["documents"]) == (False, "failed", [])
    assert served["regenerating"] is False
    for doc in good["documents"]:
        sent = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert sent.status_code == 404


@shapes
def test_the_wizard_shows_no_ready_package_and_serves_none_of_its_files(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, content: bytes  # noqa: F811
) -> None:
    pkg, good = _two_generations_under_a_note(client, out, content, monkeypatch)
    for who in (ANN, ADMIN):
        shown = client.get("/api/packages/pkg-PROC-1", headers=who)
        assert shown.status_code == 200
        assert (shown.json()["status"], shown.json()["documents"]) == ("failed", [])
        listed = client.get("/api/packages", headers=who).json()["packages"]
        assert [(p["id"], p["status"]) for p in listed] == [("pkg-PROC-1", "failed")]
        assert client.get("/api/packages/pkg-PROC-1/download", headers=who).status_code == 404
        for name in [doc["filename"] for doc in good["documents"]] + ["pkg-PROC-1.zip"]:
            assert (pkg / name).is_file()
            assert client.get(f"/api/files/packages/pkg-PROC-1/{name}", headers=who).status_code == 404, name


@shapes
def test_start_up_writes_down_that_the_generation_did_not_finish(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, content: bytes  # noqa: F811
) -> None:
    pkg, _ = _two_generations_under_a_note(client, out, content, monkeypatch)
    with TestClient(app):
        pass
    record = _record(pkg)
    assert (record["status"], record["documents"], record["error"]) == ("failed", [], packages.DID_NOT_FINISH)
    assert not (pkg / ".pending.json").exists()
    assert _service_package(client)["ready"] is False


@shapes
def test_the_package_can_be_generated_again_over_such_a_note(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, content: bytes  # noqa: F811
) -> None:
    pkg, _ = _two_generations_under_a_note(client, out, content, monkeypatch)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _made_by(pkg, 3, "ann@noaa.gov", "PROC-1") and not (pkg / ".pending.json").exists()
    assert _service_package(client)["ready"] is True


@shapes
def test_a_first_generation_under_such_a_note_did_not_finish(
    client: TestClient, out: Path, content: bytes  # noqa: F811
) -> None:
    _service_intake(client)
    _killed_during(out, ANN, "PROC-1")
    pkg = _pkg(out, "PROC-1")
    assert _service_package(client)["status"] == "generating"
    (pkg / ".pending.json").write_bytes(content)
    served = _service_package(client)
    assert (served["ready"], served["status"], served["documents"]) == (False, "failed", [])


@shapes
def test_a_generation_does_not_take_such_a_note_for_its_own(out: Path, content: bytes) -> None:  # noqa: F811
    pkg = _pkg(out, "PROC-1")
    pkg.mkdir(parents=True)
    (pkg / ".pending.json").write_bytes(content)
    assert packages._still_latest(pkg, "0" * 32, None) is None
    # ...nor a record without a generation for the one such a note was waiting on.
    stands = packages._as_it_stands({"id": "pkg-PROC-1", "status": "completed", "documents": []},
                                    packages._pending_of(pkg), pkg)
    assert stands["status"] == "failed"


def test_no_note_is_still_no_note(out: Path) -> None:  # noqa: F811
    pkg = _pkg(out, "PROC-1")
    pkg.mkdir(parents=True)
    assert packages._pending_of(pkg) is None
    assert packages._pending_of(pkg / "nothing-here") is None
    note = {"generation": "0" * 32, "intake_id": "PROC-1", "started_at": "2026-12-09T10:00:00+00:00"}
    (pkg / ".pending.json").write_text(json.dumps(note))
    assert packages._pending_of(pkg) == note


# ── the note is on the disk before anything is done on the strength of it ───

def test_a_note_is_synced_to_the_disk_file_and_folder_before_its_write_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / ".pending.json"
    done: list[str] = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd: int) -> None:
        done.append("folder" if os.path.isdir(f"/proc/self/fd/{fd}") else "file")
        real_fsync(fd)

    def replace(src: object, dst: object) -> None:
        done.append("moved")
        real_replace(src, dst)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    json_file.write_atomic(path, {"a": 1}, durable=True)
    assert done == ["file", "moved", "folder"] and json.loads(path.read_text()) == {"a": 1}
    done.clear()
    json_file.write_atomic(path, {"a": 2})                 # as before for every other file
    assert done == ["moved"]


def test_a_note_that_cannot_be_synced_is_not_put_in_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pkg").mkdir()
    path = tmp_path / "pkg" / ".pending.json"
    path.write_text('{"a": 1}')

    def fsync(fd: int) -> None:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(OSError, match="Input/output error"):
        json_file.write_atomic(path, {"a": 2}, durable=True)
    assert json.loads(path.read_text()) == {"a": 1} and [p.name for p in path.parent.iterdir()] == [".pending.json"]


def test_every_note_of_a_generation_is_written_synced(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    written: list[tuple[str, bool]] = []
    real = json_file.write_atomic

    def write(path: Path, data: object, *, durable: bool = False) -> None:
        written.append((Path(path).name, durable))
        real(path, data, durable=durable)

    monkeypatch.setattr(packages.json_file, "write_atomic", write)
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    notes = [durable for name, durable in written if name == ".pending.json"]
    assert notes == [True, True]                            # asked for; then publishing, before the first move
