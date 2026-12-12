"""A new intake never sits beside the estimate or the sourcing results of an earlier one.

An intake's id is its requisition number, so a new intake may take the place
of an earlier one. What was worked out for the earlier one (its estimate, its
sourcing results) is removed BEFORE the new intake is written: stopped
between the two, there is at worst an old intake with nothing beside it, never
a new intake priced from the old one's estimate.

Everything here happens inside pytest's temporary directory.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.estimates import store as estimate_store
from app.sourcing import store as sourcing_store

SECRET = "s3cret-test-token-0123456789-abcdefgh"
REF = "PROC-2026-0031"


@pytest.fixture(autouse=True)
def out(example_defaults: Path, temp_output_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = Path(get_settings().OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", SECRET)
    return temp_output_dir


def _earlier(client: TestClient, out: Path, *, intake_stays: bool) -> None:
    """An intake with an estimate and sourcing results; then, unless it stays, only what it left behind."""
    assert client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Printer"}).status_code == 200
    assert client.post(f"/api/estimates/{REF}/seed", json={}).status_code == 200
    assert client.post(f"/api/estimates/{REF}/lines", json={"description": "Printer"}).status_code == 200
    assert client.get(f"/api/intake/{REF}/sourcing").status_code == 200
    if not intake_stays:
        (out / "sessions" / f"intake-{REF}.json").unlink()
    assert estimate_store.exists(out, REF) and sourcing_store.load(out, REF) is not None


def _stops(*args: object) -> None:
    raise RuntimeError("stopped here")


@pytest.mark.parametrize("intake_stays", [False, True], ids=["a number used again", "an intake started over"])
def test_what_an_earlier_intake_left_is_gone_before_the_new_wizard_intake_is_written(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, intake_stays: bool
) -> None:
    _earlier(client, out, intake_stays=intake_stays)
    monkeypatch.setattr("app.api.routes.intake.save_intake", _stops)
    with pytest.raises(RuntimeError, match="stopped here"):
        client.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Chairs"})
    assert not estimate_store.exists(out, REF)
    assert sourcing_store.load(out, REF) is None


def test_what_an_earlier_intake_left_is_gone_before_the_new_service_intake_is_written(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _earlier(client, out, intake_stays=False)
    monkeypatch.setattr("app.api.routes.service.save_intake", _stops)
    with pytest.raises(RuntimeError, match="stopped here"):
        client.post("/api/service/intakes", headers={"X-Service-Token": SECRET}, json={
            "external_ref": REF, "owner_email": "ann@noaa.gov", "procurement_name": "Chairs"})
    assert not estimate_store.exists(out, REF)
    assert sourcing_store.load(out, REF) is None


def test_bringing_a_service_intake_up_to_date_keeps_its_estimate_and_sourcing(client: TestClient, out: Path) -> None:
    """Only a NEW intake starts clean: the workflow app sends the same request again before each step."""
    body = {"external_ref": REF, "owner_email": "ann@noaa.gov", "procurement_name": "Printer"}
    assert client.post("/api/service/intakes", headers={"X-Service-Token": SECRET}, json=body).json()["created"] is True
    assert client.post(f"/api/estimates/{REF}/seed", json={}).status_code == 200
    assert client.get(f"/api/intake/{REF}/sourcing").status_code == 200
    assert client.post("/api/service/intakes", headers={"X-Service-Token": SECRET}, json=body).json()["created"] is False
    assert estimate_store.exists(out, REF) and sourcing_store.load(out, REF) is not None
