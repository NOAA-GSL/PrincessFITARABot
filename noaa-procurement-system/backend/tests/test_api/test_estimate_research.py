"""Tests for starting agent research through the estimate API."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.llm.base import SearchCitation, SearchResult, SearchSupport


def _write_intake(output_dir: Path, quote_id: str | None = "q-1") -> None:
    (output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Test procurement",
        "contract_type": "FFP", "requirement_kind": "supply", "is_it_purchase": True, "quote_id": quote_id,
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
    """One price sentence from CDW, attributed by the search to a page on cdw.com."""
    sentence = f"CDW lists it at ${price:.2f} per unit."
    return SearchResult(
        text=sentence,
        citations=[SearchCitation(domain="cdw.com")],
        supports=[SearchSupport(text=sentence, citation_indices=[0])],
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

    # Without force, a line that already has agent sources is left alone. The
    # rail kit found nothing when seeded, so it was searched three times.
    client.post("/api/estimates/PR-1/research", json={"line_ids": [server_id]})
    assert len(agent_mode.prompts) == 4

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
        json={
            "research_status": "done", "research_search_suggestions": "<script>x</script>",
            "research_run_id": "mine", "research_started_at": "2026-10-02T00:00:00+00:00",
        },
    ).json()["lines"][0]
    assert line["research_status"] == "idle"
    assert line["research_search_suggestions"] is None
    assert line["research_run_id"] is None
    assert line["research_started_at"] is None


# --- vendor exclusion -------------------------------------------------------

def test_the_current_quotes_vendor_is_excluded_from_an_estimate_not_seeded_from_it(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir)  # linked to q-1
    _write_quote(temp_output_dir)   # from Acme Reseller
    client.post("/api/estimates/PR-1/seed", json={})
    client.post("/api/estimates/PR-1/lines", json={"description": "Rack server"})
    vendor = "Acme Reseller lists it at $7000.00 per unit."
    other = "CDW lists it at $6100.00 per unit."
    agent_mode.replies["Rack server"] = SearchResult(
        text=f"{vendor}\n{other}",
        citations=[SearchCitation(domain="acmereseller.com"), SearchCitation(domain="cdw.com")],
        supports=[SearchSupport(vendor, [0]), SearchSupport(other, [1])],
    )

    client.post("/api/estimates/PR-1/research", json={})

    line = client.get("/api/estimates/PR-1").json()["lines"][0]
    assert line["research_status"] == "done"
    assert [s["name"] for s in line["sources"]] == ["CDW"]


# --- edits to researched lines ----------------------------------------------

LINES = "/api/estimates/PR-1/lines"
USER_SOURCE = {
    "source_type": "gsa_advantage", "name": "GSA Advantage",
    "reference": "https://www.gsaadvantage.gov/1", "unit_price": 6000, "as_of_date": "2026-09-30",
}


def _researched(client: TestClient, output_dir: Path, agent_mode) -> tuple[dict, dict]:
    """Seed from the quote and let the agent price the first line. Returns both lines."""
    _write_intake(output_dir)
    _write_quote(output_dir)
    reply = _reply()
    reply.search_suggestions_html = "<div>suggestions</div>"
    agent_mode.replies["Rack server"] = reply
    client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"})
    server, rails = client.get("/api/estimates/PR-1").json()["lines"]
    assert [s["found_by"] for s in server["sources"]] == ["agent"]
    assert server["research_search_suggestions"] == "<div>suggestions</div>"
    return server, rails


def test_changing_the_part_number_drops_what_the_agent_found(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, rails = _researched(client, temp_output_dir, agent_mode)
    client.post(f"{LINES}/{server['id']}/sources", json=USER_SOURCE)

    client.patch(f"{LINES}/{server['id']}", json={"part_number": "RS-950"})
    client.patch(f"{LINES}/{rails['id']}", json={"part_number": "RK-2"})

    server, rails = client.get("/api/estimates/PR-1").json()["lines"]
    assert [s["found_by"] for s in server["sources"]] == ["user"]
    assert server["research_search_suggestions"] is None
    assert (server["research_status"], server["research_note"]) == ("idle", None)
    # "No independent pricing found" was about the old part number.
    assert (rails["research_status"], rails["research_note"]) == ("idle", None)


def test_changing_the_part_number_clears_an_override_left_without_sources(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, _ = _researched(client, temp_output_dir, agent_mode)
    client.patch(
        f"{LINES}/{server['id']}", json={"manual_unit_price": 5000, "manual_note": "Negotiated"}
    )

    line = client.patch(
        f"{LINES}/{server['id']}", json={"part_number": "RS-950"}
    ).json()["lines"][0]

    assert line["sources"] == []
    assert (line["manual_unit_price"], line["manual_note"]) == (None, None)
    assert line["priced"] is False


def test_a_part_number_change_keeps_a_manual_price_that_stands_on_its_own(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, rails = _researched(client, temp_output_dir, agent_mode)
    # Entered together with the new part number.
    line = client.patch(f"{LINES}/{server['id']}", json={
        "part_number": "RS-950", "manual_unit_price": 5000, "manual_note": "Catalog page 4",
    }).json()["lines"][0]
    assert line["sources"] == []
    assert line["manual_unit_price"] == 5000

    # Entered earlier for a line the agent found nothing for.
    client.patch(f"{LINES}/{rails['id']}", json={"manual_unit_price": 50, "manual_note": "Phone"})
    line = client.patch(f"{LINES}/{rails['id']}", json={"part_number": "RK-2"}).json()["lines"][1]
    assert line["manual_unit_price"] == 50


def test_other_line_edits_keep_what_the_agent_found(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, _ = _researched(client, temp_output_dir, agent_mode)
    line = client.patch(f"{LINES}/{server['id']}", json={
        "description": "Rack server 2U", "manufacturer": "Acme Systems", "quantity": 3,
        "part_number": " RS-900 ",
    }).json()["lines"][0]
    assert [s["found_by"] for s in line["sources"]] == ["agent"]
    assert line["research_status"] == "done"
    assert line["research_search_suggestions"] == "<div>suggestions</div>"


@pytest.mark.parametrize(
    ("change", "found_by"),
    [
        ({"unit_price": 6000.0}, "user"),
        ({"reference": "https://www.cdw.com/p/2"}, "user"),
        ({"name": "CDW-G", "note": "Checked", "source_type": "other",
          "as_of_date": "2026-10-01"}, "agent"),
        # Sent, but not changed.
        ({"unit_price": 6100.0, "reference": "https://cdw.com/"}, "agent"),
    ],
)
def test_changing_what_an_agent_source_says_makes_it_the_users(
    client: TestClient, temp_output_dir: Path, agent_mode, change: dict, found_by: str
) -> None:
    server, _ = _researched(client, temp_output_dir, agent_mode)
    source_id = server["sources"][0]["id"]
    line = client.patch(
        f"{LINES}/{server['id']}/sources/{source_id}", json=change
    ).json()["lines"][0]
    assert line["sources"][0]["found_by"] == found_by


def test_a_retry_does_not_replace_a_source_the_user_corrected(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, _ = _researched(client, temp_output_dir, agent_mode)
    source_id = server["sources"][0]["id"]
    client.patch(f"{LINES}/{server['id']}/sources/{source_id}", json={"unit_price": 6000.0})
    asked = len(agent_mode.prompts)

    agent_mode.replies["Rack server"] = _reply(5900.0)
    client.post("/api/estimates/PR-1/research", json={"line_ids": [server["id"]], "force": True})

    line = client.get("/api/estimates/PR-1").json()["lines"][0]
    assert [s["unit_price"] for s in line["sources"]] == [6000.0]
    assert len(agent_mode.prompts) == asked


# --- runs ---------------------------------------------------------------------

def test_each_research_request_is_its_own_run(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    agent_mode.replies["Rack server"] = _reply()
    seeded = client.post("/api/estimates/PR-1/seed", json={"quote_id": "q-1"}).json()
    first = {ln["research_run_id"] for ln in seeded["lines"]}
    assert len(first) == 1
    assert None not in first

    retried = client.post("/api/estimates/PR-1/research", json={}).json()
    server, rails = retried["lines"]
    # Only the line with nothing found is researched again, as a new run.
    assert rails["research_status"] == "running"
    assert rails["research_run_id"] not in first
    assert server["research_run_id"] in first


def test_a_line_edited_through_the_api_mid_run_gets_nothing_from_the_old_item(
    client: TestClient, temp_output_dir: Path, agent_mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_intake(temp_output_dir, quote_id=None)
    client.post("/api/estimates/PR-1/seed", json={})
    line_id = client.post(LINES, json={"description": "Rack server"}).json()["lines"][0]["id"]
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        if len(prompts) == 1:
            # The user corrects the item while the agent is still searching for the old one.
            edited = client.patch(
                f"{LINES}/{line_id}", json={"description": "Tower server", "part_number": "TS-1"}
            )
            assert edited.status_code == 200
            return _reply(6100.0)
        return SearchResult(text="No reliable price found.")

    monkeypatch.setattr(agent_mode, "search", search)

    client.post("/api/estimates/PR-1/research", json={})

    line = client.get("/api/estimates/PR-1").json()["lines"][0]
    assert line["sources"] == []
    # The corrected item finds nothing, so it is searched three times.
    assert len(prompts) == 4
    assert "Tower server" in prompts[1]
    assert (line["research_status"], line["research_note"]) == (
        "done", "No independent pricing found",
    )
