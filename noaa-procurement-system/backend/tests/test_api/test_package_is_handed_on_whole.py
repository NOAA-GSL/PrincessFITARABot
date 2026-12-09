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
