"""At startup, what generations that never finished left under packages/.building is removed.

A generation removes its own folder whatever its outcome, so one that is
still there was left by a process that died. Only folders old enough to be
that are removed: the backend runs with more than one replica, and a recent
folder may be a generation running in another one. Nothing else beside the
packages is touched, packages moved aside (.replaced) least of all.
"""
import json
import logging
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes import packages
from app.config import get_settings
from app.main import app


@pytest.fixture(autouse=True)
def out(temp_output_dir: Path, tmp_path: Path) -> Path:
    base = Path(get_settings().OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    return temp_output_dir


def _left(folder: Path, age_seconds: float) -> Path:
    folder.mkdir(parents=True)
    (folder / "IGCE-PR-9.xlsx").write_bytes(b"half a package")
    (folder / "sub").mkdir()
    (folder / "sub" / "x").write_bytes(b"x")
    then = time.time() - age_seconds
    for path in (folder / "sub" / "x", folder / "sub", folder / "IGCE-PR-9.xlsx", folder):
        os.utime(path, (then, then))
    return folder


def test_startup_removes_what_a_dead_generation_left(out: Path, caplog: pytest.LogCaptureFixture) -> None:
    building = out / "packages" / ".building"
    old = _left(building / "pkg-PR-9-0123456789abcdef", packages.STALE_BUILD_SECONDS + 60)
    older = _left(building / "pkg-PR-8-0123456789abcdef", 30 * 24 * 3600)
    recent = _left(building / "pkg-PR-7-0123456789abcdef", 5)
    lock = building / "pkg-PR-9.lock"
    lock.write_bytes(b"")
    os.utime(lock, (0, 0))
    aside = _left(out / "packages" / ".replaced" / "pkg-PR-9-20261208T000000000000Z", 30 * 24 * 3600)
    package = _left(out / "packages" / "pkg-PR-9", 30 * 24 * 3600)
    (package / "package.json").write_text(json.dumps({"id": "pkg-PR-9", "intake_id": "PR-9"}))

    with caplog.at_level(logging.INFO), TestClient(app):
        pass

    assert not old.exists() and not older.exists()
    assert recent.is_dir() and (recent / "IGCE-PR-9.xlsx").is_file()      # may be running in another replica
    assert lock.is_file()
    assert (aside / "IGCE-PR-9.xlsx").read_bytes() == b"half a package" and (aside / "sub" / "x").is_file()
    assert (package / "IGCE-PR-9.xlsx").is_file() and (package / "package.json").is_file()
    said = [r.getMessage() for r in caplog.records if ".building" in r.getMessage()]
    assert len(said) == 1 and "2" in said[0] and "PR-9" not in said[0]


@pytest.mark.parametrize("written", ["IGCE-PR-9.xlsx", "sub/x", "sub"])
def test_a_folder_is_as_old_as_the_newest_thing_in_it(out: Path, written: str) -> None:
    """Writing a document does not change the time of the folder it is in: a long generation is still running."""
    building = out / "packages" / ".building"
    running = _left(building / "pkg-PR-9-0123456789abcdef", packages.STALE_BUILD_SECONDS + 60)
    now = time.time()
    os.utime(running / written, (now, now))
    dead = _left(building / "pkg-PR-8-0123456789abcdef", packages.STALE_BUILD_SECONDS + 60)
    with TestClient(app):
        pass
    assert running.is_dir() and (running / "IGCE-PR-9.xlsx").is_file() and (running / "sub" / "x").is_file()
    assert not dead.exists()


def test_startup_with_nothing_left_says_nothing_and_makes_nothing(out: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), TestClient(app):
        pass
    assert not (out / "packages" / ".building").exists()
    assert [r for r in caplog.records if ".building" in r.getMessage()] == []


def test_a_link_left_there_is_not_followed(out: Path, tmp_path: Path) -> None:
    elsewhere = _left(tmp_path / "elsewhere", packages.STALE_BUILD_SECONDS + 60)
    building = out / "packages" / ".building"
    building.mkdir(parents=True)
    (building / "pkg-PR-9-link").symlink_to(elsewhere, target_is_directory=True)
    with TestClient(app):
        pass
    assert (elsewhere / "IGCE-PR-9.xlsx").is_file()
