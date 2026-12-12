"""One look at the disk that failed does not decide what a package is, or what is removed.

B-R5: a generation that worked reads its note again before it gives up on it.
B-R6: a folder under .building that cannot be listed is not passed over when its age is told.
B-R7: where a document's address really leads is asked link by link; a link
that could not be looked at is an error, not a document that is not there.
B-R9: a time written without a zone is UTC, whatever the server's own zone.
And removing an intake, or a package with its intake, removes the
preparation first: a run of it that is still current can then put no
estimate back for an intake that has gone.

Faults as in ``tests.faults``; packages made as in
``test_generation_belongs_to_its_request``, with its stand-in form filler.
"""
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes import intake as intake_route
from app.api.routes import packages
from app.config import get_settings
from app.estimates import store as estimate_store
from app.preparation import store as preparation_store
from app.preparation.models import Preparation
from tests import faults
from tests.test_api import test_generation_belongs_to_its_request as gen
from tests.test_api.test_generation_belongs_to_its_request import (
    ADMIN,
    ANN,
    LONG_AGO,
    TOKEN,
    _generate,
    _made_by,
    _nothing_half_built,
    _pkg,
    _service_intake,
    _service_package,
    _snapshot,
    out,  # noqa: F401 - the fixture every test here runs under
)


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
            fault.armed = False

    monkeypatch.setattr(packages, name, runs)


# ── B-R5: the note at the end of a generation that worked ───────────────────

@pytest.mark.parametrize("times", [1, 2])
def test_a_generation_that_worked_is_not_thrown_away_for_one_reading_of_its_note_that_failed(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, times: int  # noqa: F811
) -> None:
    """It was discarded and its note left: "not ready" to the workflow app for an hour, for one read error."""
    pkg, good = _a_ready_package(client, out)
    monkeypatch.setattr(packages, "NOTE_PAUSE_SECONDS", 0.0)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / ".pending.json", times=times, armed=False)
    _armed_during(monkeypatch, fault, "_still_latest")
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert fault.calls == times + 1

    assert _made_by(pkg, 2, "ann@noaa.gov", "PROC-1") and not (pkg / ".pending.json").exists()
    served = _service_package(client)
    assert served["ready"] is True and served["last_attempt_failed"] is False and served != good
    assert _nothing_half_built(out)


def test_a_note_that_still_cannot_be_read_is_given_up_on_after_a_few_readings_with_a_pause_between(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package(client, out)
    before = _snapshot(pkg)
    pauses: list[float] = []
    monkeypatch.setattr(packages.time, "sleep", pauses.append)
    fault = faults.fail(monkeypatch, "open", lambda p: p == pkg / ".pending.json", armed=False)
    _armed_during(monkeypatch, fault, "_still_latest")
    assert _generate(client, ANN, "PROC-1").status_code == 200
    assert fault.calls == packages.NOTE_READINGS == 3
    assert pauses == [packages.NOTE_PAUSE_SECONDS] * 2 and 0 < packages.NOTE_PAUSE_SECONDS <= 0.1
    after = _snapshot(pkg)
    assert {name: content for name, content in after.items() if name != ".pending.json"} == before
    assert _made_by(pkg, 1, "ann@noaa.gov", "PROC-1") and _nothing_half_built(out)


# ── B-R6: the age of a folder left under .building ──────────────────────────

def test_a_folder_left_under_building_is_not_swept_while_a_folder_in_it_cannot_be_listed(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """``os.walk`` passes over a folder it cannot list: what a running generation had just written was in it."""
    left = out / "packages" / ".building" / "pkg-PROC-1-left"
    (left / "sub").mkdir(parents=True)
    (left / "old.pdf").write_bytes(b"old")
    (left / "sub" / "may-be-new.pdf").write_bytes(b"new")
    long_ago = os.stat(left).st_mtime - LONG_AGO
    for path in (left / "old.pdf", left / "sub", left):         # not the file in sub: it is new
        os.utime(path, (long_ago, long_ago))
    assert packages.sweep_building(out) == 0                    # as it is: the newest thing in it is new

    os.utime(left / "sub" / "may-be-new.pdf", (long_ago, long_ago))
    fault = faults.fail(monkeypatch, "scandir", lambda p: p == left / "sub")
    with pytest.raises(OSError, match="Input/output error"):
        packages._newest_change(left)
    assert packages.sweep_building(out) == 0 and fault.calls == 2
    assert (left / "sub" / "may-be-new.pdf").is_file()
    fault.over()
    assert packages.sweep_building(out) == 1 and not left.exists()


def test_a_folder_that_went_while_its_age_was_told_is_gone_not_one_that_cannot_be_listed(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """A PDF conversion removes its own folder as it ends: the age is that of what is left."""
    left = out / "packages" / ".building" / "pkg-PROC-1-left"
    (left / ".pdf-abc").mkdir(parents=True)
    (left / "old.pdf").write_bytes(b"old")
    long_ago = os.stat(left).st_mtime - LONG_AGO
    for path in (left / "old.pdf", left / ".pdf-abc", left):
        os.utime(path, (long_ago, long_ago))
    for gone in (FileNotFoundError(2, "gone"), NotADirectoryError(20, "a file now")):
        fault = faults.fail(monkeypatch, "scandir", lambda p: p == left / ".pdf-abc", error=lambda gone=gone: gone)
        assert packages._newest_change(left) == long_ago and fault.calls == 1
        fault.over()
    faults.fail(monkeypatch, "scandir", lambda p: p == left / ".pdf-abc", error=lambda: FileNotFoundError(2, "gone"))
    assert packages.sweep_building(out) == 1 and not left.exists()


def test_a_dot_name_that_went_since_it_was_listed_is_not_published_and_one_that_cannot_be_looked_at_stops_it(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """A PDF conversion removes its own folder as it ends, perhaps between the listing and the look at it."""
    staging = out / "packages" / ".building" / "pkg-PROC-1-now"
    (staging / ".pdf-left").mkdir(parents=True)
    (staging / ".pdf-going").mkdir()
    for name in ("IGCE.xlsx", ".hidden.pdf", "package.json"):
        (staging / name).write_bytes(b"built")
    for gone in (FileNotFoundError(2, "gone"), NotADirectoryError(20, "a file now")):
        fault = faults.fail(monkeypatch, "lstat", lambda p: p == staging / ".pdf-going", error=lambda gone=gone: gone)
        assert sorted(entry.name for entry in packages._to_publish(staging)) == [".hidden.pdf", "IGCE.xlsx"]
        assert fault.calls == 1
        fault.over()
    faults.fail(monkeypatch, "lstat", lambda p: p == staging / ".pdf-going")
    with pytest.raises(OSError, match="Input/output error"):
        packages._to_publish(staging)


# ── B-R7: where a document's address really leads ───────────────────────────

@pytest.fixture
def behind_a_link(out: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: F811
    """The output directory is reached through a link, as a mounted volume often is. Gives the link."""
    link = tmp_path / "data"
    link.symlink_to(out)
    monkeypatch.setattr(get_settings(), "OUTPUT_DIR", str(link))
    return link


def test_one_link_that_could_not_be_looked_at_does_not_make_a_good_package_a_failed_one(
    client: TestClient, out: Path, behind_a_link: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """``Path.resolve()`` left the address as it was written: no document was "in the folder", and all were missing."""
    _, good = _a_ready_package(client, out)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == behind_a_link, times=1)
    assert _service_package(client) == good
    assert fault.calls >= 2                                     # met once, and the reading taken again


def test_a_link_that_cannot_be_looked_at_is_an_error_for_the_workflow_app_not_a_package_that_failed(
    client: TestClient, out: Path, behind_a_link: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _, good = _a_ready_package(client, out)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == behind_a_link)
    name = good["documents"][0]["filename"]
    for address in ("/api/service/intakes/PROC-1", f"/api/service/intakes/PROC-1/documents/{name}"):
        got = client.get(address, headers=TOKEN)
        assert got.status_code == 503 and "package" not in got.json(), address
    assert fault.calls >= 2
    fault.over()
    assert _service_package(client) == good
    assert client.get(f"/api/service/intakes/PROC-1/documents/{name}", headers=TOKEN).status_code == 200


def test_where_a_path_really_leads_is_none_only_when_the_filesystem_says_nothing_is_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "a.pdf").write_bytes(b"a")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "round").symlink_to(tmp_path / "round")
    assert packages.real_path(tmp_path / "link" / "a.pdf") == (tmp_path / "real" / "a.pdf").resolve()
    assert packages.real_path(tmp_path / "link" / ".." / "real" / "a.pdf") == (tmp_path / "real" / "a.pdf").resolve()
    assert packages.real_path(tmp_path / "link" / "none.pdf") is None
    assert packages.real_path(tmp_path / "real" / "a.pdf" / "inside") is None
    with pytest.raises(OSError, match="[Ss]ymbolic") as round_and_round:     # an OSError on every Python
        packages.real_path(tmp_path / "round" / "a.pdf")
    assert not isinstance(round_and_round.value, RuntimeError)
    faults.fail(monkeypatch, "lstat", lambda p: p == tmp_path / "link")
    with pytest.raises(OSError, match="Input/output error"):
        packages.real_path(tmp_path / "link" / "a.pdf")


def test_a_package_folder_whose_place_cannot_be_looked_at_is_not_said_to_be_no_package(
    client: TestClient, out: Path, behind_a_link: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package(client, out)
    assert packages._is_package_dir(behind_a_link, "pkg-PROC-1") is True
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == behind_a_link)
    with pytest.raises(OSError, match="Input/output error"):
        packages._is_package_dir(behind_a_link, "pkg-PROC-1")
    got = client.delete("/api/packages/pkg-PROC-1", headers=ANN)
    assert got.status_code == 503 and fault.calls >= 2
    fault.over()
    assert _service_package(client) == good and pkg.is_dir()


@pytest.mark.parametrize("times", [1, None])
def test_a_file_behind_a_link_that_cannot_be_looked_at_is_an_error_not_a_bad_address(
    client: TestClient, out: Path, behind_a_link: Path, monkeypatch: pytest.MonkeyPatch, times: int | None  # noqa: F811
) -> None:
    """The directory's own address stayed as it was written, the file's did not: "outside it", HTTP 400."""
    pkg, good = _a_ready_package(client, out)
    name = good["documents"][0]["filename"]
    address = f"/api/files/packages/pkg-PROC-1/{name}"
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == behind_a_link, times=times)
    got = client.get(address, headers=ANN)
    assert (got.status_code, got.json()) == (503, {"detail": "The file could not be read just now. Try again shortly."})
    assert fault.calls >= 1
    fault.over()
    got = client.get(address, headers=ANN)
    assert got.status_code == 200 and got.content == (pkg / name).read_bytes()


def test_an_address_that_leads_out_of_the_output_directory_is_still_a_bad_one(
    client: TestClient, out: Path, behind_a_link: Path, tmp_path: Path  # noqa: F811
) -> None:
    """Whether it leads to a file that is there, to nothing, or round in a circle."""
    _a_ready_package(client, out)
    (tmp_path / "outside.txt").write_text("not a document")
    (out / "packages" / "pkg-PROC-1" / "out.txt").symlink_to(tmp_path / "outside.txt")
    (out / "packages" / "pkg-PROC-1" / "round").symlink_to(out / "packages" / "pkg-PROC-1" / "round")
    for address, status in (
        ("/api/files/packages/pkg-PROC-1/out.txt", 400),
        ("/api/files/%2e%2e/outside.txt", 400),
        ("/api/files/%2e%2e/nothing-there.txt", 400),
        ("/api/files/packages/pkg-PROC-1/nothing-there.txt", 404),
        ("/api/files/packages/pkg-PROC-1/round", 404),
    ):
        assert client.get(address, headers=ADMIN).status_code == status, address


# ── B-R9: a time without a zone ─────────────────────────────────────────────

@pytest.fixture
def zone(monkeypatch: pytest.MonkeyPatch):
    """Set the server's own time zone for one test."""
    def set_zone(name: str) -> None:
        monkeypatch.setenv("TZ", name)
        time.tzset()

    yield set_zone
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(("name", "hours_ago", "stale"), [("Asia/Tokyo", 0.5, False), ("America/Denver", 2.0, True)])
def test_a_time_written_without_a_zone_is_utc_whatever_the_server_s_zone(
    zone, name: str, hours_ago: float, stale: bool
) -> None:
    """Read as the server's local time, the first would be nine hours old (stale) and the second five hours ahead."""
    zone(name)
    assert time.localtime().tm_gmtoff != 0
    written = (datetime.now(UTC) - timedelta(hours=hours_ago)).replace(tzinfo=None).isoformat()
    assert "+" not in written and not written.endswith("Z")
    assert packages._is_stale(written) is stale
    assert packages._when("2026-12-09T10:00:00") == datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    assert packages._when("2026-12-09T10:00:00+09:00") == datetime(2026, 12, 9, 1, 0, tzinfo=UTC)


def test_a_generation_asked_for_half_an_hour_ago_by_a_time_without_a_zone_is_still_under_way(
    client: TestClient, out: Path, zone  # noqa: F811
) -> None:
    pkg, good = _a_ready_package(client, out)
    zone("Asia/Tokyo")
    half_an_hour_ago = (datetime.now(UTC) - timedelta(minutes=30)).replace(tzinfo=None).isoformat()
    (pkg / ".pending.json").write_text(json.dumps({"generation": "0" * 32, "started_at": half_an_hour_ago}))
    assert _service_package(client) == gen._being_made_again(good)


# ── the preparation goes before the intake and the estimate ─────────────────

def _prepared(client: TestClient, out: Path) -> Path:  # noqa: F811
    """A ready package whose intake has an estimate and a preparation. Gives the intake's file."""
    _a_ready_package(client, out)
    preparation_store.mutate(out, "PROC-1", lambda current: Preparation(
        intake_id="PROC-1", run_id="run-1", status="pending", started_at=datetime.now(UTC).isoformat(), request={}))
    assert preparation_store.load(out, "PROC-1") is not None and estimate_store.load(out, "PROC-1") is not None
    return out / "sessions" / "intake-PROC-1.json"


def _watch_the_removals(monkeypatch: pytest.MonkeyPatch, out: Path, intake_file: Path, route: object) -> list:  # noqa: F811
    seen: list[tuple[str, bool, bool, bool]] = []

    def watched(name: str, store: object) -> None:
        real = store.delete

        def delete(output_dir: Path, intake_id: str) -> None:
            # What is still there as this goes: the intake, the estimate, the preparation.
            seen.append((name, intake_file.exists(), estimate_store.load(out, "PROC-1") is not None,
                         preparation_store.load(out, "PROC-1") is not None))
            real(output_dir, intake_id)

        monkeypatch.setattr(store, "delete", delete)

    watched("preparation", route.preparation_store)
    watched("estimate", route.estimate_store)
    return seen


@pytest.mark.parametrize("address", ["/api/intake/PROC-1", "/api/packages/pkg-PROC-1"])
def test_the_preparation_is_removed_before_the_intake_and_the_estimate(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, address: str  # noqa: F811
) -> None:
    """Removed after them, a run still current could write an estimate for an intake that had just gone."""
    intake_file = _prepared(client, out)
    route = intake_route if "/intake/" in address else packages
    seen = _watch_the_removals(monkeypatch, out, intake_file, route)
    assert client.delete(address, headers=ANN).status_code == 200
    assert seen == [("preparation", True, True, True), ("estimate", False, True, False)]
    assert not intake_file.exists() and estimate_store.load(out, "PROC-1") is None
    assert preparation_store.load(out, "PROC-1") is None


@pytest.mark.parametrize("address", ["/api/intake/PROC-1", "/api/packages/pkg-PROC-1"])
def test_a_run_that_was_current_writes_no_estimate_once_the_intake_has_gone(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, address: str  # noqa: F811
) -> None:
    """The run asks to write just as the estimate is about to go: by then it is not the preparation's run any more."""
    intake_file = _prepared(client, out)
    route = intake_route if "/intake/" in address else packages
    tried: list[str] = []
    real = estimate_store.delete

    def the_run_writes_first(output_dir: Path, intake_id: str) -> None:
        assert not intake_file.exists()
        try:
            preparation_store.if_current(out, "PROC-1", "run-1", lambda: tried.append("wrote"))
        except preparation_store.NotCurrentError:
            tried.append("refused")
        real(output_dir, intake_id)

    monkeypatch.setattr(route.estimate_store, "delete", the_run_writes_first)
    assert client.delete(address, headers=ANN).status_code == 200
    assert tried == ["refused"]
