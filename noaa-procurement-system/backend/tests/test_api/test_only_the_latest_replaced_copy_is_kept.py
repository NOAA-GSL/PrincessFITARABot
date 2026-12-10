"""Of a package moved aside under packages/.replaced, only the copy moved there last is kept.

Removing the earlier copies touches nothing else: not another package's
copies (not even one whose id begins with this package's), not the live
package, nothing a link points at, and nothing that is not named as a copy.

Everything here happens inside pytest's temporary directory.
"""
import os
from pathlib import Path

import pytest

from app.api.routes import packages
from app.config import get_settings


@pytest.fixture
def out(temp_output_dir: Path, tmp_path: Path) -> Path:
    base = Path(get_settings().OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    (temp_output_dir / "packages" / ".replaced").mkdir(parents=True, exist_ok=True)
    return temp_output_dir


def _copy(out: Path, name: str) -> Path:
    folder = out / "packages" / ".replaced" / name
    folder.mkdir(parents=True)
    (folder / "doc.pdf").write_bytes(b"%PDF-1.4 " + name.encode())
    return folder


def _names(out: Path) -> list[str]:
    return sorted(os.listdir(out / "packages" / ".replaced"))


def test_the_latest_copy_is_the_one_the_name_says_not_the_one_written_last(out: Path) -> None:
    old = _copy(out, "pkg-PR-9-20261201T000000000000Z")
    same_moment = _copy(out, "pkg-PR-9-20261208T000000000000Z")
    latest = _copy(out, "pkg-PR-9-20261208T000000000000Z-1")
    os.utime(latest, (1, 1))            # a restore changes the folders' own times
    with packages.package_lock(out, "pkg-PR-9"):
        assert packages.prune_replaced(out, "pkg-PR-9") == 2
    assert not old.exists() and not same_moment.exists()
    assert (latest / "doc.pdf").exists()


def test_other_packages_copies_and_other_things_there_stay(out: Path) -> None:
    _copy(out, "pkg-PR-9-20261201T000000000000Z")
    _copy(out, "pkg-PR-9-20261208T000000000000Z")
    # Another package whose id begins with this one's, and one moved aside once.
    _copy(out, "pkg-PR-9-B-20261101T000000000000Z")
    _copy(out, "pkg-PR-9-B-20261102T000000000000Z")
    _copy(out, "pkg-PR-7-20261101T000000000000Z")
    _copy(out, "notes")                 # not named as anyone's copy
    live = out / "packages" / "pkg-PR-9"
    live.mkdir()
    (live / "package.json").write_text("{}")
    with packages.package_lock(out, "pkg-PR-9"):
        assert packages.prune_replaced(out, "pkg-PR-9") == 1
    assert _names(out) == ["notes", "pkg-PR-7-20261101T000000000000Z", "pkg-PR-9-20261208T000000000000Z",
                           "pkg-PR-9-B-20261101T000000000000Z", "pkg-PR-9-B-20261102T000000000000Z"]
    assert (live / "package.json").exists()


def test_a_single_copy_stays(out: Path) -> None:
    only = _copy(out, "pkg-PR-9-20261201T000000000000Z")
    assert packages.prune_replaced(out, "pkg-PR-9") == 0
    assert (only / "doc.pdf").exists()


def test_nothing_is_removed_through_a_link(out: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("not a copy")
    aside = out / "packages" / ".replaced"
    # An earlier "copy" that is a link, and an earlier real copy with a link inside it.
    os.symlink(elsewhere, aside / "pkg-PR-9-20261201T000000000000Z")
    with_link = _copy(out, "pkg-PR-9-20261202T000000000000Z")
    os.symlink(elsewhere, with_link / "inside")
    _copy(out, "pkg-PR-9-20261208T000000000000Z")
    assert packages.prune_replaced(out, "pkg-PR-9") == 1
    assert (elsewhere / "keep.txt").read_text() == "not a copy"
    assert os.path.islink(aside / "pkg-PR-9-20261201T000000000000Z")        # left as it is
    assert not with_link.exists()


def test_a_replaced_folder_that_is_a_link_is_left_alone(out: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for name in ("pkg-PR-9-20261201T000000000000Z", "pkg-PR-9-20261208T000000000000Z"):
        (elsewhere / name).mkdir()
    aside = out / "packages" / ".replaced"
    aside.rmdir()
    os.symlink(elsewhere, aside)
    assert packages.prune_replaced(out, "pkg-PR-9") == 0
    assert packages.sweep_replaced(out) == 0
    assert len(os.listdir(elsewhere)) == 2


def test_with_no_replaced_folder_there_is_nothing_to_do(out: Path) -> None:
    (out / "packages" / ".replaced").rmdir()
    assert packages.prune_replaced(out, "pkg-PR-9") == 0
    assert packages.sweep_replaced(out) == 0


def test_startup_leaves_each_package_its_latest_copy(out: Path) -> None:
    _copy(out, "pkg-PR-9-20261201T000000000000Z")
    _copy(out, "pkg-PR-9-20261208T000000000000Z")
    _copy(out, "pkg-PR-7-20261101T000000000000Z")
    _copy(out, "pkg-PR-7-20261103T000000000000Z")
    _copy(out, "pkg-PR-7-20261102T000000000000Z")
    _copy(out, "pkg-PR-5-20261101T000000000000Z")
    assert packages.sweep_replaced(out) == 3
    assert _names(out) == ["pkg-PR-5-20261101T000000000000Z", "pkg-PR-7-20261103T000000000000Z",
                           "pkg-PR-9-20261208T000000000000Z"]
