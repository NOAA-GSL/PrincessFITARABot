"""With IDENTITY_HEADER set, a person sees and changes only their own intakes."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
NEW = {"requisition_number": "PR-9", "procurement_name": "Laptops"}


@pytest.fixture(autouse=True)
def identity_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])


def test_create_records_the_owner(client: TestClient, temp_output_dir: Path) -> None:
    r = client.post("/api/intake", json=NEW, headers=ANN)
    assert r.status_code == 200 and r.json()["data"]["owner_email"] == "ann@noaa.gov"
    stored = json.loads((temp_output_dir / "sessions" / "intake-PR-9.json").read_text())
    assert stored["owner_email"] == "ann@noaa.gov"


def test_no_header_is_401(client: TestClient) -> None:
    assert client.get("/api/intake").status_code == 401


def test_others_cannot_see_change_or_delete(client: TestClient) -> None:
    client.post("/api/intake", json=NEW, headers=ANN)
    assert client.get("/api/intake/PR-9", headers=BOB).status_code == 404
    assert client.put("/api/intake/PR-9", json={"purpose": "x"}, headers=BOB).status_code == 404
    assert client.get("/api/intake/PR-9/checklist", headers=BOB).status_code == 404
    assert client.delete("/api/intake/PR-9", headers=BOB).status_code == 404
    assert client.get("/api/intake/PR-9", headers=ANN).status_code == 200
    assert client.get("/api/intake/PR-9", headers=ADMIN).status_code == 200


def test_list_shows_only_my_intakes(client: TestClient) -> None:
    client.post("/api/intake", json=NEW, headers=ANN)
    client.post("/api/intake", json={**NEW, "requisition_number": "PR-10"}, headers=BOB)
    assert [i["id"] for i in client.get("/api/intake", headers=ANN).json()["intakes"]] == ["PR-9"]
    assert client.get("/api/intake", headers=ADMIN).json()["total"] == 2


def test_cannot_take_over_someone_elses_requisition_number(client: TestClient) -> None:
    client.post("/api/intake", json=NEW, headers=ANN)
    assert client.post("/api/intake", json=NEW, headers=BOB).status_code == 409
    assert client.post("/api/intake", json=NEW, headers=ANN).status_code == 200   # the owner may start over


def test_owner_cannot_be_changed_through_update(client: TestClient) -> None:
    client.post("/api/intake", json=NEW, headers=ANN)
    r = client.put("/api/intake/PR-9", json={"owner_email": "bob@noaa.gov", "purchase_path": "micropurchase",
                                              "return_url": "https://evil.example/"}, headers=ANN)
    assert r.status_code == 200
    data = r.json()["data"]
    assert (data["owner_email"], data["purchase_path"], data["return_url"]) == ("ann@noaa.gov", None, None)
