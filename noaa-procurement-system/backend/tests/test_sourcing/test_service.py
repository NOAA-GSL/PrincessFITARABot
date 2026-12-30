"""Loading inputs, reconciling and starting sourcing runs."""
import json

import pytest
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
    again, targets, _ = service.refresh(tmp_path, "PR-1")
    assert store.load(tmp_path, "PR-1").revision == first.revision == again.revision
    assert targets == []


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


def test_refresh_of_a_missing_intake_raises(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        service.refresh(tmp_path, "PR-404")


def test_refresh_replaces_an_unreadable_sourcing_file(tmp_path, caplog):
    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    (tmp_path / "sourcing").mkdir()
    (tmp_path / "sourcing" / "sourcing-PR-1.json").write_text("{not json")
    sourcing, targets, _ = service.refresh(tmp_path, "PR-1")
    assert targets == [("line-a", "sam_manufacturer")]
    assert store.load(tmp_path, "PR-1").entries[0].id == sourcing.entries[0].id
    assert "Unreadable sourcing file" in caplog.text and "not json" not in caplog.text


def test_refresh_ignores_an_unreadable_estimate(tmp_path):
    _intake(tmp_path)
    path = estimate_store.estimate_path(tmp_path, "PR-1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"intake_id": 5, "lines": "x"}')
    _, targets, _ = service.refresh(tmp_path, "PR-1")
    assert targets == []


def test_a_bug_in_reconcile_propagates_and_changes_nothing(tmp_path, monkeypatch):
    _intake(tmp_path)
    service.refresh(tmp_path, "PR-1")
    path = tmp_path / "sourcing" / "sourcing-PR-1.json"
    before = path.read_text()

    def boom(*args, **kwargs):
        raise ValueError("bug")

    monkeypatch.setattr("app.sourcing.service.reconcile", boom)
    with pytest.raises(ValueError):
        service.refresh(tmp_path, "PR-1")
    assert path.read_text() == before


def test_refresh_marks_a_stale_running_check_again(tmp_path):
    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    service.refresh(tmp_path, "PR-1")

    def age(current):
        current.entries[0].checks["sam_manufacturer"].started_at = "2020-01-01T00:00:00+00:00"
        return current

    store.mutate(tmp_path, "PR-1", age)
    sourcing, targets, run_id = service.refresh(tmp_path, "PR-1")
    assert targets == [("line-a", "sam_manufacturer")]
    assert sourcing.entries[0].checks["sam_manufacturer"].run_id == run_id


async def test_suggest_and_store_keeps_edits_made_during_the_call(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path, procurement_name="Old title")
    path = tmp_path / "sessions" / "intake-PR-1.json"
    before = json.loads(path.read_text())

    class Editing(FakeProvider):
        async def generate_content(self, template, context, max_tokens=1000):
            data = json.loads(path.read_text())
            data["procurement_name"] = "Edited during call"
            path.write_text(json.dumps(data))
            return await super().generate_content(template, context, max_tokens)

    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: Editing())
    assert await service.suggest_and_store(tmp_path, "PR-1") is True
    stored = json.loads(path.read_text())
    assert stored["procurement_name"] == "Edited during call"
    assert stored["naics_code"] == "335999" and stored["updated_at"] != before["updated_at"]
    assert not path.with_suffix(".json.tmp").exists()


def _seeded_from_quote(output_dir, **extracted):
    """An intake with no quote_id whose estimate was seeded from a quote (the real flows)."""
    (output_dir / "quote-analysis").mkdir(exist_ok=True)
    (output_dir / "quote-analysis" / "q1.json").write_text(json.dumps(
        {"quote_id": "q1", "status": "completed", "extracted_data": extracted}))
    estimate_store.mutate(output_dir, "PR-1", lambda current: Estimate(
        intake_id="PR-1", lines=[], seeded_from_quote_id="q1", created_at=NOW, updated_at=NOW))


def test_refresh_finds_the_vendor_through_the_estimates_quote(tmp_path):
    _intake(tmp_path, requirement_kind="service")
    _seeded_from_quote(tmp_path, vendor_name="Acme LLC")
    sourcing, targets, _ = service.refresh(tmp_path, "PR-1")
    assert sourcing.entries[0].vendor_name == "Acme LLC" and targets == [("vendor", "sam_vendor")]


async def test_suggest_and_store_describes_through_the_estimates_quote(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path)
    _seeded_from_quote(tmp_path, product_description="Rackmount battery backup")
    provider = FakeProvider()
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: provider)
    assert await service.suggest_and_store(tmp_path, "PR-1") is True
    assert "Rackmount battery backup" in provider.calls[0]


def _stored(output_dir):
    return json.loads((output_dir / "sessions" / "intake-PR-1.json").read_text())


def test_mark_suggestion_pending_sets_the_marker_and_keeps_updated_at(tmp_path):
    _intake(tmp_path)
    service.mark_suggestion_pending(tmp_path, "PR-1")
    stored = _stored(tmp_path)
    assert stored[service.SUGGESTION_PENDING_FIELD] and stored["updated_at"] == NOW
    assert service.suggestion_pending(stored) is True


def test_mark_suggestion_pending_of_a_missing_intake_does_nothing(tmp_path):
    service.mark_suggestion_pending(tmp_path, "PR-404")


def test_suggestion_pending_by_age_and_garbage():
    from datetime import UTC, datetime, timedelta

    field = service.SUGGESTION_PENDING_FIELD
    now = datetime.now(UTC)
    assert service.suggestion_pending({}) is False
    assert service.suggestion_pending({field: now.isoformat()}) is True
    assert service.suggestion_pending({field: now.replace(tzinfo=None).isoformat()}) is True
    old = now - timedelta(seconds=service.SUGGESTION_TIMEOUT_SECONDS + 5)
    assert service.suggestion_pending({field: old.isoformat()}) is False
    assert service.suggestion_pending({field: "not a date"}) is False
    assert service.suggestion_pending({field: 12}) is False


async def test_suggest_and_store_clears_the_marker_on_success(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path)
    service.mark_suggestion_pending(tmp_path, "PR-1")
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    assert await service.suggest_and_store(tmp_path, "PR-1") is True
    stored = _stored(tmp_path)
    assert service.SUGGESTION_PENDING_FIELD not in stored and stored["naics_code"] == "335999"


async def test_suggest_and_store_clears_the_marker_when_nothing_changes(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path, psc_code="6130", psc_code_reason="x", naics_code="335999",
            naics_code_reason="x", salient_characteristics="s", salient_characteristics_reason="x",
            psc_code_confirmed_by="p")
    service.mark_suggestion_pending(tmp_path, "PR-1")
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider(reply="{}"))
    await service.suggest_and_store(tmp_path, "PR-1")
    assert service.SUGGESTION_PENDING_FIELD not in _stored(tmp_path)


async def test_suggest_and_store_clears_the_marker_without_a_provider(tmp_path):
    _intake(tmp_path)
    service.mark_suggestion_pending(tmp_path, "PR-1")
    assert await service.suggest_and_store(tmp_path, "PR-1") is False
    assert service.SUGGESTION_PENDING_FIELD not in _stored(tmp_path)


async def test_suggest_and_store_clears_the_marker_on_a_provider_error(tmp_path, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path)
    service.mark_suggestion_pending(tmp_path, "PR-1")
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider(reply=RuntimeError("down")))
    assert await service.suggest_and_store(tmp_path, "PR-1") is False
    assert service.SUGGESTION_PENDING_FIELD not in _stored(tmp_path)


async def test_suggest_and_store_restamps_the_pending_marker_when_it_starts(tmp_path, monkeypatch):
    """The marker's clock measures the call, not the time spent queued behind other tasks."""
    from datetime import UTC, datetime, timedelta

    from tests.test_sourcing.test_suggest import FakeProvider

    queued_at = (datetime.now(UTC) - timedelta(seconds=service.SUGGESTION_TIMEOUT_SECONDS + 60)).isoformat()
    _intake(tmp_path, **{service.SUGGESTION_PENDING_FIELD: queued_at})
    seen: list[bool] = []

    class Watching(FakeProvider):
        async def generate_content(self, template, context, max_tokens=1000):
            seen.append(service.suggestion_pending(_stored(tmp_path)))
            return await super().generate_content(template, context, max_tokens)

    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: Watching())
    assert await service.suggest_and_store(tmp_path, "PR-1") is True
    assert seen == [True]
    assert service.SUGGESTION_PENDING_FIELD not in _stored(tmp_path)


@pytest.mark.parametrize("force", [False, True])
def test_schedule_asks_sam_afresh_only_when_forced(tmp_path, force):
    _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    tasks = BackgroundTasks()
    service.schedule(tasks, tmp_path, "PR-1", force=force)
    assert tasks.tasks[0].kwargs == {"fresh": force}


def test_current_state_reconciles_in_memory_and_writes_nothing(tmp_path):
    intake = _intake(tmp_path)
    assert service.current_state(tmp_path, "PR-1", intake) is None  # nothing stored, nothing to check
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    state = service.current_state(tmp_path, "PR-1", intake)
    assert [e.id for e in state.entries] == ["line-a"]
    assert state.entries[0].checks["sam_manufacturer"].status == "idle"
    assert store.load(tmp_path, "PR-1") is None


def test_current_state_reads_an_unreadable_store_as_none(tmp_path):
    intake = _intake(tmp_path)
    _estimate(tmp_path, EstimateLine(id="a", description="UPS", manufacturer="APC"))
    (tmp_path / "sourcing").mkdir(exist_ok=True)
    (tmp_path / "sourcing" / "sourcing-PR-1.json").write_text("{not json")
    assert [e.id for e in service.current_state(tmp_path, "PR-1", intake).entries] == ["line-a"]


# Writes in order: the stamp, then the result or (when nothing changed) the cleanup.
# From the failing one on, every write fails, the cleanup included.
@pytest.mark.parametrize("failing_write, changes", [(1, True), (2, True), (2, False)])
async def test_suggest_and_store_never_raises_when_a_write_fails(
    tmp_path, monkeypatch, caplog, failing_write, changes
):
    """It runs as a background task: raising would stop the price research queued after it."""
    from tests.test_sourcing.test_suggest import FakeProvider

    _intake(tmp_path)
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    if not changes:
        monkeypatch.setattr(service.suggest, "apply_suggestion", lambda *a: False)
    real, writes = service._write_intake, []

    def write(*args):
        writes.append(args)
        if len(writes) >= failing_write:
            raise PermissionError("secret quote text")
        real(*args)

    monkeypatch.setattr(service, "_write_intake", write)
    assert await service.suggest_and_store(tmp_path, "PR-1") is False
    assert "PermissionError" in caplog.text and "secret quote text" not in caplog.text


async def test_suggest_and_store_never_raises_on_an_unexpected_error(tmp_path, monkeypatch, caplog):
    _intake(tmp_path)
    service.mark_suggestion_pending(tmp_path, "PR-1")

    def boom():
        raise RuntimeError("secret quote text")

    monkeypatch.setattr("app.sourcing.suggest.get_provider", boom)
    assert await service.suggest_and_store(tmp_path, "PR-1") is False
    assert "RuntimeError" in caplog.text and "secret quote text" not in caplog.text
    assert service.SUGGESTION_PENDING_FIELD not in _stored(tmp_path)
