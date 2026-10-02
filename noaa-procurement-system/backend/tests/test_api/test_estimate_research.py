"""Tests for starting agent research through the estimate API."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.llm.base import SearchCitation, SearchResult


def _write_intake(output_dir: Path, quote_id: str | None = "q-1") -> None:
    (output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Test procurement",
        "contract_type": "FFP", "requirement_type": "IT", "quote_id": quote_id,
    }))


def _write_quote(output_dir: Path) -> None:
    (output_dir / "quote-analysis" / "q-1.json").write_text(json.dumps({
        "quote_id": "q-1", "status": "completed",
        "extracted_data": {
            "vendor_name": "Acme Reseller",
            "line_items": [
                {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
                 "unit_price": 7777.77, "total": 15555.54},
                {"description": "Rail kit", "quantity": 2, "unit_price": 50, "total": 100},
            ],
        },
    }))


def _reply(price: float = 6100.0) -> SearchResult:
    return SearchResult(
        text=json.dumps([{
            "source_name": "CDW", "url": "https://www.cdw.com/p/1", "unit_price": price,
            "source_type": "commercial_catalog", "note": "List price",
        }]),
        citations=[SearchCitation(domain="cdw.com")],
    )


def test_seeding_from_a_quote_starts_research_in_agent_mode(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    agent_mode.replies["Rack server"] = _reply()

    seeded = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"}).json()
    assert [ln["research_status"] for ln in seeded["lines"]] == ["running", "running"]

    body = client.get("/api/estimates/PR-1").json()
    server, rails = body["lines"]
    assert server["research_status"] == "done"
    assert server["selected_unit_price"] == 6100.0
    assert server["sources"][0]["found_by"] == "agent"
    assert rails["research_status"] == "done"
    assert rails["research_note"] == "No independent pricing found"
    assert rails["priced"] is False
    assert body["ready"] is False
    # The quoting vendor is passed to research so it can be excluded.
    assert "Acme Reseller" in agent_mode.prompts[0]


def test_seeding_does_not_start_research_in_manual_mode(
    client: TestClient, temp_output_dir: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Wire the fake in so a research run started by mistake would be seen.
    monkeypatch.setattr(
        "app.api.routes.estimates.get_cached_llm_provider", lambda: fake_provider
    )
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    seeded = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"}).json()
    assert [ln["research_status"] for ln in seeded["lines"]] == ["idle", "idle"]
    assert fake_provider.prompts == []


def test_an_empty_seed_starts_no_research(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir, quote_id=None)
    assert client.post("/api/estimates/PR-1/seed", json={}).status_code == 200
    assert agent_mode.prompts == []


def test_research_endpoint_researches_unpriced_lines(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir, quote_id=None)
    client.post("/api/estimates/PR-1/seed", json={})
    client.post("/api/estimates/PR-1/lines", json={"description": "Rack server"})
    priced = client.post(
        "/api/estimates/PR-1/lines", json={"description": "Patch cable"}
    ).json()["lines"][-1]["id"]
    client.patch(
        f"/api/estimates/PR-1/lines/{priced}",
        json={"manual_unit_price": 5, "manual_note": "No pricing found"},
    )
    agent_mode.replies["Rack server"] = _reply()

    started = client.post("/api/estimates/PR-1/research", json={}).json()
    assert [ln["research_status"] for ln in started["lines"]] == ["running", "idle"]

    lines = client.get("/api/estimates/PR-1").json()["lines"]
    assert lines[0]["sources"][0]["name"] == "CDW"
    assert len(agent_mode.prompts) == 1


def test_research_endpoint_can_retry_one_line(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    agent_mode.replies["Rack server"] = _reply(6100.0)
    client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"})
    server_id = client.get("/api/estimates/PR-1").json()["lines"][0]["id"]

    # Without force, a line that already has agent sources is left alone.
    client.post("/api/estimates/PR-1/research", json={"line_ids": [server_id]})
    assert len(agent_mode.prompts) == 2

    agent_mode.replies["Rack server"] = _reply(5900.0)
    client.post("/api/estimates/PR-1/research", json={"line_ids": [server_id], "force": True})
    line = client.get("/api/estimates/PR-1").json()["lines"][0]
    assert [s["unit_price"] for s in line["sources"]] == [5900.0]


def test_research_endpoint_is_409_in_manual_mode(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir, quote_id=None)
    client.post("/api/estimates/PR-1/seed", json={})
    response = client.post("/api/estimates/PR-1/research", json={})
    assert response.status_code == 409
    assert "not available" in response.json()["detail"]


def test_research_endpoint_is_404_without_an_estimate(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir)
    assert client.post("/api/estimates/PR-1/research", json={}).status_code == 404
    assert not (temp_output_dir / "estimates" / "estimate-PR-1.lock").exists()


def test_line_updates_cannot_set_research_fields(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir, quote_id=None)
    client.post("/api/estimates/PR-1/seed", json={})
    line_id = client.post(
        "/api/estimates/PR-1/lines", json={"description": "Widget"}
    ).json()["lines"][0]["id"]
    line = client.patch(
        f"/api/estimates/PR-1/lines/{line_id}",
        json={"research_status": "done", "research_search_suggestions": "<script>x</script>"},
    ).json()["lines"][0]
    assert line["research_status"] == "idle"
    assert line["research_search_suggestions"] is None
