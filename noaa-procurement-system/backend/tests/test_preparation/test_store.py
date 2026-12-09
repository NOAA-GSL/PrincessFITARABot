"""Settings, the preparation store and its status model."""
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.preparation import store
from app.preparation.models import STOPPED, TIMED_OUT, Brief, Preparation, money, now_iso

REF = "PROC-2026-0007"


def _prep(status: str = "pending", started_at: str | None = None, **fields: object) -> Preparation:
    return Preparation(intake_id=REF, run_id="run-1", status=status,
                       started_at=started_at or now_iso(), **fields)


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PREPARATION_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("PREPARATION_MAX_ITEMS", raising=False)
    s = Settings(_env_file=None)
    assert s.PREPARATION_TIMEOUT_SECONDS == 180
    assert s.PREPARATION_MAX_ITEMS == 10


def test_nothing_stored_reads_as_none_and_creates_nothing(tmp_path: Path) -> None:
    assert store.load(tmp_path, REF) is None
    assert not (tmp_path / "preparations").exists()


def test_mutate_writes_the_file_whole_and_counts_revisions(tmp_path: Path) -> None:
    first = store.mutate(tmp_path, REF, lambda current: _prep())
    assert first.revision == 1
    path = tmp_path / "preparations" / f"prep-{REF}.json"
    assert json.loads(path.read_text())["status"] == "pending"
    again = store.mutate(tmp_path, REF, lambda current: current.model_copy(
        update={"status": "failed", "message": "x"}))
    assert again.revision == 2
    assert store.load(tmp_path, REF).status == "failed"
    assert [p.name for p in path.parent.iterdir() if p.suffix == ".tmp"] == []


def test_mutate_that_raises_writes_nothing(tmp_path: Path) -> None:
    def refuse(current: Preparation | None) -> Preparation:
        raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        store.mutate(tmp_path, REF, refuse)
    assert store.load(tmp_path, REF) is None


def test_an_unreadable_file_reads_as_none(tmp_path: Path) -> None:
    (tmp_path / "preparations").mkdir()
    (tmp_path / "preparations" / f"prep-{REF}.json").write_text("{not json")
    assert store.load(tmp_path, REF) is None


def test_delete(tmp_path: Path) -> None:
    store.delete(tmp_path, REF)                                   # nothing there: no error, no directory
    assert not (tmp_path / "preparations").exists()
    store.mutate(tmp_path, REF, lambda current: _prep())
    store.delete(tmp_path, REF)
    assert store.load(tmp_path, REF) is None


def test_a_pending_run_older_than_the_limit_is_stale() -> None:
    old = (datetime.now(UTC) - timedelta(seconds=200)).isoformat()
    assert _prep(started_at=old).is_stale(180)
    assert not _prep().is_stale(180)
    assert not _prep(status="ready", started_at=old).is_stale(180)
    assert _prep(started_at="yesterday").is_stale(180)
    # A time without a zone is read as UTC.
    assert _prep(started_at="2026-12-07T00:00:00").is_stale(
        180, now=datetime(2026, 12, 7, 0, 4, tzinfo=UTC))


def test_public_view() -> None:
    old = (datetime.now(UTC) - timedelta(seconds=200)).isoformat()
    assert _prep().public_view(180) == {"status": "pending"}
    assert _prep(started_at=old).public_view(180) == {"status": "failed", "message": TIMED_OUT}
    assert _prep(status="failed", message="Nope.").public_view(180) == {"status": "failed", "message": "Nope."}
    assert _prep(status="failed").public_view(180) == {"status": "failed", "message": STOPPED}
    assert _prep(status="ready", result={"schema": 1}).public_view(180) == {"status": "ready", "schema": 1}


def test_money() -> None:
    assert money(389) == "389.00"
    assert money(412.5) == "412.50"
    assert money("0.005") == "0.01"
    assert money(0) == "0.00"


def test_the_brief_carries_the_it_answer_only_when_a_person_settled_it() -> None:
    assert Brief(what="A printer", why="Ours broke", estimated_cost="0.00").is_it_purchase is None
    assert Brief(what="A printer", why="Ours broke", estimated_cost="420.00", is_it_purchase=False).is_it_purchase is False


# --- removed with the intake ----------------------------------------------------------------

def test_deleting_the_intake_removes_its_preparation(client: TestClient, temp_output_dir: Path) -> None:
    client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Printer"})
    store.mutate(temp_output_dir, REF, lambda current: _prep())
    assert client.delete(f"/api/intake/{REF}").status_code == 200
    assert store.load(temp_output_dir, REF) is None


def test_replacing_the_intake_removes_its_preparation(client: TestClient, temp_output_dir: Path) -> None:
    client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Printer"})
    store.mutate(temp_output_dir, REF, lambda current: _prep())
    assert client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Printer"}).status_code == 200
    assert store.load(temp_output_dir, REF) is None


def test_deleting_the_package_removes_its_preparation(client: TestClient, temp_output_dir: Path) -> None:
    client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Printer"})
    store.mutate(temp_output_dir, REF, lambda current: _prep())
    pkg = temp_output_dir / "packages" / f"pkg-{REF}"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"id": f"pkg-{REF}", "intake_id": REF}))
    assert client.delete(f"/api/packages/pkg-{REF}").status_code == 200
    assert store.load(temp_output_dir, REF) is None


def test_a_new_service_intake_starts_without_a_leftover_preparation(
    client: TestClient, temp_output_dir: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "s3cret-test-token-0123456789-abcdefgh"
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", secret)
    monkeypatch.setattr(get_settings(), "RETURN_URL_PREFIX", "https://workflow.example.gov/")
    store.mutate(temp_output_dir, REF, lambda current: _prep())
    made = client.post("/api/service/intakes", headers={"X-Service-Token": secret}, json={
        "external_ref": REF, "owner_email": "ann@noaa.gov", "procurement_name": "Printer",
        "is_it_purchase": False, "purchase_path": "micropurchase", "estimated_value": "420.00",
        "return_url": "https://workflow.example.gov/procurement/7"})
    assert made.status_code == 200 and made.json()["created"] is True
    assert store.load(temp_output_dir, REF) is None


# --- review of the store and the status model -----------------------------------------------

def test_a_file_that_is_not_utf8_reads_as_none(tmp_path: Path) -> None:
    (tmp_path / "preparations").mkdir()
    (tmp_path / "preparations" / f"prep-{REF}.json").write_bytes(b'{"intake_id": "\xff\xfe"}')
    assert store.load(tmp_path, REF) is None


@pytest.mark.parametrize("amount", [
    float("nan"), float("inf"), float("-inf"), "NaN", "Infinity", "-Infinity", "sNaN", "1e400", "x", "",
])
def test_money_refuses_what_is_not_an_amount(amount: float | str) -> None:
    with pytest.raises(ValueError) as refused:  # noqa: PT011 - the type is the point
        money(amount)
    assert type(refused.value) is ValueError


def test_a_time_to_compare_with_that_has_no_zone_is_read_as_utc() -> None:
    prep = _prep(started_at="2026-12-07T00:00:00+00:00")
    assert prep.is_stale(180, now=datetime(2026, 12, 7, 0, 4))
    assert not prep.is_stale(180, now=datetime(2026, 12, 7, 0, 2))


def test_a_leftover_preparation_is_gone_before_the_new_wizard_intake_is_written(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopped between the two, there is never a new intake beside an old preparation."""
    store.mutate(temp_output_dir, REF, lambda current: _prep())

    def stops(*args: object) -> None:
        raise RuntimeError("stopped here")

    monkeypatch.setattr("app.api.routes.intake.save_intake", stops)
    with pytest.raises(RuntimeError, match="stopped here"):
        client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Printer"})
    assert store.load(temp_output_dir, REF) is None


def test_a_leftover_preparation_is_gone_before_the_new_service_intake_is_written(
    client: TestClient, temp_output_dir: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "s3cret-test-token-0123456789-abcdefgh"
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", secret)
    store.mutate(temp_output_dir, REF, lambda current: _prep())

    def stops(*args: object) -> None:
        raise RuntimeError("stopped here")

    monkeypatch.setattr("app.api.routes.service.save_intake", stops)
    with pytest.raises(RuntimeError, match="stopped here"):
        client.post("/api/service/intakes", headers={"X-Service-Token": secret}, json={
            "external_ref": REF, "owner_email": "ann@noaa.gov", "procurement_name": "Printer"})
    assert store.load(temp_output_dir, REF) is None
