"""Seeding starts sourcing; deleting cleans it up; generation reports its warnings."""
import json

from app.sourcing import store


def _quote(temp_output_dir, intake_id):
    (temp_output_dir / "quote-analysis" / "q-h.json").write_text(json.dumps({
        "quote_id": "q-h", "status": "completed", "intake_id": intake_id,
        "extracted_data": {"vendor_name": "Acme", "product_description": "Rackmount battery backup", "line_items": [
            {"description": "UPS", "quantity": 1, "unit_price": 1, "total": 1, "manufacturer": "APC"}]},
    }))


def test_seeding_from_a_quote_starts_sourcing_and_suggestions(client, temp_output_dir, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    provider = FakeProvider()
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: provider)
    client.post("/api/intake", json={"requisition_number": "PR-H", "procurement_name": "UPS"})
    _quote(temp_output_dir, "PR-H")
    client.post("/api/estimates/PR-H/seed", json={"quote_id": "q-h"})
    sourcing = store.load(temp_output_dir, "PR-H")
    assert sourcing.entries[0].checks["sam_manufacturer"].status == "skipped"  # ran: no key
    assert client.get("/api/intake/PR-H").json()["data"]["naics_code"] == "335999"
    assert "Rackmount battery backup" in provider.calls[0]  # the intake has no quote_id yet


def test_a_failing_schedule_does_not_fail_the_seed(client, temp_output_dir, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("sourcing broke")

    monkeypatch.setattr("app.sourcing.service.schedule", boom)
    client.post("/api/intake", json={"requisition_number": "PR-F", "procurement_name": "UPS"})
    assert client.post("/api/estimates/PR-F/seed", json={}).status_code == 200


def test_deleting_an_intake_deletes_its_sourcing(client, temp_output_dir):
    client.post("/api/intake", json={"requisition_number": "PR-D", "procurement_name": "UPS"})
    client.get("/api/intake/PR-D/sourcing")
    assert store.load(temp_output_dir, "PR-D") is not None
    client.delete("/api/intake/PR-D")
    assert store.load(temp_output_dir, "PR-D") is None


def test_recreating_an_intake_starts_with_no_sourcing(client, temp_output_dir):
    client.post("/api/intake", json={"requisition_number": "PR-R", "procurement_name": "UPS"})
    client.get("/api/intake/PR-R/sourcing")
    client.post("/api/intake", json={"requisition_number": "PR-R", "procurement_name": "Chairs"})
    assert store.load(temp_output_dir, "PR-R") is None


def test_deleting_a_package_deletes_its_sourcing(client, temp_output_dir):
    from tests.test_api.test_package_delete import _write_package

    _write_package(temp_output_dir, "pkg-PR-X", intake_id="PR-X")
    client.post("/api/intake", json={"requisition_number": "PR-X", "procurement_name": "UPS"})
    client.get("/api/intake/PR-X/sourcing")
    assert store.load(temp_output_dir, "PR-X") is not None
    assert client.delete("/api/packages/pkg-PR-X").status_code == 200
    assert store.load(temp_output_dir, "PR-X") is None


def test_seeding_from_a_quote_shows_the_suggestion_as_pending_until_it_lands(client, temp_output_dir, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    async def slow(output_dir, intake_id):
        return False

    real = __import__("app.sourcing.service", fromlist=["x"]).suggest_and_store
    monkeypatch.setattr("app.sourcing.service.suggest_and_store", slow)
    client.post("/api/intake", json={"requisition_number": "PR-P", "procurement_name": "UPS"})
    _quote(temp_output_dir, "PR-P")
    client.post("/api/estimates/PR-P/seed", json={"quote_id": "q-h"})
    pending = client.get("/api/intake/PR-P/sourcing").json()
    assert pending["suggestion_pending"] is True and pending["intake_updated_at"]
    stored = json.loads((temp_output_dir / "sessions" / "intake-PR-P.json").read_text())
    assert "sourcing_suggestion_started_at" in stored  # the marker is set in the file
    assert "sourcing_suggestion_started_at" not in client.get("/api/intake/PR-P").json()["data"]
    assert client.get("/api/intake/PR-P").status_code == 200

    import asyncio

    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    asyncio.run(real(temp_output_dir, "PR-P"))
    done = client.get("/api/intake/PR-P/sourcing").json()
    assert done["suggestion_pending"] is False
    assert done["intake_updated_at"] != pending["intake_updated_at"]


def test_seeding_runs_sourcing_and_the_suggestion_before_price_research(
    client, temp_output_dir, monkeypatch, agent_mode
):
    calls: list[str] = []

    async def research(*args, **kwargs):
        calls.append("research")

    async def sourcing(*args, **kwargs):
        calls.append("sourcing")

    async def suggestion(*args, **kwargs):
        calls.append("suggestion")
        return False

    monkeypatch.setattr("app.research.runner.run", research)
    monkeypatch.setattr("app.sourcing.runner.run", sourcing)
    monkeypatch.setattr("app.sourcing.service.suggest_and_store", suggestion)
    client.post("/api/intake", json={"requisition_number": "PR-O", "procurement_name": "UPS"})
    _quote(temp_output_dir, "PR-O")
    assert client.post("/api/estimates/PR-O/seed", json={"quote_id": "q-h"}).status_code == 200
    assert calls == ["sourcing", "suggestion", "research"]


def test_a_failing_suggestion_does_not_stop_price_research(client, temp_output_dir, monkeypatch, agent_mode):
    calls: list[str] = []

    async def research(*args, **kwargs):
        calls.append("research")

    async def broken(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr("app.research.runner.run", research)
    monkeypatch.setattr("app.sourcing.service._suggest_and_store", broken)
    client.post("/api/intake", json={"requisition_number": "PR-B", "procurement_name": "UPS"})
    _quote(temp_output_dir, "PR-B")
    assert client.post("/api/estimates/PR-B/seed", json={"quote_id": "q-h"}).status_code == 200
    assert calls == ["research"]


def test_a_bug_in_sourcing_warnings_logs_an_error_and_never_fails_generation(monkeypatch, caplog):
    import logging
    from pathlib import Path

    from app.api.routes import packages

    def boom(*args):
        raise RuntimeError("secret quote text")

    monkeypatch.setattr("app.sourcing.service.current_state", boom)
    with caplog.at_level(logging.WARNING):
        assert packages._sourcing_warnings(Path("."), {"id": "PR-1"}) == []
    record = next(r for r in caplog.records if "Sourcing warnings unavailable" in r.getMessage())
    assert record.levelname == "ERROR" and "secret quote text" not in caplog.text
