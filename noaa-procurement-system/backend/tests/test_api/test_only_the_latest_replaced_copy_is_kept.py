"""Of a package moved aside under packages/.replaced, only the copy moved there last is kept.

Removing the earlier copies touches nothing else: not another package's
copies (not even one whose id begins with this package's), not the live
package, nothing a link points at, and nothing that is not named as a copy.

Everything here happens inside pytest's temporary directory.
"""
import fcntl
import logging
import os
from pathlib import Path

import pytest

from app import identity
from app.api.routes import packages
from app.config import get_settings
from tests import faults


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


# ── the copy just moved aside is the latest, whatever the names already there say ──

def _live(out: Path) -> Path:
    live = out / "packages" / "pkg-PR-9"
    live.mkdir()
    (live / "doc.pdf").write_bytes(b"%PDF-1.4 the package that was live a moment ago")
    return live


def test_the_copy_just_moved_aside_is_never_the_one_removed(out: Path) -> None:
    """A copy named for a later time was there already: the clock was ahead once, or another replica's is."""
    live = _live(out)
    _copy(out, "pkg-PR-9-20991231T000000000000Z")
    _copy(out, "pkg-PR-9-20261201T000000000000Z")
    with packages.package_lock(out, "pkg-PR-9"):
        packages._move_aside(out, "pkg-PR-9")
    assert not live.exists()
    kept = _names(out)
    assert len(kept) == 1 and kept[0] not in ("pkg-PR-9-20991231T000000000000Z", "pkg-PR-9-20261201T000000000000Z")
    moved = out / "packages" / ".replaced" / kept[0]
    assert (moved / "doc.pdf").read_bytes() == b"%PDF-1.4 the package that was live a moment ago"


@pytest.mark.parametrize("there", [
    ["pkg-PR-9-20991231T000000000000Z"],
    ["pkg-PR-9-20991231T000000000000Z", "pkg-PR-9-20991231T000000000000Z-3", "pkg-PR-9-20261201T000000000000Z"],
    ["pkg-PR-9-20261201T000000000000Z"],
    [],
])
def test_a_copy_is_named_for_a_later_time_than_every_copy_there_so_start_up_keeps_the_one_moved_last(
    out: Path, monkeypatch: pytest.MonkeyPatch, there: list[str]
) -> None:
    """The process died between the move and the removal of the earlier copies: start-up goes by the names."""
    class Died(BaseException):
        pass

    def dies(*args: object, **kwargs: object) -> int:
        raise Died

    live = _live(out)
    for name in there:
        _copy(out, name)
    with monkeypatch.context() as patched:
        patched.setattr(packages, "prune_replaced", dies)
        with pytest.raises(Died), packages.package_lock(out, "pkg-PR-9"):
            packages._move_aside(out, "pkg-PR-9")
    assert not live.exists()
    moved = [name for name in _names(out) if name not in there]
    assert len(moved) == 1 and packages.ASIDE_NAME.fullmatch(moved[0])["id"] == "pkg-PR-9"
    assert packages._copies_aside(out / "packages" / ".replaced")["pkg-PR-9"][-1] == moved[0]
    assert packages.sweep_replaced(out) == len(there)
    assert _names(out) == moved
    kept = out / "packages" / ".replaced" / moved[0]
    assert (kept / "doc.pdf").read_bytes() == b"%PDF-1.4 the package that was live a moment ago"


def test_copies_moved_aside_one_after_another_at_a_clock_that_stands_still_are_named_in_the_order_moved(
    out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(packages, "_stamp", lambda: "20261210T000000000000Z")
    monkeypatch.setattr(packages, "prune_replaced", lambda *args, **kwargs: 0)
    moved: list[str] = []
    for _ in range(12):                                 # past one digit of the count: "-10" is later than "-9"
        _live(out)
        with packages.package_lock(out, "pkg-PR-9"):
            packages._move_aside(out, "pkg-PR-9")
        moved.extend(name for name in _names(out) if name not in moved)
    assert len(moved) == 12
    assert packages._copies_aside(out / "packages" / ".replaced")["pkg-PR-9"] == moved


def test_a_place_aside_that_cannot_be_listed_moves_nothing(out: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Which names are there is then not known, and so not which name is later than all of them."""
    live = _live(out)
    faults.fail(monkeypatch, "listdir", lambda p: p == out / "packages" / ".replaced")
    with pytest.raises(identity.CannotReadError), packages.package_lock(out, "pkg-PR-9"):
        packages._move_aside(out, "pkg-PR-9")
    assert (live / "doc.pdf").is_file()


def test_the_copy_to_keep_stays_and_every_other_copy_of_the_package_goes(out: Path) -> None:
    kept = _copy(out, "pkg-PR-9-20261202T000000000000Z")
    _copy(out, "pkg-PR-9-20261201T000000000000Z")
    _copy(out, "pkg-PR-9-20261208T000000000000Z")
    other = _copy(out, "pkg-PR-7-20261208T000000000000Z")
    with packages.package_lock(out, "pkg-PR-9"):
        assert packages.prune_replaced(out, "pkg-PR-9", keep=kept.name) == 2
    assert _names(out) == [other.name, kept.name]


def test_a_copy_to_keep_that_is_not_there_removes_nothing(out: Path) -> None:
    """Nothing says then which copy is the latest moved: none goes on the word of a name that is no copy's."""
    _copy(out, "pkg-PR-9-20261201T000000000000Z")
    _copy(out, "pkg-PR-9-20261208T000000000000Z")
    assert packages.prune_replaced(out, "pkg-PR-9", keep="pkg-PR-9-20261209T000000000000Z") == 0
    assert len(_names(out)) == 2


@pytest.mark.parametrize("name", [
    "pkg-PR-9-٢٠٢٦١٢٠١T000000000000Z",                  # digits, but not the ones a time is written in
    "pkg-PR-9-20261201T000000000000Z-١",
    "pkg-PR-9-２０２６１２０１T000000000000Z",
])
def test_a_name_whose_digits_are_not_plain_ones_is_nobodys_copy(out: Path, name: str) -> None:
    assert packages.ASIDE_NAME.fullmatch(name) is None
    other, real = _copy(out, name), _copy(out, "pkg-PR-9-20261208T000000000000Z")
    assert packages.prune_replaced(out, "pkg-PR-9") == 0
    assert packages.sweep_replaced(out) == 0
    assert other.exists() and real.exists()


# ── start-up takes each package's lock for its own copies ───────────────────

def test_startup_holds_the_package_s_lock_while_its_earlier_copies_go(
    out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A generation moving that package aside in another replica then waits, and is not pruned under."""
    _copy(out, "pkg-PR-9-20261201T000000000000Z")
    _copy(out, "pkg-PR-9-20261208T000000000000Z")
    real, held = packages.prune_replaced, []

    def pruned(base: Path, package_id: str) -> int:
        with open(base / "packages" / ".building" / f"{package_id}.lock", "w") as another:
            try:
                fcntl.flock(another, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held.append(package_id)
            else:
                fcntl.flock(another, fcntl.LOCK_UN)
        return real(base, package_id)

    monkeypatch.setattr(packages, "prune_replaced", pruned)
    assert packages.sweep_replaced(out) == 1
    assert held == ["pkg-PR-9"]


def test_startup_passes_over_a_package_whose_lock_cannot_be_taken_and_goes_on_to_the_next(
    out: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for name in ("pkg-PR-7-20261101T000000000000Z", "pkg-PR-7-20261102T000000000000Z",
                 "pkg-PR-9-20261201T000000000000Z", "pkg-PR-9-20261208T000000000000Z"):
        _copy(out, name)
    (out / "packages" / ".building" / "pkg-PR-7.lock").mkdir(parents=True)      # no file can be opened under it
    with caplog.at_level(logging.WARNING):
        assert packages.sweep_replaced(out) == 1
    assert _names(out) == ["pkg-PR-7-20261101T000000000000Z", "pkg-PR-7-20261102T000000000000Z",
                           "pkg-PR-9-20261208T000000000000Z"]
    assert "The copies of pkg-PR-7 under .replaced could not be looked through (IsADirectoryError)" in caplog.text
