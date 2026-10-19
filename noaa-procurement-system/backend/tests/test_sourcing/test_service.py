"""Loading inputs, reconciling and starting sourcing runs."""
import json

from fastapi import BackgroundTasks

from app.estimates import store as estimate_store
from app.models.estimate import Estimate, EstimateLine
from app.sourcing import service, store

NOW = "2026-10-18T00:00:00+00:00"


def _intake(output_dir, **fields):
    record = {"id": "PR-1", "requisition_number": "PR-1", "procurement_name": "UPS",
              "requirement_kind": "supply", "created_at": NOW, "updated_at": NOW, **fields}
    (output_dir / "sessions").mkdir(parents=True, exist_ok=True)
    (output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps(record))
    return record


def _estimate(output_dir, *lines):
    estimate_store.mutate(output_dir, "PR-1", lambda current: Estimate(
        intake_id="PR-1", lines=list(lines), created_at=NOW, updated_at=NOW))


def test_refresh_creates_entries_and_marks_them(tmp_path):
    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    sourcing, targets, run_id = service.refresh(tmp_path, "PR-1")
    assert targets == [("line-a", "sam_manufacturer")] and run_id
    assert sourcing.entries[0].checks["sam_manufacturer"].status == "running"


def test_refresh_writes_nothing_when_nothing_changed(tmp_path):
    _intake(tmp_path)
    service.refresh(tmp_path, "PR-1")
    first = store.load(tmp_path, "PR-1")
    service.refresh(tmp_path, "PR-1")
    assert store.load(tmp_path, "PR-1").revision == first.revision


def test_refresh_reads_the_vendor_of_the_intakes_quote(tmp_path):
    _intake(tmp_path, requirement_kind="service", quote_id="q1")
    (tmp_path / "quote-analysis").mkdir()
    (tmp_path / "quote-analysis" / "q1.json").write_text(json.dumps(
        {"quote_id": "q1", "status": "completed", "extracted_data": {"vendor_name": "Acme LLC"}}))
    sourcing, targets, _ = service.refresh(tmp_path, "PR-1")
    assert sourcing.entries[0].vendor_name == "Acme LLC" and targets == [("vendor", "sam_vendor")]


def test_schedule_adds_the_runner(tmp_path):
    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    tasks = BackgroundTasks()
    service.schedule(tasks, tmp_path, "PR-1")
    assert len(tasks.tasks) == 1


def test_schedule_adds_nothing_when_nothing_is_due(tmp_path):
    _intake(tmp_path)
    tasks = BackgroundTasks()
    service.schedule(tasks, tmp_path, "PR-1")
    assert tasks.tasks == []


async def test_suggest_and_store_writes_the_suggestion(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    assert await service.suggest_and_store(tmp_path, "PR-1") is True
    stored = json.loads((tmp_path / "sessions" / "intake-PR-1.json").read_text())
    assert stored["naics_code"] == "335999" and stored["naics_code_reason"]


async def test_suggest_and_store_without_a_provider_does_nothing(tmp_path):
    _intake(tmp_path)
    assert await service.suggest_and_store(tmp_path, "PR-1") is False


async def test_suggest_and_store_of_a_deleted_intake_does_nothing(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    assert await service.suggest_and_store(tmp_path, "PR-404") is False


def test_refresh_returns_the_stored_sourcing_when_nothing_changed(tmp_path):
    _intake(tmp_path)
    first, _, _ = service.refresh(tmp_path, "PR-1")
    again, targets, _ = service.refresh(tmp_path, "PR-1")
    assert targets == [] and again.revision == first.revision == 1


def test_refresh_of_a_missing_intake_raises(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        service.refresh(tmp_path, "PR-404")


def test_refresh_replaces_an_unreadable_sourcing_file(tmp_path):
    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    (tmp_path / "sourcing").mkdir()
    (tmp_path / "sourcing" / "sourcing-PR-1.json").write_text("{not json")
    sourcing, targets, _ = service.refresh(tmp_path, "PR-1")
    assert targets == [("line-a", "sam_manufacturer")]
    assert store.load(tmp_path, "PR-1").entries[0].id == sourcing.entries[0].id


def test_refresh_ignores_an_unreadable_estimate(tmp_path):
    _intake(tmp_path)
    path = estimate_store.estimate_path(tmp_path, "PR-1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"intake_id": 5, "lines": "x"}')
    _, targets, _ = service.refresh(tmp_path, "PR-1")
    assert targets == []
