"""Locked JSON store for sourcing results."""
from datetime import UTC, datetime, timedelta

import pytest

from app.models.sourcing import CheckResult, Sourcing, SourcingEntry
from app.sourcing import store


def _new(intake_id="PR-1"):
    now = datetime.now(UTC).isoformat()
    return Sourcing(intake_id=intake_id, created_at=now, updated_at=now)


def test_load_is_none_when_nothing_is_stored(tmp_path):
    assert store.load(tmp_path, "PR-1") is None
    # Reading never creates the directory.
    assert not (tmp_path / "sourcing").exists()


def test_mutate_creates_and_counts_revisions(tmp_path):
    first = store.mutate(tmp_path, "PR-1", lambda current: current or _new())
    second = store.mutate(tmp_path, "PR-1", lambda current: current)
    assert (first.revision, second.revision) == (1, 2)
    assert store.load(tmp_path, "PR-1").revision == 2


def test_mutate_writes_nothing_when_fn_raises(tmp_path):
    store.mutate(tmp_path, "PR-1", lambda current: current or _new())

    def boom(current):
        raise RuntimeError("abort")

    with pytest.raises(RuntimeError):
        store.mutate(tmp_path, "PR-1", boom)
    assert store.load(tmp_path, "PR-1").revision == 1


def test_delete_removes_the_file_and_keeps_the_lock(tmp_path):
    store.mutate(tmp_path, "PR-1", lambda current: current or _new())
    store.delete(tmp_path, "PR-1")
    assert store.load(tmp_path, "PR-1") is None
    assert (tmp_path / "sourcing" / "sourcing-PR-1.lock").exists()


def test_delete_of_nothing_creates_no_lock(tmp_path):
    store.delete(tmp_path, "PR-9")
    assert not (tmp_path / "sourcing").exists()


def test_delete_of_nothing_creates_no_lock_in_an_existing_dir(tmp_path):
    store.mutate(tmp_path, "PR-1", lambda current: current or _new())
    store.delete(tmp_path, "PR-9")
    assert not (tmp_path / "sourcing" / "sourcing-PR-9.lock").exists()


def test_a_running_check_goes_stale():
    old = (datetime.now(UTC) - timedelta(seconds=store.STALE_SECONDS + 1)).isoformat()
    assert CheckResult(status="running", started_at=old).is_stale()
    assert not CheckResult(status="running", started_at=datetime.now(UTC).isoformat()).is_stale()
    assert not CheckResult(status="done").is_stale()


def test_entry_round_trips(tmp_path):
    def apply(current):
        sourcing = current or _new()
        sourcing.entries.append(SourcingEntry(
            id="line-a", subject="line", line_id="a", item=["UPS", "SMT1500C", "APC"],
            checks={"sam_manufacturer": CheckResult()},
        ))
        return sourcing

    store.mutate(tmp_path, "PR-1", apply)
    entry = store.load(tmp_path, "PR-1").entries[0]
    assert entry.checks["sam_manufacturer"].status == "idle"


def test_a_naive_started_at_is_read_as_utc():
    old = (datetime.now(UTC) - timedelta(seconds=store.STALE_SECONDS + 1)).replace(tzinfo=None)
    recent = datetime.now(UTC).replace(tzinfo=None)
    assert CheckResult(status="running", started_at=old.isoformat()).is_stale()
    assert not CheckResult(status="running", started_at=recent.isoformat()).is_stale()


def test_an_unparseable_started_at_counts_as_stale():
    assert CheckResult(status="running", started_at="garbage").is_stale()


def test_a_running_check_without_started_at_counts_as_stale():
    assert CheckResult(status="running").is_stale()
    assert not CheckResult(status="idle").is_stale()


def test_mutate_replaces_a_corrupt_file(tmp_path, caplog):
    path = tmp_path / "sourcing" / "sourcing-PR-1.json"
    path.parent.mkdir()
    path.write_text('{"secret-token": not json')
    seen = []

    def fn(current):
        seen.append(current)
        return _new()

    store.mutate(tmp_path, "PR-1", fn)
    assert seen == [None]
    assert store.load(tmp_path, "PR-1").intake_id == "PR-1"
    assert "PR-1" in caplog.text and "secret-token" not in caplog.text


def test_mutate_replaces_a_file_that_is_not_utf8(tmp_path):
    path = tmp_path / "sourcing" / "sourcing-PR-1.json"
    path.parent.mkdir()
    path.write_bytes(b"\xff\xfe\x00bad")
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    assert store.load(tmp_path, "PR-1") is not None


@pytest.mark.parametrize("content", [None, "{broken"])
def test_a_value_error_from_fn_leaves_the_file_untouched(tmp_path, content):
    path = tmp_path / "sourcing" / "sourcing-PR-1.json"
    if content is None:
        store.mutate(tmp_path, "PR-1", lambda current: _new())
        content = path.read_text()
    else:
        path.parent.mkdir()
        path.write_text(content)

    def boom(current):
        raise ValueError("bug")

    with pytest.raises(ValueError):
        store.mutate(tmp_path, "PR-1", boom)
    assert path.read_text() == content
