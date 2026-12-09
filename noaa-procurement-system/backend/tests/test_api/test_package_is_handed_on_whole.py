"""What is handed on as a package is one package, and removing one removes what is its own.

F2: the workflow app's read is one reading: the record it reports and the
files it hashes are the same generation's, also when a generation publishes
while the read is under way.
F3: a publish that fails before any file has moved is an ordinary failed
attempt: the earlier package is kept.
F4: removing a package removes its intake and what hangs on it while the
package's lock is still held, and only an intake that is still its own.
F6: at startup a package is settled by what is found once its lock is held.
F8: the ZIP is served only for a package that is ready as it stands.
G1: a publish that has moved nothing leaves the earlier package the package,
also when its note outlives it: the note says what stood in the folder before
the first move, so "nothing moved yet" is told from "moved part-way".
G4: a publish under way over a ready package reads as that package being
generated again, before and after its first move.
G2: a file in a package's folder is served at its own address only while the
package is ready as it stands, like the ZIP.

The interleavings are real ones, made as in
``test_generation_belongs_to_its_request`` and with its stand-in form filler.
"""
import hashlib
import json
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes import packages, service
from app.config import get_settings
from app.main import app
from tests.test_api import test_generation_belongs_to_its_request as gen
from tests.test_api.test_generation_belongs_to_its_request import (
    ANN,
    BOB,
    LONG_AGO,
    SOURCE,
    TOKEN,
    WAIT,
    _age,
    _Call,
    _generate,
    _Held,
    _intake,
    _killed_during,
    _made_by,
    _names,
    _nothing_half_built,
    _pause_after,
    _pkg,
    _record,
    _service_intake,
    _service_package,
    _snapshot,
    out,  # noqa: F401 - the fixture every test here runs under
)


def _change_the_purchase(client: TestClient, ref: str = "PROC-1") -> None:
    """Another line on the estimate, and the workflow app asks for another path: the next package differs."""
    line = client.post(f"/api/estimates/{ref}/lines", json={"description": "Dock", "quantity": 5}, headers=ANN)
    line_id = next(entry["id"] for entry in line.json()["lines"] if entry["description"] == "Dock")
    assert client.post(f"/api/estimates/{ref}/lines/{line_id}/sources", json=SOURCE, headers=ANN).status_code == 200
    asked = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": ref, "owner_email": "ann@noaa.gov", "procurement_name": "Laptops",
        "purchase_path": "over_micropurchase"})
    assert asked.status_code == 200, asked.text


def _hashes(package: dict) -> list[str]:
    return [doc["sha256"] for doc in package["documents"]]


# ── F2: the workflow app's read is one reading ──────────────────────────────

def test_a_read_that_a_publish_overtakes_reports_one_package_not_parts_of_two(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The read has the record of generation 1 in hand when generation 2 is made and published; then it hashes."""
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    good = _service_package(client)
    _change_the_purchase(client)

    reached, let_go = _pause_after(monkeypatch, "app.api.routes.service.current_record")
    read = _Call(lambda c: c.get("/api/service/intakes/PROC-1", headers=TOKEN))
    assert reached.wait(WAIT)
    assert _generate(client, ANN, "PROC-1").status_code == 200      # generation 2, start to finish
    assert _made_by(_pkg(out, "PROC-1"), 2, "ann@noaa.gov", "PROC-1")
    let_go.set()
    got = read.result().json()["package"]

    final = _service_package(client)
    assert final["total_amount"] != good["total_amount"] and final["purchase_path"] != good["purchase_path"]
    assert _hashes(final) != _hashes(good)
    # Whatever it says, it is not the first package's amount and path over the second one's files.
    assert got == final
    for doc in got["documents"]:
        sent = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert hashlib.sha256(sent.content).hexdigest() == doc["sha256"]
        assert sent.content.endswith(b": generation 2 for ann@noaa.gov")


def test_a_read_of_a_package_that_keeps_changing_says_that_nothing_is_ready(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Every time the read has taken the record, another generation is made and published."""
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    real, readings = service.current_record, []

    def overtaken(package_dir: Path) -> dict | None:
        record = real(package_dir)
        readings.append(record)
        assert _generate(TestClient(app), ANN, "PROC-1").status_code == 200
        return record

    monkeypatch.setattr(service, "current_record", overtaken)
    got = client.get("/api/service/intakes/PROC-1", headers=TOKEN)
    monkeypatch.setattr(service, "current_record", real)

    assert got.status_code == 200
    package = got.json()["package"]
    assert package["ready"] is False and package["documents"] == [] and package["regenerating"] is True
    assert package["status"] == "generating"
    assert len(readings) == 1 + service.READINGS            # it gives up; it does not go on for ever
    assert len({record["generation"] for record in readings}) == len(readings)
    assert _service_package(client)["ready"] is True


# ── F3: a publish that fails before anything has moved ──────────────────────

def test_a_publish_that_fails_before_any_file_has_moved_keeps_the_earlier_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    good, shown_good = _service_package(client), client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    before, earlier = _snapshot(pkg), _record(pkg)
    real, tried = os.replace, []

    def nothing_can_be_moved_in(src: object, dst: object, **kwargs: object) -> None:
        if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts:
            tried.append(Path(str(dst)).name)
            raise OSError(5, "Input/output error")
        real(src, dst, **kwargs)

    monkeypatch.setattr(os, "replace", nothing_can_be_moved_in)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    monkeypatch.setattr(os, "replace", real)
    assert len(tried) == 1                                  # the first move failed, and no other was tried

    # Every file is still the earlier generation's, and so is the package.
    after = _snapshot(pkg)
    assert {name: content for name, content in after.items() if name != "package.json"} == {
        name: content for name, content in before.items() if name != "package.json"}
    assert _names(pkg) == sorted(before) and _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")
    record = _record(pkg)
    assert record.pop("last_attempt_failed") is True and record.pop("last_attempt_at") and record.pop("last_attempt_error")
    assert record == earlier
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown["status"] == "completed" and shown["documents"] == shown_good["documents"]
    assert shown["last_attempt_failed"] is True and shown["regenerating"] is False
    for doc in good["documents"]:
        sent = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert sent.status_code == 200 and hashlib.sha256(sent.content).hexdigest() == doc["sha256"]
    assert _nothing_half_built(out)

    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _service_package(client)["last_attempt_failed"] is False and _made_by(pkg, 3, "ann@noaa.gov", "PROC-1")


# ── F4: what goes with a package goes while its lock is held ────────────────

def _pause_before_removing(monkeypatch: pytest.MonkeyPatch, name: str) -> tuple[threading.Event, threading.Event]:
    """Make the removal of the file of that name wait, the first time, until it is let go."""
    real = Path.unlink
    reached, let_go = threading.Event(), threading.Event()

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == name and not reached.is_set():
            reached.set()
            assert let_go.wait(WAIT), "the test never let it go"
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    return reached, let_go


def test_a_generation_asked_for_while_a_package_is_being_removed_waits_and_finds_no_intake(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The folder has gone and the intake is about to: a start let in between would make a package of no intake."""
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    intake = out / "sessions" / "intake-PR-9.json"
    reached, let_go = _pause_before_removing(monkeypatch, intake.name)
    gone = _Call(lambda c: c.delete("/api/packages/pkg-PR-9", headers=ANN))
    assert reached.wait(WAIT)
    assert not _pkg(out).exists() and intake.exists()

    again = _Call(lambda c: _generate(c, ANN))
    assert again.waiting(), "the start did not wait for the removal to end"
    assert not _pkg(out).exists()
    let_go.set()
    assert gone.result().status_code == 200
    answer, missing = again.result(), _generate(client, ANN, "PR-0")
    assert answer.status_code == missing.status_code == 404
    assert answer.json()["detail"].replace("PR-9", "PR-0") == missing.json()["detail"]
    assert not _pkg(out).exists() and not intake.exists()
    assert gen.PLAN.started == 1 and _nothing_half_built(out)


def test_an_intake_that_changed_hands_while_its_package_was_removed_stays(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Whose the intake is, is read again just before it is removed."""
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    intake = out / "sessions" / "intake-PR-9.json"
    reached, let_go = _pause_after(monkeypatch, "shutil.rmtree")
    gone = _Call(lambda c: c.delete("/api/packages/pkg-PR-9", headers=ANN))
    assert reached.wait(WAIT)
    assert not _pkg(out).exists()

    intake.write_text(json.dumps({**json.loads(intake.read_text()), "owner_email": "bob@noaa.gov"}))
    bobs = intake.read_bytes()
    let_go.set()
    assert gone.result().status_code == 200
    assert intake.read_bytes() == bobs
    estimate = client.get("/api/estimates/PR-9", headers=BOB)
    assert estimate.status_code == 200 and [line["description"] for line in estimate.json()["lines"]] == ["Laptop"]


@pytest.mark.parametrize(("who", "remover"), [(ANN, gen.ADMIN), (None, None)], ids=["signed in", "sign-in off"])
def test_an_intake_that_appeared_while_a_package_was_removed_stays(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, who: dict | None, remover: dict | None  # noqa: F811
) -> None:
    """The package's intake had gone; the one found under the number afterwards is somebody's new one."""
    if who is None:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    _intake(client, who)
    assert _generate(client, who).status_code == 200
    intake = out / "sessions" / "intake-PR-9.json"
    kept = intake.read_bytes()
    intake.unlink()
    reached, let_go = _pause_after(monkeypatch, "shutil.rmtree")
    gone = _Call(lambda c: c.delete("/api/packages/pkg-PR-9", headers=remover))
    assert reached.wait(WAIT)
    intake.write_bytes(kept)
    let_go.set()
    assert gone.result().status_code == 200
    assert intake.read_bytes() == kept and client.get("/api/estimates/PR-9", headers=who).status_code == 200


# ── F6: settled by what is found under the lock ─────────────────────────────

def test_startup_does_not_settle_a_package_that_was_asked_for_again_while_it_waited(
    client: TestClient, out: Path  # noqa: F811
) -> None:
    """Dead when startup looked; by the time it holds the lock another generation has started."""
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    _killed_during(out, ANN)
    pkg = _pkg(out)
    _age(pkg, LONG_AGO)
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).json()["last_attempt_failed"] is True
    with packages.package_lock(out, "pkg-PR-9"):
        settle = _Call(lambda c: packages.settle_unfinished(out))
        assert settle.waiting()
        _age(pkg, 0)                    # as a start does, holding the lock: the package waits for a new generation
        before = _snapshot(pkg)
    assert settle.result() == 0
    assert _snapshot(pkg) == before and ".pending.json" in _names(pkg)
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).json()["regenerating"] is True


# ── F8: the ZIP is the ready package's ──────────────────────────────────────

def _no_zip(client: TestClient, package_id: str = "pkg-PR-9") -> bool:
    """Whether the ZIP is refused, exactly as for a package that is not there."""
    got = client.get(f"/api/packages/{package_id}/download", headers=ANN)
    missing = client.get("/api/packages/pkg-PR-0/download", headers=ANN)
    return got.status_code == missing.status_code == 404 and (
        got.json()["detail"].replace(package_id, "pkg-PR-0") == missing.json()["detail"])


def test_the_zip_is_not_served_after_a_publish_that_failed_part_way(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    pkg = _pkg(out)
    assert client.get("/api/packages/pkg-PR-9/download", headers=ANN).status_code == 200
    real, moved = os.replace, []

    def fails_at_the_second_file(src: object, dst: object, **kwargs: object) -> None:
        if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts:
            moved.append(Path(str(dst)).name)
            if len(moved) == 2:
                raise OSError(5, "Input/output error")
        real(src, dst, **kwargs)

    monkeypatch.setattr(os, "replace", fails_at_the_second_file)
    assert _generate(client, ANN).status_code == 200
    monkeypatch.setattr(os, "replace", real)
    assert _record(pkg)["status"] == "failed" and (pkg / "pkg-PR-9.zip").is_file()
    assert _no_zip(client)

    assert _generate(client, ANN).status_code == 200
    assert client.get("/api/packages/pkg-PR-9/download", headers=ANN).content == (pkg / "pkg-PR-9.zip").read_bytes()


def test_the_zip_is_not_served_while_a_publish_that_died_part_way_is_all_there_is(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    pkg = _pkg(out)
    _killed_during(out, ANN, monkeypatch=monkeypatch)
    assert _record(pkg)["status"] == "completed" and (pkg / "pkg-PR-9.zip").is_file()
    assert _no_zip(client)
    _age(pkg, LONG_AGO)
    assert _no_zip(client)


def test_the_zip_of_the_earlier_package_is_served_while_it_is_generated_again(client: TestClient, out: Path) -> None:  # noqa: F811
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    earlier = (_pkg(out) / "pkg-PR-9.zip").read_bytes()
    running = _Held(ANN)
    assert client.get("/api/packages/pkg-PR-9/download", headers=ANN).content == earlier
    running.finish()
    assert client.get("/api/packages/pkg-PR-9/download", headers=ANN).content != earlier


# ── G1: a publish that moved nothing leaves the earlier package, whatever became of it ──

def _a_publish_that_moved_nothing_and_never_said_so(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, how: str, intake_id: str  # noqa: F811
) -> None:
    """Leave the note of a publish beside a package none of whose files that publish touched.

    ``could not record``: the first move fails, and so does the write that
    would have recorded the failed attempt. ``died``: the process is gone
    after the note was written and before the first move: nothing more is done.
    """
    pkg = _pkg(out, intake_id)
    if how == "could not record":
        real_replace, real_write = os.replace, packages.json_file.write_atomic

        def nothing_can_be_moved_in(src: object, dst: object, **kwargs: object) -> None:
            if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts:
                raise OSError(5, "Input/output error")
            real_replace(src, dst, **kwargs)

        def the_record_cannot_be_written(path: Path, data: object, **how: bool) -> None:
            if Path(path) == pkg / "package.json":
                raise OSError(28, "No space left on device")
            real_write(path, data, **how)

        monkeypatch.setattr(os, "replace", nothing_can_be_moved_in)
        monkeypatch.setattr(packages.json_file, "write_atomic", the_record_cannot_be_written)
        with pytest.raises(OSError, match="No space left"):
            _generate(client, ANN, intake_id)
        monkeypatch.setattr(os, "replace", real_replace)
        monkeypatch.setattr(packages.json_file, "write_atomic", real_write)
    else:
        real_publish, real_failure = packages._publish, packages._record_failure

        def dies(*args: object) -> None:
            raise RuntimeError("the process is gone")

        monkeypatch.setattr(packages, "_publish", dies)
        monkeypatch.setattr(packages, "_record_failure", lambda *args: None)
        assert _generate(client, ANN, intake_id).status_code == 200
        monkeypatch.setattr(packages, "_publish", real_publish)
        monkeypatch.setattr(packages, "_record_failure", real_failure)
    assert gen._pending(pkg)["publishing"] is True          # the note has outlived the attempt


@pytest.mark.parametrize("how", ["could not record", "died"])
def test_a_publish_that_moved_nothing_never_turns_the_earlier_package_into_a_failed_one(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, how: str  # noqa: F811
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    good, shown_good = _service_package(client), client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    before = _snapshot(pkg)
    _a_publish_that_moved_nothing_and_never_said_so(client, out, monkeypatch, how, "PROC-1")
    assert {name: content for name, content in _snapshot(pkg).items() if name != ".pending.json"} == before

    # While the attempt could still be running: as any package that is being generated again.
    assert _service_package(client) == gen._being_made_again(good)
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown["status"] == "completed" and shown["regenerating"] is True
    assert shown["documents"] == shown_good["documents"]
    assert client.get("/api/packages/pkg-PROC-1/download", headers=ANN).status_code == 200
    with TestClient(app):                                   # a start-up meanwhile leaves it alone
        pass
    assert {name: content for name, content in _snapshot(pkg).items() if name != ".pending.json"} == before
    assert gen._pending(pkg)["publishing"] is True

    # Once it cannot be: the earlier package, whole, and the last attempt failed. Never ``failed``.
    _age(pkg, LONG_AGO)
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown["status"] == "completed" and shown["last_attempt_failed"] is True and shown["regenerating"] is False
    assert shown["documents"] == shown_good["documents"]
    for doc in good["documents"]:
        sent = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert sent.status_code == 200 and hashlib.sha256(sent.content).hexdigest() == doc["sha256"]

    with TestClient(app):                                   # start-up writes it down, and it is the same
        pass
    record = _record(pkg)
    assert record["status"] == "completed" and record["last_attempt_failed"] is True
    assert record["documents"] == json.loads(before["package.json"])["documents"]
    assert ".pending.json" not in _names(pkg) and _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")
    assert _service_package(client) == {**good, "last_attempt_failed": True}

    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _service_package(client)["last_attempt_failed"] is False
    assert _made_by(pkg, gen.PLAN.started, "ann@noaa.gov", "PROC-1")


def test_a_generation_asked_for_over_a_publish_that_moved_nothing_keeps_the_earlier_package_if_it_fails(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Asked for before any restart has settled it: there is an earlier package to fall back on, and it is whole."""
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    good = _service_package(client)
    _a_publish_that_moved_nothing_and_never_said_so(client, out, monkeypatch, "died", "PROC-1")
    gen.PLAN.fail.add(gen.PLAN.started + 1)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    assert _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")


@pytest.mark.parametrize("changed", ["a file was replaced", "a file is gone", "a file was added", "nothing says"])
def test_a_publishing_note_beside_files_that_are_not_as_they_were_is_nothing_ready(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, changed: str  # noqa: F811
) -> None:
    """The note says what each file was before the first move: anything else in its place has been moved in."""
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    _a_publish_that_moved_nothing_and_never_said_so(client, out, monkeypatch, "died", "PROC-1")
    assert _service_package(client)["regenerating"] is True
    document = pkg / "IGCE-PROC-1.xlsx"
    if changed == "a file was replaced":                    # same bytes, same times: another file all the same
        fresh = pkg.parent / ".building" / "fresh"
        fresh.write_bytes(document.read_bytes())
        os.utime(fresh, ns=(document.stat().st_atime_ns, document.stat().st_mtime_ns))
        os.replace(fresh, document)
    elif changed == "a file is gone":
        document.unlink()
    elif changed == "a file was added":                     # one the earlier package did not have
        note = gen._pending(pkg)
        note["before"]["Section_508-PROC-1.pdf"] = None
        (pkg / ".pending.json").write_text(json.dumps(note))
        (pkg / "Section_508-PROC-1.pdf").write_bytes(b"new")
    else:                                                   # a note written before files were described in it
        note = gen._pending(pkg)
        del note["before"]
        (pkg / ".pending.json").write_text(json.dumps(note))

    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "generating"
    assert client.get("/api/packages/pkg-PROC-1", headers=ANN).json()["documents"] == []
    _age(pkg, LONG_AGO)
    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "failed"
    with TestClient(app):
        pass
    assert _record(pkg)["status"] == "failed" and _record(pkg)["documents"] == []


# ── G4: a publish over a ready package is that package being generated again ──

@pytest.mark.parametrize("held_at", [1, 2], ids=["before the first move", "after the first move"])
def test_the_workflow_app_is_told_regenerating_while_a_publish_over_a_ready_package_is_under_way(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, held_at: int  # noqa: F811
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    good = _service_package(client)
    real, moves = os.replace, []
    reached, let_go = threading.Event(), threading.Event()

    def held(src: object, dst: object, **kwargs: object) -> None:
        if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts:
            moves.append(Path(str(dst)).name)
            if len(moves) == held_at:
                reached.set()
                assert let_go.wait(WAIT), "the test never let the publish go"
        real(src, dst, **kwargs)

    monkeypatch.setattr(os, "replace", held)
    asked = _Call(lambda c: _generate(c, ANN, "PROC-1"))
    assert reached.wait(WAIT)
    assert gen._pending(pkg)["publishing"] is True and _record(pkg)["status"] == "completed"
    during = _service_package(client)
    name = good["documents"][0]["filename"]
    refused = client.get(f"/api/service/intakes/PROC-1/documents/{name}", headers=TOKEN).status_code
    let_go.set()
    assert asked.result().status_code == 200
    monkeypatch.setattr(os, "replace", real)

    assert during == gen._being_made_again(good) and refused == 404
    after = _service_package(client)
    assert after["ready"] is True and after["regenerating"] is False and _made_by(pkg, 2, "ann@noaa.gov", "PROC-1")


def test_a_publish_of_a_first_generation_is_not_a_package_being_generated_again(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _service_intake(client)
    pkg = _pkg(out, "PROC-1")
    real = os.replace
    reached, let_go = threading.Event(), threading.Event()

    def held(src: object, dst: object, **kwargs: object) -> None:
        real(src, dst, **kwargs)
        if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts and not reached.is_set():
            reached.set()
            assert let_go.wait(WAIT), "the test never let the publish go"

    monkeypatch.setattr(os, "replace", held)
    asked = _Call(lambda c: _generate(c, ANN, "PROC-1"))
    assert reached.wait(WAIT)
    during = _service_package(client)
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    let_go.set()
    assert asked.result().status_code == 200
    monkeypatch.setattr(os, "replace", real)
    assert during["status"] == "generating" and during["ready"] is False and during["regenerating"] is False
    assert shown["status"] == "generating" and shown["regenerating"] is False


# ── G2: the files route serves a package's files only while it is ready ─────

def _no_file(client: TestClient, pkg: Path) -> bool:
    """Whether every file in the folder is refused at its own address, exactly as one that is not there."""
    missing = client.get(f"/api/files/packages/{pkg.name}/not-there.pdf", headers=ANN)
    answers = [client.get(f"/api/files/packages/{pkg.name}/{name}", headers=ANN) for name in _names(pkg)]
    return missing.status_code == 404 and len(answers) > 2 and all(
        (got.status_code, got.json()) == (404, missing.json()) for got in answers)


def _files_served(client: TestClient, pkg: Path) -> dict[str, bytes]:
    return {name: client.get(f"/api/files/packages/{pkg.name}/{name}", headers=ANN).content
            for name in _names(pkg) if name not in ("package.json", ".pending.json")}


def test_no_file_is_served_at_its_address_after_a_publish_that_failed_part_way(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    pkg = _pkg(out)
    first = {name: content for name, content in _snapshot(pkg).items() if name != "package.json"}
    assert _files_served(client, pkg) == first
    real, moved = os.replace, []

    def fails_at_the_second_file(src: object, dst: object, **kwargs: object) -> None:
        if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts:
            moved.append(Path(str(dst)).name)
            if len(moved) == 2:
                raise OSError(5, "Input/output error")
        real(src, dst, **kwargs)

    monkeypatch.setattr(os, "replace", fails_at_the_second_file)
    assert _generate(client, ANN).status_code == 200
    monkeypatch.setattr(os, "replace", real)
    assert _record(pkg)["status"] == "failed" and (pkg / "pkg-PR-9.zip").is_file() and (pkg / "IGCE-PR-9.xlsx").is_file()
    assert _no_file(client, pkg)

    assert _generate(client, ANN).status_code == 200
    served = _files_served(client, pkg)
    assert served == {name: content for name, content in _snapshot(pkg).items() if name != "package.json"}
    assert served != first


def test_no_file_is_served_at_its_address_while_a_publish_that_died_part_way_is_all_there_is(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    pkg = _pkg(out)
    _killed_during(out, ANN, monkeypatch=monkeypatch)
    assert _record(pkg)["status"] == "completed" and (pkg / "pkg-PR-9.zip").is_file()
    assert _no_file(client, pkg)
    _age(pkg, LONG_AGO)
    assert _no_file(client, pkg)


def test_the_files_of_the_earlier_package_are_served_while_it_is_generated_again_and_after_that_fails(
    client: TestClient, out: Path  # noqa: F811
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    pkg = _pkg(out)
    earlier = {name: content for name, content in _snapshot(pkg).items() if name != "package.json"}
    running = _Held(ANN, fails=True)
    assert _files_served(client, pkg) == earlier
    running.finish()
    assert _record(pkg)["last_attempt_failed"] is True and _files_served(client, pkg) == earlier
    assert client.get("/api/files/packages/pkg-PR-9/IGCE-PR-9.xlsx", headers=BOB).status_code == 404
