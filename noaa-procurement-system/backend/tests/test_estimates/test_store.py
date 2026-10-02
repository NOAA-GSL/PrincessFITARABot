"""Tests for the file-backed estimate store."""
import json
import threading
from pathlib import Path

import pytest

from app.estimates import store
from app.models.estimate import Estimate, EstimateLine, PriceSource


def _new(intake_id: str = "PR-1") -> Estimate:
    return Estimate(
        intake_id=intake_id,
        created_at="2026-10-01T00:00:00+00:00",
        updated_at="2026-10-01T00:00:00+00:00",
    )


def _source(price: float) -> PriceSource:
    return PriceSource(
        id="s1", source_type="gsa_advantage", name="GSA Advantage",
        reference="https://www.gsaadvantage.gov/item/123",
        unit_price=price, as_of_date="2026-09-30",
    )


def test_load_returns_none_when_missing(tmp_path: Path) -> None:
    assert store.load(tmp_path, "PR-1") is None


def test_mutate_creates_and_load_round_trips(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    loaded = store.load(tmp_path, "PR-1")
    assert loaded is not None
    assert loaded.intake_id == "PR-1"
    assert (tmp_path / "estimates" / "estimate-PR-1.json").exists()


def test_mutate_passes_current_estimate_and_bumps_updated_at(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())

    def add_line(current: Estimate | None) -> Estimate:
        assert current is not None
        current.lines.append(EstimateLine(id="l1", description="Widget"))
        return current

    updated = store.mutate(tmp_path, "PR-1", add_line)
    assert [ln.id for ln in updated.lines] == ["l1"]
    assert updated.updated_at != "2026-10-01T00:00:00+00:00"


def test_mutate_writes_nothing_when_fn_raises(tmp_path: Path) -> None:
    def boom(current: Estimate | None) -> Estimate:
        raise RuntimeError("abort")

    with pytest.raises(RuntimeError):
        store.mutate(tmp_path, "PR-1", boom)
    assert store.load(tmp_path, "PR-1") is None


def test_concurrent_mutations_do_not_lose_updates(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())

    def add(line_id: str) -> None:
        def apply(current: Estimate | None) -> Estimate:
            assert current is not None
            current.lines.append(EstimateLine(id=line_id, description=line_id))
            return current
        store.mutate(tmp_path, "PR-1", apply)

    threads = [threading.Thread(target=add, args=(f"l{i}",)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    loaded = store.load(tmp_path, "PR-1")
    assert loaded is not None
    assert sorted(ln.id for ln in loaded.lines) == sorted(f"l{i}" for i in range(20))


def test_delete_removes_estimate_and_is_idempotent(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    assert store.exists(tmp_path, "PR-1")
    store.delete(tmp_path, "PR-1")
    assert store.load(tmp_path, "PR-1") is None
    assert not store.exists(tmp_path, "PR-1")
    store.delete(tmp_path, "PR-1")


def test_delete_waits_for_a_mutation_in_flight(tmp_path: Path) -> None:
    """A delete that lands mid-write must not be undone by that write."""
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    inside = threading.Event()
    release = threading.Event()

    def slow(current: Estimate | None) -> Estimate:
        assert current is not None
        inside.set()
        release.wait(timeout=5)
        return current

    writer = threading.Thread(target=store.mutate, args=(tmp_path, "PR-1", slow))
    writer.start()
    assert inside.wait(timeout=5)

    deleter = threading.Thread(target=store.delete, args=(tmp_path, "PR-1"))
    deleter.start()
    deleter.join(timeout=0.3)
    assert deleter.is_alive(), "delete should block while a mutation holds the lock"

    release.set()
    writer.join(timeout=5)
    deleter.join(timeout=5)
    assert store.load(tmp_path, "PR-1") is None


def test_delete_keeps_the_lock_file_so_the_lock_stays_exclusive(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    store.delete(tmp_path, "PR-1")
    assert (tmp_path / "estimates" / "estimate-PR-1.lock").exists()


def test_non_finite_numbers_are_never_written(tmp_path: Path) -> None:
    def apply(current: Estimate | None) -> Estimate:
        estimate = _new()
        line = EstimateLine(id="l1", description="Widget", sources=[_source(10)])
        # Bypass validation the way a future bug might.
        line.sources[0].unit_price = float("inf")
        estimate.lines.append(line)
        return estimate

    with pytest.raises(ValueError):
        store.mutate(tmp_path, "PR-1", apply)
    assert store.load(tmp_path, "PR-1") is None


def test_derived_estimated_value_without_estimate(tmp_path: Path) -> None:
    assert store.derived_estimated_value(tmp_path, "PR-1") == (False, None)


def test_derived_estimated_value_is_none_until_ready(tmp_path: Path) -> None:
    def apply(current: Estimate | None) -> Estimate:
        estimate = _new()
        estimate.lines.append(EstimateLine(id="l1", description="Widget"))
        return estimate

    store.mutate(tmp_path, "PR-1", apply)
    assert store.derived_estimated_value(tmp_path, "PR-1") == (True, None)


def test_derived_estimated_value_survives_an_unreadable_estimate_file(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    store.estimate_path(tmp_path, "PR-1").write_text("{not json")
    assert store.derived_estimated_value(tmp_path, "PR-1") == (True, None)


def test_derived_estimated_value_is_base_year_total_when_ready(tmp_path: Path) -> None:
    def apply(current: Estimate | None) -> Estimate:
        estimate = _new()
        estimate.lines.append(
            EstimateLine(id="l1", description="Widget", quantity=3, sources=[_source(1500.5)])
        )
        return estimate

    store.mutate(tmp_path, "PR-1", apply)
    assert store.derived_estimated_value(tmp_path, "PR-1") == (True, "4501.50")


def test_revision_counts_every_write(tmp_path: Path) -> None:
    first = store.mutate(tmp_path, "PR-1", lambda current: _new())
    assert first.revision == 1

    def touch(current: Estimate | None) -> Estimate:
        assert current is not None
        return current

    assert store.mutate(tmp_path, "PR-1", touch).revision == 2
    # Replacing the estimate with a fresh record must not restart the count.
    assert store.mutate(tmp_path, "PR-1", lambda current: _new()).revision == 3
    loaded = store.load(tmp_path, "PR-1")
    assert loaded is not None
    assert loaded.revision == 3


def test_an_estimate_stored_without_a_revision_loads_as_zero(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    path = store.estimate_path(tmp_path, "PR-1")
    data = json.loads(path.read_text())
    del data["revision"]
    path.write_text(json.dumps(data))
    loaded = store.load(tmp_path, "PR-1")
    assert loaded is not None
    assert loaded.revision == 0


def test_delete_waits_for_a_mutation_that_is_creating_the_estimate(tmp_path: Path) -> None:
    """A first write in flight has no estimate file yet, only the lock."""
    in_fn = threading.Event()
    release = threading.Event()

    def slow_create(current: Estimate | None) -> Estimate:
        in_fn.set()
        release.wait(timeout=5)
        return _new()

    writer = threading.Thread(target=lambda: store.mutate(tmp_path, "PR-1", slow_create))
    writer.start()
    assert in_fn.wait(timeout=5)
    deleter = threading.Thread(target=lambda: store.delete(tmp_path, "PR-1"))
    deleter.start()
    deleter.join(timeout=0.3)
    assert deleter.is_alive(), "delete returned while the first write was still in flight"
    release.set()
    writer.join(timeout=5)
    deleter.join(timeout=5)
    assert store.load(tmp_path, "PR-1") is None


def test_delete_without_an_estimate_leaves_no_lock_file(tmp_path: Path) -> None:
    store.delete(tmp_path, "PR-1")
    assert not (tmp_path / "estimates" / "estimate-PR-1.lock").exists()


def test_derived_estimated_value_survives_an_estimate_too_large_to_total(tmp_path: Path) -> None:
    store.mutate(tmp_path, "PR-1", lambda current: _new())
    path = store.estimate_path(tmp_path, "PR-1")
    data = json.loads(path.read_text())
    data["lines"] = [{
        "id": "l1", "description": "Widget", "quantity": 1,
        "manual_unit_price": 1e26, "manual_note": "typed by hand",
    }]
    path.write_text(json.dumps(data))
    assert store.derived_estimated_value(tmp_path, "PR-1") == (True, None)
