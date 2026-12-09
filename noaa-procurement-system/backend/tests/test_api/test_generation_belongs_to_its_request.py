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

The interleavings are real ones: the first generation's background task is
held inside the form filler while other requests are made, then let go.

Everything here happens inside pytest's temporary directory: the ``out``
fixture checks where OUTPUT_DIR points before any test sends anything.
"""
import hashlib
import json
import threading
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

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

    def finish(self) -> None:
        self._let_go.set()
        self._thread.join(WAIT)
        assert not self._thread.is_alive()
        assert self.answer is not None and self.answer.status_code == 200, self.answer


def _pkg(out: Path, intake_id: str = "PR-9") -> Path:
    return out / "packages" / f"pkg-{intake_id}"


def _record(pkg: Path) -> dict:
    return json.loads((pkg / "package.json").read_text())


def _names(pkg: Path) -> list[str]:
    return sorted(p.name for p in pkg.iterdir())


def _made_by(pkg: Path, number: int, owner: str, intake_id: str = "PR-9") -> bool:
    """Whether every document in the folder, the ZIP's included, is that generation's."""
    mark = f": generation {number} for {owner}".encode()
    files = [p for p in pkg.iterdir() if p.name != "package.json" and p.suffix != ".zip"]
    with zipfile.ZipFile(pkg / f"pkg-{intake_id}.zip") as zf:
        zipped = [zf.read(name) for name in zf.namelist()]
    return bool(files) and bool(zipped) and all(p.read_bytes().endswith(mark) for p in files) and all(
        content.endswith(mark) for content in zipped)


def _nothing_half_built(out: Path) -> bool:
    building = out / "packages" / ".building"
    return not building.exists() or not any(p.is_dir() for p in building.iterdir())


COMPLETE = ["IGCE-PR-9.xlsx", "PACKAGE_SUMMARY.md", "package.json", "pkg-PR-9.zip"]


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


def test_a_generation_that_is_still_the_latest_is_published_as_before(client: TestClient, out: Path) -> None:
    """Held and let go with nothing in between: the hold itself changes nothing."""
    _intake(client, ANN)
    anns = _Held(ANN)
    assert _record(_pkg(out))["status"] == "generating" and _names(_pkg(out)) == ["package.json"]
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
    running = _Held(ANN, fails=True)
    during = client.get("/api/packages/pkg-PR-9", headers=ANN).json()
    assert during["status"] == "generating"
    assert _made_by(_pkg(out), 1, "ann@noaa.gov")           # nothing on disk has changed yet
    running.finish()
    assert client.get("/api/packages/pkg-PR-9", headers=ANN).json()["status"] == "completed"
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
