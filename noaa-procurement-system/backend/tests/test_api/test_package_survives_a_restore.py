"""A package's folder that was copied or restored is still the package it was.

B1: the note of a publish says, under ``before``, what stood in the folder
under each name before the first move, by inode, size and time of writing. A
copy or a restore of the data folder gives every file another inode. When the
note outlived a publish that had moved nothing, that alone made the earlier
package ``failed``, and start-up wrote it down. A folder in which EVERY named
file has another inode but the size and time of writing it had is a copy:
nothing was moved. Anything else is still a publish that moved a file in.

B-N3: once every inode differs the time of writing is all there is to go by,
so it must also be one the earlier package can have: before the generation of
the note was asked for.

Made as in ``test_package_is_handed_on_whole``, with its stand-in form filler.
"""
import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes import packages
from app.main import app
from tests.test_api import test_generation_belongs_to_its_request as gen
from tests.test_api.test_generation_belongs_to_its_request import (
    ANN,
    LONG_AGO,
    TOKEN,
    _age,
    _generate,
    _names,
    _pkg,
    _record,
    _service_intake,
    _service_package,
    _snapshot,
    out,  # noqa: F401 - the fixture every test here runs under
)
from tests.test_api.test_package_is_handed_on_whole import _a_publish_that_moved_nothing_and_never_said_so


def _restore(pkg: Path, *, with_times: bool = True) -> None:
    """Put a copy of the folder in its place, as cp -a, rsync -a or a restore from a backup would."""
    copy = pkg.parent.parent / "restored"
    shutil.copytree(pkg, copy, copy_function=shutil.copy2 if with_times else shutil.copy)
    was = {entry.name: entry.stat().st_ino for entry in pkg.iterdir()}
    shutil.rmtree(pkg)
    os.rename(copy, pkg)
    assert all(entry.stat().st_ino != was[entry.name] for entry in pkg.iterdir())      # another file under every name


def _long_ago(pkg: Path) -> None:
    """A long time passes: the note is that old, and so are the files, as the note says of them.

    ``_age`` alone moves the time the generation was asked for to before the
    earlier package's files were written, which no real folder shows.
    """
    back = LONG_AGO * 10**9
    note = gen._pending(pkg)
    for name, was in note["before"].items():
        if was is not None:
            found = os.stat(pkg / name)
            assert found.st_mtime_ns == was[2]
            os.utime(pkg / name, ns=(found.st_atime_ns, found.st_mtime_ns - back))
            was[2] -= back
    (pkg / ".pending.json").write_text(json.dumps(note))
    _age(pkg, LONG_AGO)


def _a_ready_package_under_a_note_that_outlived_its_publish(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> tuple[Path, dict]:
    _service_intake(client)
    assert _generate(client, ANN, "PROC-1").status_code == 200
    good = _service_package(client)
    assert good["ready"] is True and good["documents"]
    _a_publish_that_moved_nothing_and_never_said_so(client, out, monkeypatch, "died", "PROC-1")
    return _pkg(out, "PROC-1"), good


def _is_nothing_ready(client: TestClient, pkg: Path) -> None:
    """Not ready while the publish could be running, failed once it cannot be, and written down so at start-up."""
    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "generating"
    _age(pkg, LONG_AGO)
    served = _service_package(client)
    assert served["ready"] is False and served["documents"] == [] and served["status"] == "failed"
    with TestClient(app):
        pass
    assert _record(pkg)["status"] == "failed" and _record(pkg)["documents"] == []


def test_a_restored_folder_under_a_note_that_outlived_its_publish_is_still_the_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    before = _snapshot(pkg)
    _restore(pkg)
    assert _snapshot(pkg) == before

    # While the publish could still be running: the package being generated again, as before the restore.
    assert _service_package(client) == gen._being_made_again(good)
    _long_ago(pkg)
    # Once it cannot be: the earlier package, whole. Never ``failed``.
    assert _service_package(client) == {**good, "last_attempt_failed": True}
    for doc in good["documents"]:
        sent = client.get(f"/api/service/intakes/PROC-1/documents/{doc['filename']}", headers=TOKEN)
        assert sent.status_code == 200

    with TestClient(app):                                   # start-up settles it: the note does not linger
        pass
    record = _record(pkg)
    assert record["status"] == "completed" and record["last_attempt_failed"] is True
    assert record["documents"] == json.loads(before["package.json"])["documents"]
    assert ".pending.json" not in _names(pkg)
    assert _service_package(client) == {**good, "last_attempt_failed": True}


@pytest.mark.parametrize("moved", [1, 2, 3], ids=["one file moved in", "two moved in", "every document moved in"])
def test_a_restored_folder_that_holds_files_of_two_generations_is_still_nothing_ready(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, moved: int  # noqa: F811
) -> None:
    """The publish had moved files in, the record not yet, when the process died; then the folder was restored.

    The files moved in are as long as the ones they took the place of, as a
    package generated again for a small change can be: only the time of
    writing tells them apart once every inode has changed.
    """
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    named = sorted(gen._pending(pkg)["before"])
    assert len(named) == 3
    for number, name in enumerate(named[:moved]):
        document, built = pkg / name, pkg.parent / ".building" / "built"
        # The file that is replaced stays on disk under another name, so that
        # its inode is not handed to one of the copies made below.
        os.link(document, pkg.parent.parent / f"earlier-{number}")
        built.write_bytes(bytes(reversed(document.read_bytes())))
        os.replace(built, document)                         # what a publish does
    _restore(pkg)
    note = gen._pending(pkg)
    for name in named:                                      # by inode alone, every file has changed
        assert packages._fingerprint(pkg / name)[0] != note["before"][name][0]
        assert packages._fingerprint(pkg / name)[1] == note["before"][name][1]
    _is_nothing_ready(client, pkg)


def test_a_copy_that_did_not_keep_the_times_of_writing_is_not_taken_for_the_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Nothing then tells the files from ones a publish moved in: the safe side."""
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    _restore(pkg, with_times=False)
    _is_nothing_ready(client, pkg)


def _note_names_a_file_the_package_did_not_have(pkg: Path) -> None:
    note = gen._pending(pkg)
    note["before"]["Section_508-PROC-1.pdf"] = None
    (pkg / ".pending.json").write_text(json.dumps(note))


def test_a_restored_folder_is_the_package_when_a_name_the_publish_would_have_added_is_still_not_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, good = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    _note_names_a_file_the_package_did_not_have(pkg)
    _restore(pkg)
    assert _service_package(client) == gen._being_made_again(good)
    _long_ago(pkg)
    assert _service_package(client) == {**good, "last_attempt_failed": True}


def test_a_restored_folder_with_a_file_where_the_note_says_there_was_none_is_nothing_ready(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    _note_names_a_file_the_package_did_not_have(pkg)
    (pkg / "Section_508-PROC-1.pdf").write_bytes(b"moved in")
    _restore(pkg)
    _is_nothing_ready(client, pkg)


def test_files_put_in_place_of_some_but_not_all_are_not_a_copy(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Same bytes and times under two of the three names: a copy changes every file, so this was not one."""
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    named = sorted(gen._pending(pkg)["before"])
    assert len(named) == 3
    for name in named[:2]:
        document, fresh = pkg / name, pkg.parent / ".building" / "fresh"
        shutil.copy2(document, fresh)
        os.replace(fresh, document)
    _is_nothing_ready(client, pkg)


@pytest.mark.parametrize("damage", ["no inode", "not numbers", "a number short", "true for a number"])
def test_a_note_that_does_not_describe_a_file_as_a_publish_writes_it_counts_as_moved(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, damage: str  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    _restore(pkg)
    note = gen._pending(pkg)
    assert packages._moved_in(pkg, note) is False
    name = sorted(note["before"])[0]
    inode, size, written = note["before"][name]
    note["before"][name] = {"no inode": None, "not numbers": [str(inode), str(size), str(written)],
                            "a number short": [size, written], "true for a number": [True, size, written]}[damage]
    assert packages._moved_in(pkg, note) is True


# ── B-N3: the time of writing must be one the earlier package can have ──────

def test_a_file_of_another_size_that_carries_the_time_of_the_one_it_replaced_is_not_a_copy(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Every inode differs and every time of writing is as it was: only the size of one file tells."""
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    _restore(pkg)
    note = gen._pending(pkg)
    assert packages._moved_in(pkg, note) is False
    name = sorted(note["before"])[0]
    found = os.stat(pkg / name)
    (pkg / name).write_bytes((pkg / name).read_bytes() + b"!")
    os.utime(pkg / name, ns=(found.st_atime_ns, found.st_mtime_ns))
    inode, size, written = packages._fingerprint(pkg / name)
    assert inode != note["before"][name][0] and written == note["before"][name][2]
    assert size == note["before"][name][1] + 1
    assert packages._moved_in(pkg, note) is True
    _is_nothing_ready(client, pkg)


@pytest.mark.parametrize("written", ["after it", "at that very time"])
def test_files_written_no_earlier_than_the_generation_was_asked_for_are_not_taken_for_the_earlier_package(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, written: str  # noqa: F811
) -> None:
    """Sizes and times are as the note has them, under other inodes: yet no earlier package's file is that young."""
    from datetime import UTC, datetime

    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    note = gen._pending(pkg)
    asked_for = datetime.fromisoformat(note["started_at"])
    at = (asked_for - datetime(1970, 1, 1, tzinfo=UTC)).total_seconds()
    then = round(at * 10**6) * 1000 + (5 * 10**9 if written == "after it" else 0)
    for name, was in note["before"].items():
        os.utime(pkg / name, ns=(then, then))
        was[2] = then
        assert packages._fingerprint(pkg / name) == was
    (pkg / ".pending.json").write_text(json.dumps(note))
    assert packages._moved_in(pkg, gen._pending(pkg)) is False      # untouched: every file is the one it was
    _restore(pkg)
    assert packages._moved_in(pkg, gen._pending(pkg)) is True
    _is_nothing_ready(client, pkg)


@pytest.mark.parametrize("started_at", [None, "", "not a time", 7])
def test_a_note_that_does_not_say_when_its_generation_was_asked_for_vouches_for_no_copy(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, started_at: object  # noqa: F811
) -> None:
    pkg, _ = _a_ready_package_under_a_note_that_outlived_its_publish(client, out, monkeypatch)
    _restore(pkg)
    note = gen._pending(pkg)
    assert packages._moved_in(pkg, note) is False
    assert packages._moved_in(pkg, {**note, "started_at": started_at}) is True
