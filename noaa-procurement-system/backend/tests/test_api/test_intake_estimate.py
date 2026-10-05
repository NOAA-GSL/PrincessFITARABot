"""Tests for how intake endpoints reflect the intake's estimate."""
from pathlib import Path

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


def _priced_estimate(client: TestClient, pr: str = "PR-1") -> None:
    client.post(f"/api/estimates/{pr}/seed", json={})
    body = client.post(
        f"/api/estimates/{pr}/lines", json={"description": "Widget", "quantity": 3}
    ).json()
    line_id = body["lines"][0]["id"]
    response = client.post(f"/api/estimates/{pr}/lines/{line_id}/sources", json=SOURCE)
    assert response.status_code == 200 and response.json()["ready"] is True


def test_stored_estimated_value_is_returned_when_there_is_no_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    client.put("/api/intake/PR-1", json={"estimated_value": "5000"})
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] == "5000"


def test_estimated_value_is_null_while_estimate_is_not_ready(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    client.put("/api/intake/PR-1", json={"estimated_value": "5000"})
    client.post("/api/estimates/PR-1/seed", json={})
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] is None


def test_estimated_value_is_derived_from_ready_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _priced_estimate(client)
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] == "4501.50"
    listed = client.get("/api/intake").json()["intakes"][0]
    assert listed["data"]["estimated_value"] == "4501.50"


def test_put_cannot_override_the_derived_estimated_value(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _priced_estimate(client)
    response = client.put("/api/intake/PR-1", json={"estimated_value": "1"})
    assert response.json()["data"]["estimated_value"] == "4501.50"
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] == "4501.50"


def test_current_step_accepts_the_fifth_wizard_step(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    response = client.put("/api/intake/PR-1", json={"current_step": 5})
    assert response.status_code == 200
    assert response.json()["data"]["current_step"] == 5
    assert client.put("/api/intake/PR-1", json={"current_step": 6}).status_code == 422


def test_recreating_an_intake_does_not_inherit_the_old_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _priced_estimate(client)
    # Creating an intake with the same requisition number replaces the old one.
    _create_intake(client)
    assert client.get("/api/estimates/PR-1").status_code == 404
    assert client.get("/api/intake/PR-1").json()["data"]["estimated_value"] is None


def test_deleting_an_intake_deletes_its_estimate(
    client: TestClient, temp_output_dir: Path
) -> None:
    _create_intake(client)
    _priced_estimate(client)
    estimate_file = temp_output_dir / "estimates" / "estimate-PR-1.json"
    assert estimate_file.exists()
    assert client.delete("/api/intake/PR-1").status_code == 200
    assert not estimate_file.exists()
