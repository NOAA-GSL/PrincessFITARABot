"""Seeding starts sourcing; deleting cleans it up; generation reports its warnings."""
import json

from app.sourcing import store


def _quote(temp_output_dir, intake_id):
    (temp_output_dir / "quote-analysis" / "q-h.json").write_text(json.dumps({
        "quote_id": "q-h", "status": "completed", "intake_id": intake_id,
        "extracted_data": {"vendor_name": "Acme", "line_items": [
            {"description": "UPS", "quantity": 1, "unit_price": 1, "total": 1, "manufacturer": "APC"}]},
    }))


def test_seeding_from_a_quote_starts_sourcing_and_suggestions(client, temp_output_dir, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    client.post("/api/intake", json={"requisition_number": "PR-H", "procurement_name": "UPS"})
    _quote(temp_output_dir, "PR-H")
    client.post("/api/estimates/PR-H/seed", json={"quote_id": "q-h"})
    sourcing = store.load(temp_output_dir, "PR-H")
    assert sourcing.entries[0].checks["sam_manufacturer"].status == "skipped"  # ran: no key
    assert client.get("/api/intake/PR-H").json()["data"]["naics_code"] == "335999"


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
