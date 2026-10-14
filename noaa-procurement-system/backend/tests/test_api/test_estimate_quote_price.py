"""Tests for pricing estimate lines from the vendor quote through the API."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.estimates import store
from app.llm.base import SearchCitation, SearchResult, SearchSupport
from app.models.estimate import Estimate, EstimateLine

EST = "/api/estimates/PR-1"
SOURCE = {
    "source_type": "gsa_advantage", "name": "GSA Advantage",
    "reference": "https://www.gsaadvantage.gov/item/123",
    "unit_price": 45.0, "as_of_date": "2026-09-30",
}


def _write_intake(output_dir: Path) -> None:
    (output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1", "status": "draft",
        "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Test procurement",
        "contract_type": "FFP", "requirement_kind": "supply", "is_it_purchase": True,
        "quote_id": "q-1",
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
    sentence = f"CDW lists it at ${price:.2f} per unit."
    return SearchResult(
        text=sentence,
        citations=[SearchCitation(domain="cdw.com")],
        supports=[SearchSupport(text=sentence, citation_indices=[0])],
    )


def _researched(client: TestClient, output_dir: Path, agent_mode) -> tuple[dict, dict]:
    """Seed from the quote in agent mode: the server is priced, the rail kit is not."""
    _write_intake(output_dir)
    _write_quote(output_dir)
    agent_mode.replies["Rack server"] = _reply()
    client.post(f"{EST}/seed", json={"quote_id": "q-1"})
    server, rails = client.get(EST).json()["lines"]
    return server, rails


def test_seeding_links_each_line_to_its_quote_item(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    lines = client.post(f"{EST}/seed", json={"quote_id": "q-1"}).json()["lines"]
    assert [ln["quote_item_index"] for ln in lines] == [0, 1]
    # Never the prices.
    assert [ln["quote_unit_price"] for ln in lines] == [None, None]


def test_a_line_added_by_hand_has_no_quote_item(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    client.post(f"{EST}/seed", json={})
    line = client.post(f"{EST}/lines", json={"description": "Widget"}).json()["lines"][0]
    assert line["quote_item_index"] is None


def test_the_quote_price_is_offered_only_where_research_came_up_short(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, rails = _researched(client, temp_output_dir, agent_mode)
    assert server["quote_price_offer"] is None
    assert rails["quote_price_offer"] == 50.0
    assert rails["priced"] is False


def test_nothing_is_offered_before_research_has_run(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    lines = client.post(f"{EST}/seed", json={"quote_id": "q-1"}).json()["lines"]
    assert [ln["quote_price_offer"] for ln in lines] == [None, None]
    assert client.post(f"{EST}/quote-prices", json={}).status_code == 409


def test_applying_prices_every_line_on_offer(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _researched(client, temp_output_dir, agent_mode)

    response = client.post(f"{EST}/quote-prices", json={})

    assert response.status_code == 200
    body = response.json()
    server, rails = body["lines"]
    assert rails["quote_unit_price"] == 50.0
    assert rails["price_basis"] == "vendor_quote"
    assert rails["selected_unit_price"] == 50.0
    assert rails["extended_price"] == 100.0
    assert rails["quote_price_offer"] is None
    assert server["price_basis"] == "median"
    assert body["ready"] is True
    assert client.get(EST).json()["lines"][1]["quote_unit_price"] == 50.0


def test_applying_to_a_named_line(client: TestClient, temp_output_dir: Path, agent_mode) -> None:
    _, rails = _researched(client, temp_output_dir, agent_mode)
    body = client.post(f"{EST}/quote-prices", json={"line_ids": [rails["id"]]}).json()
    assert body["lines"][1]["price_basis"] == "vendor_quote"


def test_a_named_line_with_no_offer_is_refused_and_nothing_changes(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, rails = _researched(client, temp_output_dir, agent_mode)

    response = client.post(
        f"{EST}/quote-prices", json={"line_ids": [rails["id"], server["id"]]}
    )

    assert response.status_code == 409
    assert "Rack server" in response.json()["detail"]
    assert client.get(EST).json()["lines"][1]["quote_unit_price"] is None


def test_an_unknown_line_is_404(client: TestClient, temp_output_dir: Path, agent_mode) -> None:
    _researched(client, temp_output_dir, agent_mode)
    assert client.post(f"{EST}/quote-prices", json={"line_ids": ["nope"]}).status_code == 404


def test_applying_with_nothing_on_offer_is_409(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})
    response = client.post(f"{EST}/quote-prices", json={})
    assert response.status_code == 409
    assert response.json()["detail"] == "No line is waiting for a quote price."


def test_quote_prices_need_an_estimate(client: TestClient, temp_output_dir: Path) -> None:
    _write_intake(temp_output_dir)
    assert client.post(f"{EST}/quote-prices", json={}).status_code == 404


def test_removing_the_quote_price_offers_it_again(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _, rails = _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})

    response = client.delete(f"{EST}/lines/{rails['id']}/quote-price")

    assert response.status_code == 200
    line = response.json()["lines"][1]
    assert (line["quote_unit_price"], line["priced"], line["quote_price_offer"]) == (None, False, 50.0)
    # Removing it twice is not an error.
    assert client.delete(f"{EST}/lines/{rails['id']}/quote-price").status_code == 200
    assert client.delete(f"{EST}/lines/nope/quote-price").status_code == 404


def test_a_source_replaces_the_quote_price(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _, rails = _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})

    line = client.post(f"{EST}/lines/{rails['id']}/sources", json=SOURCE).json()["lines"][1]

    assert line["quote_unit_price"] is None
    assert (line["price_basis"], line["selected_unit_price"]) == ("median", 45.0)


def test_a_manual_price_replaces_the_quote_price(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _, rails = _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})

    line = client.patch(
        f"{EST}/lines/{rails['id']}", json={"manual_unit_price": 48, "manual_note": "Phone quote"},
    ).json()["lines"][1]

    assert line["quote_unit_price"] is None
    assert (line["price_basis"], line["selected_unit_price"]) == ("unsourced", 48.0)


def test_other_line_edits_keep_the_quote_price(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _, rails = _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})

    line = client.patch(
        f"{EST}/lines/{rails['id']}",
        json={"description": "Rail kit, sliding", "manufacturer": "Acme", "quantity": 3},
    ).json()["lines"][1]

    assert (line["quote_unit_price"], line["extended_price"]) == (50.0, 150.0)


def test_changing_the_part_number_drops_the_quote_price(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    """The quote price says research found nothing for this item; a new part
    number makes it a different item."""
    _, rails = _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})

    line = client.patch(
        f"{EST}/lines/{rails['id']}", json={"part_number": "RK-2"}
    ).json()["lines"][1]

    assert (line["quote_unit_price"], line["priced"]) == (None, False)
    assert line["research_status"] == "idle"
    # Not on offer again until research has been tried on the new item.
    assert line["quote_price_offer"] is None
    assert client.post(f"{EST}/quote-prices", json={"line_ids": [rails["id"]]}).status_code == 409
    client.post(f"{EST}/research", json={"line_ids": [rails["id"]]})
    assert client.get(EST).json()["lines"][1]["quote_price_offer"] == 50.0


def test_a_line_the_run_never_searched_is_not_offered_the_quote_price(
    client: TestClient, temp_output_dir: Path, agent_mode, monkeypatch
) -> None:
    """The user prices a queued line; the run marks it done without searching;
    the user then removes the price. Research has not been tried on it."""
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    monkeypatch.setattr("app.research.runner.MAX_CONCURRENT_LINES", 1)
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        if len(prompts) == 1:
            rails_id = client.get(EST).json()["lines"][1]["id"]
            client.patch(
                f"{EST}/lines/{rails_id}", json={"manual_unit_price": 48, "manual_note": "Phone"}
            )
        return SearchResult(text="No reliable price found.")

    monkeypatch.setattr(agent_mode, "search", search)
    client.post(f"{EST}/seed", json={"quote_id": "q-1"})
    rails = client.get(EST).json()["lines"][1]
    assert (rails["research_status"], rails["research_note"]) == ("done", None)
    assert all("Rail kit" not in p for p in prompts)

    line = client.patch(
        f"{EST}/lines/{rails['id']}", json={"manual_unit_price": None, "manual_note": None}
    ).json()["lines"][1]

    assert (line["priced"], line["quote_price_offer"]) == (False, None)
    assert client.post(f"{EST}/quote-prices", json={"line_ids": [rails["id"]]}).status_code == 409


def test_deleting_every_found_source_does_not_offer_the_quote_price(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    server, _ = _researched(client, temp_output_dir, agent_mode)
    source_id = server["sources"][0]["id"]

    line = client.delete(f"{EST}/lines/{server['id']}/sources/{source_id}").json()["lines"][0]

    assert (line["priced"], line["research_status"], line["research_note"]) == (False, "done", None)
    assert line["quote_price_offer"] is None


def test_a_line_update_cannot_set_the_quote_fields(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _, rails = _researched(client, temp_output_dir, agent_mode)
    line = client.patch(
        f"{EST}/lines/{rails['id']}", json={"quote_unit_price": 1, "quote_item_index": 0},
    ).json()["lines"][1]
    assert (line["quote_unit_price"], line["quote_item_index"]) == (None, 1)


def test_an_estimate_seeded_before_this_change_has_no_offers(
    client: TestClient, temp_output_dir: Path
) -> None:
    _write_intake(temp_output_dir)
    _write_quote(temp_output_dir)
    store.mutate(temp_output_dir, "PR-1", lambda current: Estimate(
        intake_id="PR-1", seeded_from_quote_id="q-1",
        lines=[EstimateLine(
            id="l1", description="Rail kit", research_status="done",
            research_note="No independent pricing found",
        )],
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    ))
    before = client.get(EST).json()
    assert before["lines"][0]["quote_price_offer"] is None
    assert client.post(f"{EST}/quote-prices", json={}).status_code == 409
    assert client.get(EST).json()["revision"] == before["revision"]


def test_reset_from_quote_discards_quote_prices(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _researched(client, temp_output_dir, agent_mode)
    client.post(f"{EST}/quote-prices", json={})
    client.post(f"{EST}/seed", json={"quote_id": "q-1", "replace": True})
    assert [ln["quote_unit_price"] for ln in client.get(EST).json()["lines"]] == [None, None]
