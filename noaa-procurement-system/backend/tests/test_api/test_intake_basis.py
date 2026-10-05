"""Tests for opting a procurement out of the independent estimate."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SOURCE = {
    "source_type": "gsa_advantage",
    "name": "GSA Advantage",
    "reference": "https://www.gsaadvantage.gov/item/123",
    "unit_price": 1500.5,
    "as_of_date": "2026-09-30",
}


def _create_intake(client: TestClient, pr: str = "PR-1") -> None:
    response = client.post(
        "/api/intake", json={"requisition_number": pr, "procurement_name": "Test"}
    )
    assert response.status_code == 200


def _write_quote(output_dir: Path, quote_id: str = "q-1", **extracted) -> None:
    data = {
        "vendor_name": "Acme Reseller",
        "quote_number": "Q-77",
        "total_amount": 15555.54,
        "currency": "USD",
        "confidence_score": 0.9,
        "line_items": [
            {"description": "Rack server", "part_number": "RS-900", "quantity": 2,
             "unit_price": 7777.77, "total": 15555.54},
        ],
    }
    data.update(extracted)
    (output_dir / "quote-analysis" / f"{quote_id}.json").write_text(json.dumps({
        "quote_id": quote_id, "intake_id": "PR-1", "status": "completed", "extracted_data": data,
    }))


def _link_quote(client: TestClient, quote_id: str = "q-1") -> None:
    assert client.put("/api/intake/PR-1", json={"quote_id": quote_id}).status_code == 200


def _opt_out(client: TestClient):
    return client.put("/api/intake/PR-1", json={"price_basis": "vendor_quote"})


def test_opt_out_is_stored_in_manual_mode_with_a_priced_quote(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    response = _opt_out(client)
    assert response.status_code == 200
    assert response.json()["data"]["price_basis"] == "vendor_quote"
    assert client.get("/api/intake/PR-1").json()["data"]["price_basis"] == "vendor_quote"


def test_opt_out_is_409_in_agent_mode(
    client: TestClient, temp_output_dir: Path, agent_mode
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    response = _opt_out(client)
    assert response.status_code == 409
    assert "researched automatically" in response.json()["detail"]
    assert client.get("/api/intake/PR-1").json()["data"]["price_basis"] == "independent_estimate"


def test_opt_out_is_409_without_a_quote(client: TestClient, temp_output_dir: Path) -> None:
    _create_intake(client)
    response = _opt_out(client)
    assert response.status_code == 409
    assert "quote with prices" in response.json()["detail"]


def test_opt_out_is_409_when_the_quote_has_no_prices(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir, total_amount=None, line_items=[])
    _link_quote(client)
    response = _opt_out(client)
    assert response.status_code == 409
    assert "quote with prices" in response.json()["detail"]
    assert client.get("/api/intake/PR-1").json()["data"]["price_basis"] == "independent_estimate"


def test_opt_out_can_link_the_quote_in_the_same_update(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    response = client.put(
        "/api/intake/PR-1", json={"quote_id": "q-1", "price_basis": "vendor_quote"}
    )
    assert response.status_code == 200
    assert response.json()["data"]["price_basis"] == "vendor_quote"


def test_opting_back_in_is_always_allowed(client: TestClient, temp_output_dir: Path) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    assert _opt_out(client).status_code == 200
    response = client.put("/api/intake/PR-1", json={"price_basis": "independent_estimate"})
    assert response.status_code == 200
    assert response.json()["data"]["price_basis"] == "independent_estimate"


def test_estimated_value_is_the_quote_total_while_opted_out(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    # An estimate exists but is not ready; opted out, the quote total shows.
    client.post("/api/estimates/PR-1/seed", json={})
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] is None
    _opt_out(client)
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] == "15555.54"
    listed = client.get("/api/intake").json()["intakes"][0]
    assert listed["data"]["estimated_value"] == "15555.54"


def test_estimated_value_follows_the_kept_estimate_after_opting_back_in(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post(
        "/api/estimates/PR-1/lines", json={"description": "Widget", "quantity": 3}
    ).json()
    line_id = body["lines"][0]["id"]
    client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE)
    _opt_out(client)
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] == "15555.54"
    client.put("/api/intake/PR-1", json={"price_basis": "independent_estimate"})
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] == "4501.50"


def test_estimated_value_ignores_the_opt_out_in_agent_mode(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deployment that gains the agent stops honouring opted-out drafts."""
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    _opt_out(client)
    client.post("/api/estimates/PR-1/seed", json={})
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "agent")
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] is None


def test_choosing_another_quote_ends_the_opt_out(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    assert _opt_out(client).status_code == 200
    _write_quote(temp_output_dir, "q-2")
    response = client.put("/api/intake/PR-1", json={"quote_id": "q-2"})
    assert response.status_code == 200
    assert response.json()["data"]["price_basis"] == "independent_estimate"


def test_resending_the_same_quote_keeps_the_opt_out(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    assert _opt_out(client).status_code == 200
    response = client.put("/api/intake/PR-1", json={"quote_id": "q-1"})
    assert response.status_code == 200
    assert response.json()["data"]["price_basis"] == "vendor_quote"


def test_switching_quote_and_opting_out_together_is_checked(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    assert _opt_out(client).status_code == 200
    _write_quote(temp_output_dir, "q-2", total_amount=None, line_items=[])
    response = client.put(
        "/api/intake/PR-1", json={"quote_id": "q-2", "price_basis": "vendor_quote"}
    )
    assert response.status_code == 409
    data = client.get("/api/intake/PR-1").json()["data"]
    assert data["quote_id"] == "q-1"
    assert data["price_basis"] == "vendor_quote"


def test_list_under_agent_mode_shows_the_estimate_not_the_quote_total(
    client: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    assert _opt_out(client).status_code == 200
    client.post("/api/estimates/PR-1/seed", json={})
    body = client.post(
        "/api/estimates/PR-1/lines", json={"description": "Widget", "quantity": 3}
    ).json()
    line_id = body["lines"][0]["id"]
    client.post(f"/api/estimates/PR-1/lines/{line_id}/sources", json=SOURCE)
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "agent")
    response = client.get("/api/intake")
    assert response.status_code == 200
    assert response.json()["intakes"][0]["data"]["estimated_value"] == "4501.50"


def test_missing_quote_file_after_opting_out_gives_no_value(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _write_quote(temp_output_dir)
    _link_quote(client)
    assert _opt_out(client).status_code == 200
    (temp_output_dir / "quote-analysis" / "q-1.json").unlink()
    response = client.get("/api/intake/PR-1")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["estimated_value"] is None
    assert data["price_basis"] == "vendor_quote"
