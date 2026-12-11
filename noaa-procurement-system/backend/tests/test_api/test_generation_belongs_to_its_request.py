"""A generation's result goes only where it was asked for, and a failed one costs nothing.

P1: a generation that finishes late (the number was freed and taken by someone
else meanwhile, or its folder was moved aside, or the same person asked again)
publishes nothing and records nothing: the package belongs to the generation
that was started last.
P2: a regeneration that fails leaves the earlier record and documents in
place, for the wizard and for the workflow app, and says that the last
attempt failed.
P3: a regeneration that succeeds removes the files that are no longer part
of the package.
R1: the record and the files change together: the completed record is the
last thing moved in, and a failure after the first file has moved never
leaves the earlier record over the new files.
R2: a ready package stays the package while it is generated again; a
generation whose process died is, after STALE_BUILD_SECONDS, a failed last
attempt.
F1: while it is generated again the wizard shows the earlier documents; the
workflow app is told that nothing is ready, and gets no document, until the
generation has ended.
R3, R4: who the number belongs to is decided under the package's lock.
R7: every use of the lock is shown to be one, by holding it.

The interleavings are real ones: the first generation's background task is
held inside the form filler while other requests are made, then let go.

Everything here happens inside pytest's temporary directory: the ``out``
fixture checks where OUTPUT_DIR points before any test sends anything.
"""
import hashlib
import inspect
import json
import logging
import os
import shutil
import threading
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient

from app.api.routes import packages
from app.config import get_settings
from app.main import app
from app.models.package import PackageGenerateRequest
from app.preparation import store as preparation_store
from app.preparation.models import Preparation

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
SECRET = "s3cret-test-token-0123456789-abcdefgh"
TOKEN = {"X-Service-Token": SECRET}
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
WAIT = 20


class _Plan:
    """What the stand-in form filler does, by generation: 1 is the first one started in the test."""

    def __init__(self) -> None:
        self.started = 0
        self.lock = threading.Lock()
        self.hold: dict[int, tuple[threading.Event, threading.Event]] = {}
        self.fail: set[int] = set()

    def hold_generation(self, number: int) -> tuple[threading.Event, threading.Event]:
        self.hold[number] = (threading.Event(), threading.Event())
        return self.hold[number]


PLAN = _Plan()


class _Filler:
    """Stands in for the form filler. Every file says which generation made it, and for whom."""

    def __init__(self, intake_data: dict, output_dir: Path, templates_dir: Path) -> None:
        with PLAN.lock:
            PLAN.started += 1
            self.number = PLAN.started
        self.intake = intake_data
        self.mark = f"generation {self.number} for {intake_data.get('owner_email')}".encode()
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _write(self, name: str) -> Path:
        path = self.output_dir / name
        path.write_bytes(name.encode() + b": " + self.mark)
        return path

    def fill_igce(self) -> Path:
        return self._write(f"IGCE-{self.intake['id']}.xlsx")

    def fill_section_508(self) -> Path:
        return self._write(f"Section_508-{self.intake['id']}.pdf")

    def create_package_summary(self) -> Path:
        """The last document. A held generation waits here, with everything else already made."""
        if self.number in PLAN.hold:
            reached, let_go = PLAN.hold[self.number]
            reached.set()
            assert let_go.wait(WAIT), "the test never let this generation go"
        if self.number in PLAN.fail:
            raise RuntimeError("the last document could not be made")
        return self._write("PACKAGE_SUMMARY.md")

    def __getattr__(self, name: str):
        if name.startswith("fill_"):
            return lambda: None
        raise AttributeError(name)


@pytest.fixture(autouse=True)
def out(monkeypatch: pytest.MonkeyPatch, example_defaults: Path, temp_output_dir: Path, tmp_path: Path) -> Path:
    """Sign-in and the service API on; the stand-in filler; the output directory, shown to be pytest's own."""
    global PLAN  # noqa: PLW0603 - one plan per test
    s = get_settings()
    base = Path(s.OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", _Filler)
    PLAN = _Plan()
    return temp_output_dir


def _estimate(client: TestClient, intake_id: str, who: dict) -> None:
    assert client.post(f"/api/estimates/{intake_id}/seed", json={}, headers=who).status_code == 200
    line = client.post(f"/api/estimates/{intake_id}/lines", json={"description": "Laptop", "quantity": 2}, headers=who)
    line_id = line.json()["lines"][0]["id"]
    sourced = client.post(f"/api/estimates/{intake_id}/lines/{line_id}/sources", json=SOURCE, headers=who)
    assert sourced.status_code == 200


def _intake(client: TestClient, who: dict, intake_id: str = "PR-9") -> None:
    r = client.post("/api/intake", json={"requisition_number": intake_id, "procurement_name": "Laptops"}, headers=who)
    assert r.status_code == 200, r.text
    _estimate(client, intake_id, who)


def _generate(client: TestClient, who: dict, intake_id: str = "PR-9"):
    return client.post("/api/packages/generate", json={"intake_id": intake_id, "convert_to_pdf": False}, headers=who)


class _Held:
    """A generation started on a thread of its own and held at its last document."""

    def __init__(self, who: dict, intake_id: str = "PR-9", *, fails: bool = False) -> None:
        number = PLAN.started + 1
        reached, self._let_go = PLAN.hold_generation(number)
        if fails:
            PLAN.fail.add(number)
        self.answer = None
        self._thread = threading.Thread(target=self._run, args=(who, intake_id), daemon=True)
        self._thread.start()
        assert reached.wait(WAIT), "the generation never reached its last document"

    def _run(self, who: dict, intake_id: str) -> None:
        # A client of its own: the call returns only when the background task has finished.
        self.answer = _generate(TestClient(app), who, intake_id)

    def let_go(self) -> None:
        self._let_go.set()

    def waiting(self, seconds: float = 0.5) -> bool:
        """Whether it has still not ended after that long."""
        self._thread.join(seconds)
        return self._thread.is_alive()

    def finish(self) -> None:
        self._let_go.set()
        self._thread.join(WAIT)
        assert not self._thread.is_alive()
        assert self.answer is not None and self.answer.status_code == 200, self.answer


class _Call:
    """Something done on a thread of its own, so that the test can act while it is under way."""

    def __init__(self, make: Callable[[TestClient], object]) -> None:
        self._answer: object = None
        self._thread = threading.Thread(target=self._run, args=(make,), daemon=True)
        self._thread.start()

    def _run(self, make: Callable[[TestClient], object]) -> None:
        self._answer = make(TestClient(app))

    def waiting(self, seconds: float = 0.5) -> bool:
        self._thread.join(seconds)
        return self._thread.is_alive()

    def result(self):
        self._thread.join(WAIT)
        assert not self._thread.is_alive(), "it never ended"
        return self._answer


def _pause_after(monkeypatch: pytest.MonkeyPatch, target: str) -> tuple[threading.Event, threading.Event]:
    """Make the named function wait, the first time it is called and once it has its answer, until it is let go."""
    module, name = target.rsplit(".", 1)
    real = getattr(__import__(module, fromlist=[name]), name)
    reached, let_go = threading.Event(), threading.Event()
    lock, calls = threading.Lock(), [0]

    def paused(*args: object, **kwargs: object) -> object:
        result = real(*args, **kwargs)
        with lock:
            calls[0] += 1
            first = calls[0] == 1
        if first:
            reached.set()
            assert let_go.wait(WAIT), "the test never let it go"
        return result

    monkeypatch.setattr(target, paused)
    return reached, let_go


def _pkg(out: Path, intake_id: str = "PR-9") -> Path:
    return out / "packages" / f"pkg-{intake_id}"


def _record(pkg: Path) -> dict:
    return json.loads((pkg / "package.json").read_text())


def _names(pkg: Path) -> list[str]:
    return sorted(p.name for p in pkg.iterdir())


def _made_by(pkg: Path, number: int, owner: str, intake_id: str = "PR-9") -> bool:
    """Whether every document in the folder, the ZIP's included, is that generation's."""
    mark = f": generation {number} for {owner}".encode()
    files = [p for p in pkg.iterdir() if p.name not in ("package.json", ".pending.json") and p.suffix != ".zip"]
    with zipfile.ZipFile(pkg / f"pkg-{intake_id}.zip") as zf:
        zipped = [zf.read(name) for name in zf.namelist()]
    return bool(files) and bool(zipped) and all(p.read_bytes().endswith(mark) for p in files) and all(
        content.endswith(mark) for content in zipped)


def _nothing_half_built(out: Path) -> bool:
    building = out / "packages" / ".building"
    return not building.exists() or not any(p.is_dir() for p in building.iterdir())


COMPLETE = ["IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md", "package.json", "pkg-PR-9.zip"]
# A first generation under way: its record, and beside it the note of the generation the package waits for.
UNDER_WAY = [".pending.json", "package.json"]


def _pending(pkg: Path) -> dict:
    return json.loads((pkg / ".pending.json").read_text())


def _snapshot(pkg: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in pkg.iterdir()}


def _service_intake(client: TestClient, ref: str = "PROC-1", owner: str = "ann@noaa.gov") -> None:
    made = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": ref, "owner_email": owner, "procurement_name": "Laptops"})
    assert made.status_code == 200, made.text
    _estimate(client, ref, {"X-User": owner})


def _service_package(client: TestClient, ref: str = "PROC-1") -> dict:
    return client.get(f"/api/service/intakes/{ref}", headers=TOKEN).json()["package"]


def _being_made_again(good: dict) -> dict:
    """What the workflow app is told of a ready package while it is generated again: nothing to copy yet."""
    return {**good, "status": "generating", "ready": False, "documents": [], "regenerating": True}


def _killed_during(out: Path, who: dict, intake_id: str = "PR-9", *, monkeypatch: pytest.MonkeyPatch | None = None) -> None:
    """Leave on disk what a process that died during a generation would leave.

    A real generation is held at its last document; what is on disk then is
    kept, and put back once the generation has ended. With ``monkeypatch`` the
    process dies later: during the publish, just after the first file has been
    moved into the package's folder.
    """
    kept = out.parent / "as-it-died"
    packages_dir = out / "packages"

    def keep() -> None:
        shutil.copytree(packages_dir, kept, symlinks=True)

    running = _Held(who, intake_id)
    if monkeypatch is None:
        keep()
    else:
        real = os.replace

        def replace(src: object, dst: object, **kwargs: object) -> None:
            real(src, dst, **kwargs)
            if not kept.exists() and Path(str(dst)).parent == _pkg(out, intake_id) and ".building" in Path(str(src)).parts:
                keep()

        monkeypatch.setattr(os, "replace", replace)
    running.finish()
    if monkeypatch is not None:
        monkeypatch.setattr(os, "replace", real)
    assert kept.is_dir(), "nothing was kept"
    shutil.rmtree(packages_dir)
    shutil.copytree(kept, packages_dir, symlinks=True)
    shutil.rmtree(kept)


def _age(pkg: Path, seconds: float) -> None:
    """Make the generation the package waits for look as if it had been started that long ago."""
    pending = _pending(pkg)
    pending["started_at"] = (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()
    (pkg / ".pending.json").write_text(json.dumps(pending))


LONG_AGO = packages.STALE_BUILD_SECONDS + 60


def _is_bobs_and_complete(client: TestClient, out: Path, number: int) -> None:
    pkg = _pkg(out)
    record = _record(pkg)
    assert record["status"] == "completed" and record["owner_email"] == "bob@noaa.gov"
    assert "error" not in record and not record.get("last_attempt_failed")
    assert sorted(d["filename"] for d in record["documents"]) == ["IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md"]
    assert _names(pkg) == COMPLETE
    assert _made_by(pkg, number, "bob@noaa.gov")
    shown = client.get("/api/packages/pkg-PR-9", headers=BOB)
    assert shown.status_code == 200 and shown.json()["status"] == "completed"
    assert shown.json()["last_attempt_failed"] is False
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).status_code == 404


# ── P1: a generation that finishes late ─────────────────────────────────────

@pytest.mark.parametrize("fails", [False, True], ids=["finishes late", "fails late"])
def test_a_late_generation_does_not_reach_the_next_holder_of_the_number(
    client: TestClient, out: Path, fails: bool
) -> None:
    """Ann generates PR-9 and deletes it mid-run; Bob takes PR-9 and generates; Ann's run then ends."""
    _intake(client, ANN)
    anns = _Held(ANN, fails=fails)
    assert _record(_pkg(out))["status"] == "generating"

    assert client.delete("/api/packages/pkg-PR-9", headers=ANN).status_code == 200
    _intake(client, BOB)
    assert _generate(client, BOB).status_code == 200
    _is_bobs_and_complete(client, out, 2)
    before = {p.name: p.read_bytes() for p in _pkg(out).iterdir()}

    anns.finish()
    assert {p.name: p.read_bytes() for p in _pkg(out).iterdir()} == before
    _is_bobs_and_complete(client, out, 2)
    assert _nothing_half_built(out)


@pytest.mark.parametrize("fails", [False, True], ids=["finishes late", "fails late"])
def test_a_late_generation_does_not_follow_a_folder_that_was_moved_aside(
    client: TestClient, out: Path, fails: bool
) -> None:
    """The number changes hands outside the wizard mid-run: Ann's folder is moved aside for Bob's generation."""
    _intake(client, ANN)
    anns = _Held(ANN, fails=fails)

    intake = out / "sessions" / "intake-PR-9.json"
    intake.write_text(json.dumps({**json.loads(intake.read_text()), "owner_email": "bob@noaa.gov"}))
    assert _generate(client, BOB).status_code == 200
    _is_bobs_and_complete(client, out, 2)
    kept = list((out / "packages" / ".replaced").iterdir())
    assert len(kept) == 1 and _record(kept[0])["owner_email"] == "ann@noaa.gov"
    aside_before = {p.name: p.read_bytes() for p in kept[0].iterdir()}
    before = {p.name: p.read_bytes() for p in _pkg(out).iterdir()}

    anns.finish()
    assert {p.name: p.read_bytes() for p in _pkg(out).iterdir()} == before
    assert {p.name: p.read_bytes() for p in kept[0].iterdir()} == aside_before
    _is_bobs_and_complete(client, out, 2)
    assert _nothing_half_built(out)


@pytest.mark.parametrize("fails", [False, True], ids=["finishes late", "fails late"])
def test_of_two_generations_for_one_person_the_one_asked_for_last_stands(
    client: TestClient, out: Path, fails: bool
) -> None:
    _intake(client, ANN)
    first = _Held(ANN, fails=fails)
    assert _generate(client, ANN).status_code == 200
    assert _record(_pkg(out))["status"] == "completed" and _made_by(_pkg(out), 2, "ann@noaa.gov")
    before = {p.name: p.read_bytes() for p in _pkg(out).iterdir()}

    first.finish()
    assert {p.name: p.read_bytes() for p in _pkg(out).iterdir()} == before
    record = _record(_pkg(out))
    assert record["status"] == "completed" and not record.get("last_attempt_failed") and "error" not in record
    assert _nothing_half_built(out)


@pytest.mark.parametrize("fails", [False, True], ids=["finishes", "fails"])
def test_a_generation_that_ends_while_a_later_one_is_still_running_changes_nothing(
    client: TestClient, out: Path, fails: bool
) -> None:
    """Both are under way at once: only the token tells the first that the package no longer waits for it."""
    _intake(client, ANN)
    first = _Held(ANN, fails=fails)
    second = _Held(ANN)
    before = _snapshot(_pkg(out))
    first.finish()
    assert _snapshot(_pkg(out)) == before and _names(_pkg(out)) == UNDER_WAY
    assert _record(_pkg(out))["status"] == "generating"
    second.finish()
    assert _record(_pkg(out))["status"] == "completed" and _made_by(_pkg(out), 2, "ann@noaa.gov")
    assert _names(_pkg(out)) == COMPLETE and _nothing_half_built(out)


def test_a_generation_does_not_publish_into_a_package_that_waits_for_another_owner(client: TestClient, out: Path) -> None:
    """The note beside the record says for whom the package waits; a generation for anyone else is not it."""
    _intake(client, ANN)
    anns = _Held(ANN)
    note = _pkg(out) / ".pending.json"
    note.write_text(json.dumps({**_pending(_pkg(out)), "owner_email": "bob@noaa.gov"}))
    before = _snapshot(_pkg(out))
    anns.finish()
    assert _snapshot(_pkg(out)) == before and _nothing_half_built(out)


def test_a_generation_that_is_still_the_latest_is_published_as_before(client: TestClient, out: Path) -> None:
    """Held and let go with nothing in between: the hold itself changes nothing."""
    _intake(client, ANN)
    anns = _Held(ANN)
    assert _record(_pkg(out))["status"] == "generating" and _names(_pkg(out)) == UNDER_WAY
    assert "generation" not in _record(_pkg(out)) and len(_pending(_pkg(out))["generation"]) >= 32
    assert _pending(_pkg(out))["owner_email"] == "ann@noaa.gov"
    anns.finish()
    assert _record(_pkg(out))["status"] == "completed" and _names(_pkg(out)) == COMPLETE
    assert _made_by(_pkg(out), 1, "ann@noaa.gov")
    assert _nothing_half_built(out)


def test_every_generation_has_a_token_of_its_own(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    first = _record(_pkg(out))["generation"]
    assert _generate(client, ANN).status_code == 200
    second = _record(_pkg(out))["generation"]
    assert isinstance(first, str) and len(first) >= 32 and first != second
    assert "generation" not in client.get("/api/packages/pkg-PR-9", headers=ANN).json()


# ── P2: a regeneration that fails ───────────────────────────────────────────

def test_a_failed_regeneration_keeps_the_earlier_record_and_documents(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    good = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert good["status"] == "completed" and good["last_attempt_failed"] is False and len(good["documents"]) == 2
    files = {p.name: p.read_bytes() for p in _pkg(out).iterdir() if p.name != "package.json"}

    PLAN.fail.add(2)
    assert _generate(client, ANN).status_code == 200
    after = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert after["status"] == "completed" and after["last_attempt_failed"] is True
    assert after["last_attempt_at"]
    for key in ("documents", "created_at", "completed_at", "download_url", "total_amount", "checklist",
                "validation_passed", "validation_issues", "validation_warnings"):
        assert after[key] == good[key], key
    assert {p.name: p.read_bytes() for p in _pkg(out).iterdir() if p.name != "package.json"} == files
    assert "earlier" not in _record(_pkg(out))
    listed = client.get("/api/packages", headers=ANN).json()["packages"]
    assert [(p["status"], p["last_attempt_failed"], len(p["documents"])) for p in listed] == [("completed", True, 2)]
    for doc in after["documents"]:
        got = client.get(doc["download_url"], headers=ANN)
        assert got.status_code == 200 and got.content == files[doc["filename"]]
    assert client.get("/api/packages/pkg-PR-9/download", headers=ANN).content == files["pkg-PR-9.zip"]
    assert _nothing_half_built(out)

    # The next one that works is the package, with nothing said about a failure.
    assert _generate(client, ANN).status_code == 200
    again = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert again["status"] == "completed" and again["last_attempt_failed"] is False and again["last_attempt_at"] is None
    assert _made_by(_pkg(out), 3, "ann@noaa.gov")
    assert "last_attempt_failed" not in _record(_pkg(out))


def test_two_failed_regenerations_in_a_row_still_keep_the_earlier_one(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    PLAN.fail.update({2, 3})
    assert _generate(client, ANN).status_code == 200
    assert _generate(client, ANN).status_code == 200
    record = _record(_pkg(out))
    assert record["status"] == "completed" and record["last_attempt_failed"] is True
    assert _made_by(_pkg(out), 1, "ann@noaa.gov") and _names(_pkg(out)) == COMPLETE


def test_while_a_regeneration_runs_and_after_it_fails_the_earlier_documents_are_there(
    client: TestClient, out: Path
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    good = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    record = (_pkg(out) / "package.json").read_bytes()
    running = _Held(ANN, fails=True)
    during = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert during == {**good, "regenerating": True}         # the package is still the earlier one
    assert (_pkg(out) / "package.json").read_bytes() == record
    assert _made_by(_pkg(out), 1, "ann@noaa.gov")           # nothing on disk has changed yet
    running.finish()
    after = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert after["status"] == "completed" and after["regenerating"] is False and after["last_attempt_failed"] is True
    assert _made_by(_pkg(out), 1, "ann@noaa.gov")


def test_a_first_generation_that_fails_is_failed_as_before(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    PLAN.fail.add(1)
    assert _generate(client, ANN).status_code == 200
    shown = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert shown["status"] == "failed" and shown["documents"] == [] and shown["last_attempt_failed"] is False
    assert _names(_pkg(out)) == ["package.json"]
    # A failed record is nothing to keep: the next failure is a failure too.
    PLAN.fail.add(2)
    assert _generate(client, ANN).status_code == 200
    assert _record(_pkg(out))["status"] == "failed"


def test_the_workflow_app_keeps_the_earlier_documents_after_a_failed_regeneration(
    client: TestClient, out: Path
) -> None:
    made = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": "PROC-1", "owner_email": "ann@noaa.gov", "procurement_name": "Laptops"})
    assert made.status_code == 200
    _estimate(client, "PROC-1", ANN)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    good = client.get("/api/service/intakes/PROC-1", headers=TOKEN).json()["package"]
    assert good["ready"] is True and good["last_attempt_failed"] is False
    assert sorted(d["filename"] for d in good["documents"]) == ["IGCE-PROC-1.xlsx", "PACKAGE_SUMMARY.md"]

    PLAN.fail.add(2)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    after = client.get("/api/service/intakes/PROC-1", headers=TOKEN).json()["package"]
    assert after["ready"] is True and after["status"] == "completed" and after["last_attempt_failed"] is True
    assert after["documents"] == good["documents"]
    for doc in after["documents"]:
        got = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == doc["sha256"]
        assert got.content.endswith(b": generation 1 for ann@noaa.gov")

    assert _generate(client, ANN, "PROC-1").status_code == 200
    again = client.get("/api/service/intakes/PROC-1", headers=TOKEN).json()["package"]
    assert again["ready"] is True and again["last_attempt_failed"] is False
    assert again["documents"] != good["documents"]


# ── P3: a regeneration that succeeds ────────────────────────────────────────

def test_a_form_the_package_no_longer_has_is_gone_after_the_next_generation(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert client.put("/api/intake/PR-9", json={"is_it_purchase": True}, headers=ANN).status_code == 200
    assert _generate(client, ANN).status_code == 200
    form = "/api/files/packages/pkg-PR-9/Section_508-PR-9.pdf"
    assert "Section_508-PR-9.pdf" in _names(_pkg(out))
    assert client.get(form, headers=ANN).status_code == 200
    (_pkg(out) / "left-over").mkdir()
    (_pkg(out) / "left-over" / "old.pdf").write_bytes(b"old")

    assert client.put("/api/intake/PR-9", json={"is_it_purchase": False}, headers=ANN).status_code == 200
    assert _generate(client, ANN).status_code == 200
    assert _names(_pkg(out)) == COMPLETE
    assert client.get(form, headers=ANN).status_code == 404
    assert _made_by(_pkg(out), 2, "ann@noaa.gov")
    with zipfile.ZipFile(_pkg(out) / "pkg-PR-9.zip") as zf:
        assert sorted(zf.namelist()) == ["IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md"]


def test_a_form_the_package_no_longer_has_stays_when_the_next_generation_fails(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert client.put("/api/intake/PR-9", json={"is_it_purchase": True}, headers=ANN).status_code == 200
    assert _generate(client, ANN).status_code == 200
    assert client.put("/api/intake/PR-9", json={"is_it_purchase": False}, headers=ANN).status_code == 200
    PLAN.fail.add(2)
    assert _generate(client, ANN).status_code == 200
    assert client.get("/api/files/packages/pkg-PR-9/Section_508-PR-9.pdf", headers=ANN).status_code == 200
    names = [d["filename"] for d in client.get("/api/packages/pkg-PR-9", headers=ANN).json()["documents"]]
    assert "Section_508-PR-9.pdf" in names


# ── R2: a ready package stays the package while it is generated again ───────

def test_the_workflow_app_is_told_nothing_is_ready_while_a_regeneration_runs(client: TestClient, out: Path) -> None:
    """The earlier documents are about to be replaced: the app, which copies what is ready, is not given them."""
    _service_intake(client)
    first = _Held(ANN, "PROC-1")                            # what "not ready" looks like: a first generation
    not_ready = [client.get(f"/api/service/intakes/PROC-1/documents/{name}", headers=TOKEN)
                 for name in ("IGCE-PROC-1.xlsx", "PACKAGE_SUMMARY.md")]
    assert [r.status_code for r in not_ready] == [404, 404]
    first.finish()
    good = _service_package(client)
    assert good["ready"] is True and good["regenerating"] is False and len(good["documents"]) == 2
    assert good["status"] == "completed"
    shown_good = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()

    running = _Held(ANN, "PROC-1")
    during = _service_package(client)
    assert during["ready"] is False and during["documents"] == [] and during["regenerating"] is True
    assert during == _being_made_again(good)
    for doc, refused in zip(good["documents"], not_ready, strict=True):
        got = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert (got.status_code, got.json()) == (404, refused.json())
    # The wizard still shows the earlier package, and serves its documents.
    assert client.get("/api/packages/pkg-PROC-1", headers=ANN).json() == {**shown_good, "regenerating": True}
    listed = client.get("/api/packages", headers=ANN).json()["packages"]
    assert [(p["status"], p["regenerating"], len(p["documents"])) for p in listed] == [("completed", True, 2)]
    for doc in shown_good["documents"]:
        got = client.get(doc["download_url"], headers=ANN)
        assert got.status_code == 200 and got.content.endswith(b": generation 1 for ann@noaa.gov")

    running.finish()
    after = _service_package(client)
    assert after["ready"] is True and after["regenerating"] is False and after["last_attempt_failed"] is False
    assert after["documents"] != good["documents"]
    assert _made_by(_pkg(out, "PROC-1"), 2, "ann@noaa.gov", "PROC-1")
    assert ".pending.json" not in _names(_pkg(out, "PROC-1"))


def test_the_workflow_app_gets_the_earlier_documents_back_when_the_regeneration_it_waited_for_fails(
    client: TestClient, out: Path
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    good = _service_package(client)
    running = _Held(ANN, "PROC-1", fails=True)
    assert _service_package(client) == _being_made_again(good)
    running.finish()
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    for doc in good["documents"]:
        got = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == doc["sha256"]


def test_a_second_regeneration_that_fails_while_the_first_still_runs_keeps_the_earlier_package(
    client: TestClient, out: Path
) -> None:
    """The last one asked for stands: it failed, so the earlier package is kept and the first one's work is not used."""
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    good = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    first = _Held(ANN)
    PLAN.fail.add(3)
    assert _generate(client, ANN).status_code == 200
    after = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert after["status"] == "completed" and after["last_attempt_failed"] is True and after["regenerating"] is False
    assert after["documents"] == good["documents"] and _made_by(_pkg(out), 1, "ann@noaa.gov")
    before = _snapshot(_pkg(out))
    first.finish()
    assert _snapshot(_pkg(out)) == before and _names(_pkg(out)) == COMPLETE
    assert _nothing_half_built(out)


def test_a_failed_generation_over_another_persons_package_shows_nothing_of_theirs(client: TestClient, out: Path) -> None:
    """Ann's package was moved aside for Bob's generation; when that fails there is no earlier package of Bob's."""
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    intake = out / "sessions" / "intake-PR-9.json"
    intake.write_text(json.dumps({**json.loads(intake.read_text()), "owner_email": "bob@noaa.gov"}))
    PLAN.fail.add(2)
    assert _generate(client, BOB).status_code == 200
    shown = client.get("/api/packages/pkg-PR-9", headers=BOB).json()
    assert shown["status"] == "failed" and shown["documents"] == [] and shown["last_attempt_failed"] is False
    assert _names(_pkg(out)) == ["package.json"] and _record(_pkg(out))["owner_email"] == "bob@noaa.gov"
    kept = list((out / "packages" / ".replaced").iterdir())
    assert len(kept) == 1 and _made_by(kept[0], 1, "ann@noaa.gov")


def test_a_process_that_died_during_a_regeneration_leaves_the_earlier_package_ready(client: TestClient, out: Path) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    good, shown_good = _service_package(client), client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    _killed_during(out, ANN, "PROC-1")

    # No longer than a generation may take: it may be running in another replica.
    assert _service_package(client) == _being_made_again(good)
    _age(pkg, packages.STALE_BUILD_SECONDS - 60)
    assert _service_package(client) == _being_made_again(good)
    assert client.get("/api/packages/pkg-PROC-1", headers=ANN).json() == {**shown_good, "regenerating": True}

    _age(pkg, LONG_AGO)
    on_disk = _snapshot(pkg)
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown == {**shown_good, "last_attempt_failed": True, "last_attempt_at": _pending(pkg)["started_at"]}
    listed = client.get("/api/packages", headers=ANN).json()["packages"]
    assert [(p["status"], p["regenerating"], p["last_attempt_failed"]) for p in listed] == [("completed", False, True)]
    for doc in good["documents"]:
        got = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert got.status_code == 200 and got.content.endswith(b": generation 1 for ann@noaa.gov")
    assert _snapshot(pkg) == on_disk                        # reading writes nothing

    # The next generation that works is the package, with nothing said about the one that died.
    assert _generate(client, ANN, "PROC-1").status_code == 200
    again = _service_package(client)
    assert again["ready"] is True and again["last_attempt_failed"] is False and again["regenerating"] is False
    assert _made_by(pkg, 3, "ann@noaa.gov", "PROC-1") and ".pending.json" not in _names(pkg)


def test_a_process_that_died_during_a_first_generation_reads_as_failed(client: TestClient, out: Path) -> None:
    _service_intake(client)
    pkg = _pkg(out, "PROC-1")
    _killed_during(out, ANN, "PROC-1")
    assert client.get("/api/packages/pkg-PROC-1", headers=ANN).json()["status"] == "generating"
    assert _service_package(client)["status"] == "generating"

    _age(pkg, LONG_AGO)
    on_disk = _snapshot(pkg)
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown["status"] == "failed" and shown["documents"] == [] and shown["last_attempt_failed"] is False
    assert shown["regenerating"] is False
    assert all(c["status"] != "pending" for c in shown["checklist"])
    assert [p["status"] for p in client.get("/api/packages", headers=ANN).json()["packages"]] == ["failed"]
    served = _service_package(client)
    assert served["status"] == "failed" and served["ready"] is False and served["documents"] == []
    assert served["regenerating"] is False
    assert _snapshot(pkg) == on_disk

    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _service_package(client)["ready"] is True and _made_by(pkg, 2, "ann@noaa.gov", "PROC-1")


def test_a_generating_record_with_nothing_beside_it_is_failed_once_it_is_old(client: TestClient, out: Path) -> None:
    """Left by a version that kept no note beside the record, or by a start that died between its two writes."""
    _intake(client, ANN)
    _killed_during(out, ANN)
    (_pkg(out) / ".pending.json").unlink()
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).json()["status"] == "generating"
    for created_at in ((datetime.now(UTC) - timedelta(seconds=LONG_AGO)).isoformat(), "2026-12-01T00:00:00", "not a time"):
        (_pkg(out) / "package.json").write_text(json.dumps({**_record(_pkg(out)), "created_at": created_at}))
        assert client.get("/api/packages/pkg-PR-9", headers=ANN).json()["status"] == "failed", created_at


def test_startup_settles_what_generations_that_died_left_in_the_records(
    client: TestClient, out: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for number in ("PR-9", "PR-8", "PR-7"):
        _intake(client, ANN, number)
    assert _generate(client, ANN, "PR-9").status_code == 200            # generation 1
    _killed_during(out, ANN, "PR-9")                                    # 2: died regenerating, long ago
    _killed_during(out, ANN, "PR-8")                                    # 3: died on its first, long ago
    assert _generate(client, ANN, "PR-7").status_code == 200            # 4
    _killed_during(out, ANN, "PR-7")                                    # 5: under way now, for all anyone knows
    for number in ("PR-9", "PR-8"):
        _age(_pkg(out, number), LONG_AGO)
    started = _pending(_pkg(out, "PR-9"))["started_at"]
    untouched = _snapshot(_pkg(out, "PR-7"))
    good = {p.name: p.read_bytes() for p in _pkg(out, "PR-9").iterdir() if p.name not in ("package.json", ".pending.json")}
    earlier = _record(_pkg(out, "PR-9"))

    with caplog.at_level(logging.INFO), TestClient(app):
        pass

    record = _record(_pkg(out, "PR-9"))
    assert record.pop("last_attempt_failed") is True and record.pop("last_attempt_at") == started
    assert record.pop("last_attempt_error")
    assert record == earlier and record["status"] == "completed"
    assert {p.name: p.read_bytes() for p in _pkg(out, "PR-9").iterdir() if p.name != "package.json"} == good
    first = _record(_pkg(out, "PR-8"))
    assert first["status"] == "failed" and first["error"] and first["documents"] == []
    assert _names(_pkg(out, "PR-8")) == ["package.json"]
    assert _snapshot(_pkg(out, "PR-7")) == untouched
    said = [r.getMessage() for r in caplog.records if "never finished" in r.getMessage()]
    assert len(said) == 1 and "2" in said[0] and "PR-" not in said[0] and "ann@" not in said[0]


# ── R1: the record and the files change together ────────────────────────────

def test_a_completed_record_that_cannot_be_written_leaves_the_earlier_package_whole(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    good = _service_package(client)
    files = {name: content for name, content in _snapshot(pkg).items() if name != "package.json"}
    real = packages.json_file.write_atomic

    def fails_for_a_completed_record(path: Path, data: object, **how: bool) -> None:
        if isinstance(data, dict) and data.get("status") == "completed" and not data.get("last_attempt_failed"):
            raise OSError(28, "No space left on device")
        real(path, data, **how)

    monkeypatch.setattr(packages.json_file, "write_atomic", fails_for_a_completed_record)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    monkeypatch.setattr(packages.json_file, "write_atomic", real)

    # Nothing had been moved in: the package is the earlier one, record and files, and says the attempt failed.
    assert {name: content for name, content in _snapshot(pkg).items() if name != "package.json"} == files
    assert _made_by(pkg, 1, "ann@noaa.gov", "PROC-1")
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    assert _nothing_half_built(out)


def test_a_publish_that_fails_part_way_never_leaves_the_earlier_record_over_new_files(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    real, moved = os.replace, []

    def fails_at_the_second_file(src: object, dst: object, **kwargs: object) -> None:
        if Path(str(dst)).parent == pkg and ".building" in Path(str(src)).parts:
            moved.append(Path(str(dst)).name)
            if len(moved) == 2:
                raise OSError(5, "Input/output error")
        real(src, dst, **kwargs)

    monkeypatch.setattr(os, "replace", fails_at_the_second_file)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    monkeypatch.setattr(os, "replace", real)
    assert len(moved) == 2 and "package.json" not in moved          # the record goes in last

    # One file is the new generation's, the rest are the earlier one's: nothing here is a package to hand on.
    assert (pkg / moved[0]).read_bytes().endswith(b": generation 2 for ann@noaa.gov") or moved[0].endswith(".zip")
    record = _record(pkg)
    assert record["status"] == "failed" and record["documents"] == [] and record["error"]
    assert "last_attempt_failed" not in record and ".pending.json" not in _names(pkg)
    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "failed"
    assert served["last_attempt_failed"] is False
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown["status"] == "failed" and shown["documents"] == []
    assert _nothing_half_built(out)

    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _service_package(client)["ready"] is True and _made_by(pkg, 3, "ann@noaa.gov", "PROC-1")
    assert _names(pkg) == ["IGCE-PROC-1.xlsx", "PACKAGE_SUMMARY.md", "package.json", "pkg-PROC-1.zip"]


def test_a_file_that_cannot_be_cleared_after_publishing_is_logged_and_the_generation_stands(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _service_intake(client)
    assert client.put("/api/intake/PROC-1", json={"is_it_purchase": True}, headers=ANN).status_code == 200
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    assert "Section_508-PROC-1.pdf" in _names(pkg)
    assert client.put("/api/intake/PROC-1", json={"is_it_purchase": False}, headers=ANN).status_code == 200
    real = Path.unlink

    def cannot_remove_the_old_form(self: Path, missing_ok: bool = False) -> None:
        if self.name.startswith("Section_508"):
            raise PermissionError(13, "Permission denied")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", cannot_remove_the_old_form)
    with caplog.at_level(logging.WARNING, logger="app.api.routes.packages"):
        assert _generate(client, ANN, "PROC-1").status_code == 200
    monkeypatch.setattr(Path, "unlink", real)

    record = _record(pkg)
    assert record["status"] == "completed" and "last_attempt_failed" not in record
    assert sorted(d["filename"] for d in record["documents"]) == ["IGCE-PROC-1.xlsx", "PACKAGE_SUMMARY.md"]
    served = _service_package(client)
    assert served["ready"] is True and served["last_attempt_failed"] is False and served["regenerating"] is False
    for doc in served["documents"]:
        got = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert got.content.endswith(b": generation 2 for ann@noaa.gov")
        assert hashlib.sha256(got.content).hexdigest() == doc["sha256"]
    assert "Section_508-PROC-1.pdf" in _names(pkg)                  # still there; an earlier form, in no record
    said = [r.getMessage() for r in caplog.records if "pkg-PROC-1" in r.getMessage()]
    assert len(said) == 1 and "PermissionError" in said[0] and "ann@" not in said[0]
    assert _nothing_half_built(out)


def test_a_note_that_cannot_be_removed_after_publishing_does_not_keep_the_package_waiting(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service_intake(client)
    pkg = _pkg(out, "PROC-1")
    real = Path.unlink

    def cannot_remove_the_note(self: Path, missing_ok: bool = False) -> None:
        if self.name == ".pending.json":
            raise PermissionError(13, "Permission denied")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", cannot_remove_the_note)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    monkeypatch.setattr(Path, "unlink", real)
    assert ".pending.json" in _names(pkg) and _pending(pkg)["generation"] == _record(pkg)["generation"]
    served = _service_package(client)
    assert served["ready"] is True and served["regenerating"] is False and served["last_attempt_failed"] is False
    _age(pkg, LONG_AGO)
    served = _service_package(client)
    assert served["ready"] is True and served["regenerating"] is False and served["last_attempt_failed"] is False
    with TestClient(app):                                   # startup removes it, and changes nothing else
        pass
    assert ".pending.json" not in _names(pkg) and "last_attempt_failed" not in _record(pkg)


def test_a_process_that_died_part_way_through_publishing_leaves_nothing_that_reads_as_ready(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    _killed_during(out, ANN, "PROC-1", monkeypatch=monkeypatch)
    assert _record(pkg)["status"] == "completed"            # the earlier record, over files that are not all its own
    assert not _made_by(pkg, 1, "ann@noaa.gov", "PROC-1") and not _made_by(pkg, 2, "ann@noaa.gov", "PROC-1")

    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "generating"
    assert client.get("/api/packages/pkg-PROC-1", headers=ANN).json()["documents"] == []
    name = _record(pkg)["documents"][0]["filename"]
    assert client.get(f"/api/service/intakes/PROC-1/documents/{name}", headers=TOKEN).status_code == 404

    _age(pkg, LONG_AGO)
    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "failed"
    assert served["last_attempt_failed"] is False
    shown = client.get("/api/packages/pkg-PROC-1", headers=ANN).json()
    assert shown["status"] == "failed" and shown["documents"] == []

    with TestClient(app):
        pass
    assert _record(pkg)["status"] == "failed" and _record(pkg)["documents"] == []
    assert ".pending.json" not in _names(pkg)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert _service_package(client)["ready"] is True and _made_by(pkg, 3, "ann@noaa.gov", "PROC-1")


def test_a_generation_asked_for_after_one_died_publishing_does_not_keep_the_record_it_left(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked for before any restart has settled it. It fails: there is no earlier package to fall back on."""
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    pkg = _pkg(out, "PROC-1")
    _killed_during(out, ANN, "PROC-1", monkeypatch=monkeypatch)
    PLAN.fail.add(3)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    record = _record(pkg)
    assert record["status"] == "failed" and record["documents"] == [] and "last_attempt_failed" not in record
    assert _service_package(client)["ready"] is False and _service_package(client)["documents"] == []


# ── R3, R4: whose the number is, is decided under the lock ──────────────────

def test_a_start_that_was_overtaken_does_not_move_the_new_owners_package_aside(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ann asks for PR-9; before her request gets the lock the number is Bob's and he has generated."""
    _intake(client, ANN)
    reached, let_go = _pause_after(monkeypatch, "app.api.routes.packages.build_generation_data")
    anns = _Call(lambda c: _generate(c, ANN))
    assert reached.wait(WAIT)

    intake = out / "sessions" / "intake-PR-9.json"
    intake.write_text(json.dumps({**json.loads(intake.read_text()), "owner_email": "bob@noaa.gov"}))
    assert _generate(client, BOB).status_code == 200
    _is_bobs_and_complete(client, out, 1)
    before = _snapshot(_pkg(out))

    let_go.set()
    answer, missing = anns.result(), _generate(client, ANN, "PR-0")
    assert answer.status_code == missing.status_code == 404
    assert answer.json()["detail"].replace("PR-9", "PR-0") == missing.json()["detail"]
    assert _snapshot(_pkg(out)) == before and not (out / "packages" / ".replaced").exists()
    _is_bobs_and_complete(client, out, 1)
    assert PLAN.started == 1 and _nothing_half_built(out)


@pytest.mark.parametrize("who", [ANN, None], ids=["signed in", "sign-in off"])
def test_a_start_whose_intake_went_away_makes_nothing(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, who: dict | None
) -> None:
    if who is None:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    _intake(client, who)
    reached, let_go = _pause_after(monkeypatch, "app.api.routes.packages.build_generation_data")
    asked = _Call(lambda c: _generate(c, who))
    assert reached.wait(WAIT)
    assert client.delete("/api/intake/PR-9", headers=who).status_code == 200
    let_go.set()
    assert asked.result().status_code == 404
    assert not _pkg(out).exists() and PLAN.started == 0


def test_a_delete_that_was_overtaken_does_not_remove_the_new_owners_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ann asks to delete her package; before her request gets the lock the number is Bob's and he has generated."""
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    reached, let_go = _pause_after(monkeypatch, "app.identity.guard_package")
    anns = _Call(lambda c: c.delete("/api/packages/pkg-PR-9", headers=ANN))
    assert reached.wait(WAIT)

    intake = out / "sessions" / "intake-PR-9.json"
    intake.write_text(json.dumps({**json.loads(intake.read_text()), "owner_email": "bob@noaa.gov"}))
    assert _generate(client, BOB).status_code == 200
    _is_bobs_and_complete(client, out, 2)
    before = _snapshot(_pkg(out))

    let_go.set()
    answer, missing = anns.result(), client.delete("/api/packages/pkg-PR-0", headers=ANN)
    assert answer.status_code == missing.status_code == 404
    assert answer.json()["detail"].replace("PR-9", "PR-0") == missing.json()["detail"]
    assert _snapshot(_pkg(out)) == before
    _is_bobs_and_complete(client, out, 2)
    assert intake.exists() and client.get("/api/estimates/PR-9", headers=BOB).status_code == 200


def test_deleting_a_package_does_not_hold_the_event_loop() -> None:
    """It waits for a file lock: a plain function, which the framework runs on a worker thread."""
    assert not inspect.iscoroutinefunction(packages.delete_package)


def test_the_workflow_app_does_not_clear_a_leftover_that_has_become_someone_elses(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert client.delete("/api/intake/PROC-1", headers=ANN).status_code == 200      # the package is left behind
    pkg = _pkg(out, "PROC-1")
    reached, let_go = _pause_after(monkeypatch, "app.identity.left_behind_by_another")
    again = _Call(lambda c: c.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": "PROC-1", "owner_email": "ann@noaa.gov", "procurement_name": "Laptops"}))
    assert reached.wait(WAIT)
    (pkg / "package.json").write_text(json.dumps({**_record(pkg), "owner_email": "bob@noaa.gov"}))
    before = _snapshot(pkg)
    let_go.set()
    assert again.result().status_code == 409
    assert _snapshot(pkg) == before
    assert not (out / "sessions" / "intake-PROC-1.json").exists()


# ── R7: each use of the package's lock is one ───────────────────────────────

def test_starting_a_generation_waits_for_the_packages_lock(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    _intake(client, ANN)
    with packages.package_lock(out, "pkg-PR-9"):
        start = _Call(lambda c: _generate(c, ANN))
        assert start.waiting() and not _pkg(out).exists()
    assert start.result().status_code == 200 and _names(_pkg(out)) == UNDER_WAY


def test_publishing_waits_for_the_packages_lock(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    running = _Held(ANN)
    with packages.package_lock(out, "pkg-PR-9"):
        running.let_go()
        assert running.waiting() and _names(_pkg(out)) == UNDER_WAY
    running.finish()
    assert _names(_pkg(out)) == COMPLETE and _record(_pkg(out))["status"] == "completed"


def test_recording_a_failure_waits_for_the_packages_lock(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    running = _Held(ANN, fails=True)
    with packages.package_lock(out, "pkg-PR-9"):
        running.let_go()
        assert running.waiting() and _names(_pkg(out)) == UNDER_WAY and _record(_pkg(out))["status"] == "generating"
    running.finish()
    assert _names(_pkg(out)) == ["package.json"] and _record(_pkg(out))["status"] == "failed"


def test_deleting_a_package_waits_for_the_packages_lock(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    with packages.package_lock(out, "pkg-PR-9"):
        gone = _Call(lambda c: c.delete("/api/packages/pkg-PR-9", headers=ANN))
        assert gone.waiting() and _names(_pkg(out)) == COMPLETE
    assert gone.result().status_code == 200 and not _pkg(out).exists()


def test_the_workflow_app_clearing_a_leftover_waits_for_the_packages_lock(client: TestClient, out: Path) -> None:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert client.delete("/api/intake/PROC-1", headers=ANN).status_code == 200
    with packages.package_lock(out, "pkg-PROC-1"):
        again = _Call(lambda c: c.post("/api/service/intakes", headers=TOKEN, json={
            "external_ref": "PROC-1", "owner_email": "ann@noaa.gov", "procurement_name": "Laptops"}))
        assert again.waiting() and _pkg(out, "PROC-1").is_dir()
        assert not (out / "sessions" / "intake-PROC-1.json").exists()
    assert again.result().status_code == 200 and not _pkg(out, "PROC-1").exists()


def test_settling_a_dead_generation_at_startup_waits_for_the_packages_lock(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    _killed_during(out, ANN)
    _age(_pkg(out), LONG_AGO)
    with packages.package_lock(out, "pkg-PR-9"):
        settle = _Call(lambda c: packages.settle_unfinished(out))
        assert settle.waiting() and _names(_pkg(out)) == UNDER_WAY and _record(_pkg(out))["status"] == "generating"
    assert settle.result() == 1 and _record(_pkg(out))["status"] == "failed"


# ── A generation that a preparation asked for ───────────────────────────────
# "Prepare this purchase" asks for its forms under the run that is preparing.
# The generation is started, and published, only while that run is still the
# preparation's own: asked for again, or removed, it is overtaken like a
# generation whose package was asked for again.

def _preparation(out: Path, run_id: str, status: str = "pending", intake_id: str = "PR-9", *,
                 asked_ago: float = 0) -> None:
    asked = datetime.now(UTC) - timedelta(seconds=asked_ago)
    preparation_store.mutate(out, intake_id, lambda current: Preparation(
        intake_id=intake_id, run_id=run_id, status=status, started_at=asked.isoformat()))


def _start_for(run_id: str | None, intake_id: str = "PR-9") -> None:
    """As the preparation's run does it: start the package under its run, and make the documents at once."""
    tasks = BackgroundTasks()
    packages.start_package(PackageGenerateRequest(intake_id=intake_id, convert_to_pdf=False), tasks, get_settings(),
                           preparation_run=run_id)
    for task in tasks.tasks:
        task.func(*task.args, **task.kwargs)


class _HeldFor:
    """A generation a preparation's run asked for, on a thread of its own, held at its last document."""

    def __init__(self, run_id: str, *, fails: bool = False) -> None:
        number = PLAN.started + 1
        reached, self._let_go = PLAN.hold_generation(number)
        if fails:
            PLAN.fail.add(number)
        self.error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, args=(run_id,), daemon=True)
        self._thread.start()
        assert reached.wait(WAIT), "the generation never reached its last document"

    def _run(self, run_id: str) -> None:
        try:
            _start_for(run_id)
        except BaseException as e:  # noqa: BLE001 - shown by the test
            self.error = e

    def let_go(self) -> None:
        self._let_go.set()

    def waiting(self, seconds: float = 0.1) -> bool:
        self._thread.join(seconds)
        return self._thread.is_alive()

    def finish(self) -> None:
        self._let_go.set()
        self._thread.join(WAIT)
        assert not self._thread.is_alive() and self.error is None, self.error


@pytest.mark.parametrize("stored", [None, "another-run"])
def test_a_generation_is_not_started_for_a_run_that_is_not_the_preparation_s(
    client: TestClient, out: Path, stored: str | None
) -> None:
    _intake(client, ANN)
    if stored:
        _preparation(out, stored)
    with pytest.raises(preparation_store.NotCurrentError):
        _start_for("run-1")
    assert not _pkg(out).exists() and PLAN.started == 0 and _nothing_half_built(out)


def test_a_generation_not_started_for_its_run_leaves_a_ready_package_as_it_was(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    before = _snapshot(_pkg(out))
    _preparation(out, "newer")
    with pytest.raises(preparation_store.NotCurrentError):
        _start_for("run-1")
    assert _snapshot(_pkg(out)) == before and _names(_pkg(out)) == COMPLETE


@pytest.mark.parametrize("status", ["pending", "ready"])
def test_a_generation_for_the_run_that_is_still_the_preparation_s_is_published(
    client: TestClient, out: Path, status: str
) -> None:
    """The run may have ended meanwhile, ready (its forms were not waited for): the package is still its own."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    assert _pending(_pkg(out))["preparation"] == "run-1"
    _preparation(out, "run-1", status)
    held.finish()
    assert _record(_pkg(out))["status"] == "completed" and _names(_pkg(out)) == COMPLETE
    assert _made_by(_pkg(out), 1, "ann@noaa.gov") and _nothing_half_built(out)


def test_a_generation_whose_preparation_failed_meanwhile_publishes_nothing(client: TestClient, out: Path) -> None:
    """The run ran out of time, or stopped, with its forms still being made: it has no answers for them to match."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    _preparation(out, "run-1", "failed")
    held.finish()
    record = _record(_pkg(out))
    assert record["status"] == "failed" and record["documents"] == [] and _names(_pkg(out)) == ["package.json"]
    assert record["error"] == packages.PREPARATION_FAILED == (
        "The preparation that asked for these documents ended without a result before they were ready, so they "
        "were not kept.")
    assert _nothing_half_built(out)


def test_a_generation_whose_preparation_failed_meanwhile_leaves_the_ready_package_whole(
    client: TestClient, out: Path
) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    before = _snapshot(_pkg(out))
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    _preparation(out, "run-1", "failed")
    held.finish()
    after = _snapshot(_pkg(out))
    record, earlier = json.loads(after.pop("package.json")), json.loads(before.pop("package.json"))
    assert after == before and _made_by(_pkg(out), 1, "ann@noaa.gov")
    assert {key: record[key] for key in earlier} == earlier and record["status"] == "completed"
    assert record["last_attempt_failed"] is True and record["last_attempt_error"] == packages.PREPARATION_FAILED


def _past_the_limit() -> float:
    return get_settings().PREPARATION_TIMEOUT_SECONDS + 1


def test_a_generation_whose_preparation_ran_past_its_time_limit_meanwhile_publishes_nothing(
    client: TestClient, out: Path
) -> None:
    """Still stored as pending: the run has not said that it failed yet, or never will. A reader is told it failed."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    _preparation(out, "run-1", asked_ago=_past_the_limit())
    held.finish()
    record = _record(_pkg(out))
    assert record["status"] == "failed" and record["documents"] == [] and _names(_pkg(out)) == ["package.json"]
    assert record["error"] == packages.PREPARATION_FAILED and _nothing_half_built(out)


def test_a_generation_is_not_started_for_a_preparation_past_its_time_limit(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    _preparation(out, "run-1", asked_ago=_past_the_limit())
    with pytest.raises(preparation_store.NotCurrentError):
        _start_for("run-1")
    assert not _pkg(out).exists() and PLAN.started == 0 and _nothing_half_built(out)


def test_a_preparation_that_ended_ready_long_ago_still_has_its_forms_published(client: TestClient, out: Path) -> None:
    """Only a run still pending can be past its limit: one that gave its answers is served whenever its forms end."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    _preparation(out, "run-1", "ready", asked_ago=_past_the_limit())
    held.finish()
    assert _record(_pkg(out))["status"] == "completed" and _names(_pkg(out)) == COMPLETE


def test_a_generation_is_not_started_for_a_preparation_that_has_failed(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    _preparation(out, "run-1", "failed")
    with pytest.raises(preparation_store.NotCurrentError):
        _start_for("run-1")
    assert not _pkg(out).exists() and PLAN.started == 0 and _nothing_half_built(out)


def test_a_generation_nobody_s_preparation_asked_for_says_so_and_is_not_held_to_one(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _Held(ANN)
    assert "preparation" not in _pending(_pkg(out))
    _preparation(out, "newer")
    held.finish()
    assert _record(_pkg(out))["status"] == "completed" and _made_by(_pkg(out), 1, "ann@noaa.gov")


@pytest.mark.parametrize("change", ["asked for again", "removed"])
@pytest.mark.parametrize("fails", [False, True], ids=["finishes late", "fails late"])
def test_a_generation_whose_preparation_moved_on_publishes_nothing(
    client: TestClient, out: Path, change: str, fails: bool
) -> None:
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1", fails=fails)
    if change == "removed":
        preparation_store.delete(out, "PR-9")
    else:
        _preparation(out, "newer")
    held.finish()
    # Nothing was ready before: the package says that its generation failed, and holds no document.
    record = _record(_pkg(out))
    assert record["status"] == "failed" and record["documents"] == [] and _names(_pkg(out)) == ["package.json"]
    # What the generation failed with is recorded by its type: the text of an error is not kept.
    assert record["error"] == ("The documents could not be made (RuntimeError)." if fails
                               else packages.PREPARATION_MOVED_ON)
    assert _nothing_half_built(out)
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).json()["status"] == "failed"


def test_a_generation_whose_preparation_moved_on_leaves_the_ready_package_whole(client: TestClient, out: Path) -> None:
    _intake(client, ANN)
    assert _generate(client, ANN).status_code == 200
    before = _snapshot(_pkg(out))
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    _preparation(out, "newer")
    held.finish()
    after = _snapshot(_pkg(out))
    record = json.loads(after.pop("package.json"))
    earlier = json.loads(before.pop("package.json"))
    # Every document is the earlier generation's, and the record is still its record.
    assert after == before and _made_by(_pkg(out), 1, "ann@noaa.gov")
    assert {key: record[key] for key in earlier} == earlier and record["status"] == "completed"
    assert record["last_attempt_failed"] is True and record["last_attempt_error"] == packages.PREPARATION_MOVED_ON
    assert _nothing_half_built(out)


def test_a_generation_whose_preparation_moved_on_records_nothing_over_a_later_generation(
    client: TestClient, out: Path
) -> None:
    """Asked for again by the newer run as well: the package waits for that generation, and is left to it."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    first = _HeldFor("run-1")
    _preparation(out, "newer")
    second = _HeldFor("newer")
    before = _snapshot(_pkg(out))
    first.finish()
    assert _snapshot(_pkg(out)) == before and _pending(_pkg(out))["preparation"] == "newer"
    second.finish()
    assert _record(_pkg(out))["status"] == "completed" and _made_by(_pkg(out), 2, "ann@noaa.gov")
    assert _names(_pkg(out)) == COMPLETE and _nothing_half_built(out)


@pytest.mark.parametrize("change", ["asked for again", "removed"])
def test_a_preparation_cannot_move_on_while_its_generation_is_being_published(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """The run is looked up and the files are moved in with the preparation held: no moment lies between."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    reached, let_go = _pause_after(monkeypatch, "app.api.routes.packages._still_latest")
    held.let_go()
    assert reached.wait(WAIT)                   # found to be its run's, and about to move its files in
    if change == "removed":
        moving_on = _Call(lambda c: preparation_store.delete(out, "PR-9"))
    else:
        moving_on = _Call(lambda c: _preparation(out, "newer"))
    assert moving_on.waiting(0.1) and _names(_pkg(out)) == UNDER_WAY
    let_go.set()
    held.finish()
    moving_on.result()
    # The publish came first, whole; the preparation moved on after it.
    assert _record(_pkg(out))["status"] == "completed" and _names(_pkg(out)) == COMPLETE
    current = preparation_store.load(out, "PR-9")
    assert (current.run_id if current else None) == (None if change == "removed" else "newer")


def test_a_preparation_cannot_move_on_while_a_generation_is_being_started_for_it(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    _intake(client, ANN)
    _preparation(out, "run-1")
    # Read under the locks, just before the record and the note are written.
    reached, let_go = _pause_after(monkeypatch, "app.identity.package_record")
    starting = _Call(lambda c: _start_for("run-1"))
    assert reached.wait(WAIT) and not _pkg(out).exists()
    moving_on = _Call(lambda c: _preparation(out, "newer"))
    assert moving_on.waiting(0.1)
    let_go.set()
    starting.result()
    moving_on.result()
    assert _pending(_pkg(out))["preparation"] == "run-1" and preparation_store.load(out, "PR-9").run_id == "newer"


def test_deleting_a_package_while_its_preparation_s_generation_runs_ends_cleanly(client: TestClient, out: Path) -> None:
    """Deleting takes the package's lock and then the preparation's: the order a publish takes them in."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    assert client.delete("/api/packages/pkg-PR-9", headers=ANN).status_code == 200
    held.finish()
    assert not _pkg(out).exists() and preparation_store.load(out, "PR-9") is None and _nothing_half_built(out)


def _still_its_own(out: Path) -> None:
    """A write to the preparation that leaves it the same run's: it needs the preparation's lock, and no more."""
    def touch(current: Preparation | None) -> Preparation:
        assert current is not None and current.run_id == "run-1"
        return current

    preparation_store.mutate(out, "PR-9", touch)


def test_publishing_for_a_preparation_asks_for_the_packages_lock_before_the_preparation_s(
    client: TestClient, out: Path
) -> None:
    """The order of locks everywhere: taken the other way round, a publish and a removal could wait for each other."""
    _intake(client, ANN)
    _preparation(out, "run-1")
    held = _HeldFor("run-1")
    with packages.package_lock(out, "pkg-PR-9"):
        held.let_go()
        assert held.waiting() and _names(_pkg(out)) == UNDER_WAY
        # It waits for the package's lock holding nothing: the preparation can be written meanwhile.
        writing = _Call(lambda c: _still_its_own(out))
        assert not writing.waiting(2)
    held.finish()
    assert _record(_pkg(out))["status"] == "completed" and _names(_pkg(out)) == COMPLETE


def test_starting_for_a_preparation_asks_for_the_packages_lock_before_the_preparation_s(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    _intake(client, ANN)
    _preparation(out, "run-1")
    with packages.package_lock(out, "pkg-PR-9"):
        start = _Call(lambda c: _start_for("run-1"))
        assert start.waiting() and not _pkg(out).exists()
        writing = _Call(lambda c: _still_its_own(out))
        assert not writing.waiting(2)
    start.result()
    assert _names(_pkg(out)) == UNDER_WAY and _pending(_pkg(out))["preparation"] == "run-1"
