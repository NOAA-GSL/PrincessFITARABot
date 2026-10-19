"""Sourcing endpoints."""
from pathlib import Path

import pytest

from app.models.sourcing import SamEntity, SamFinding

AMBIGUOUS = SamFinding(match="ambiguous", candidates=[
    SamEntity(legal_name="Acme LLC", uei="UEI1"), SamEntity(legal_name="Acme Inc", uei="UEI2")])


class FakeSam:
    def __init__(self, finding):
        self.finding = finding

    async def lookup(self, name, *, fresh=False):
        return self.finding


@pytest.fixture
def intake(client, temp_output_dir):
    client.post("/api/intake", json={"requisition_number": "PR-S", "procurement_name": "Widgets",
                                     "requirement_kind": "supply"})
    client.post("/api/estimates/PR-S/seed", json={})
    client.post("/api/estimates/PR-S/lines", json={"description": "Widget", "manufacturer": "Acme"})
    return "PR-S"


def test_get_without_a_key_skips_and_warns(client, intake):
    body = client.get(f"/api/intake/{intake}/sourcing").json()
    assert body["sam_configured"] is False
    # The background task ran after the response; read again for its result.
    body = client.get(f"/api/intake/{intake}/sourcing").json()
    check = body["entries"][0]["checks"]["sam_manufacturer"]
    assert check["status"] == "skipped"
    assert "SAM lookups are not set up; check manufacturers and vendors at sam.gov." in body["warnings"]


def test_get_of_an_unknown_intake_is_404(client):
    assert client.get("/api/intake/PR-404/sourcing").status_code == 404


def test_get_runs_lookups_with_a_client(client, intake, monkeypatch):
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(AMBIGUOUS))
    client.get(f"/api/intake/{intake}/sourcing")
    body = client.get(f"/api/intake/{intake}/sourcing").json()
    assert body["entries"][0]["checks"]["sam_manufacturer"]["sam"]["match"] == "ambiguous"
    assert any("pick the right one" in w for w in body["warnings"])


def test_run_with_force_checks_again(client, intake, monkeypatch):
    client.get(f"/api/intake/{intake}/sourcing")  # skipped: no key
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(SamFinding(match="not_found")))
    response = client.post(f"/api/intake/{intake}/sourcing/run", json={"force": True})
    assert response.status_code == 202
    check = client.get(f"/api/intake/{intake}/sourcing").json()["entries"][0]["checks"]["sam_manufacturer"]
    assert check["sam"]["match"] == "not_found"


def _entry_id(client, intake):
    return client.get(f"/api/intake/{intake}/sourcing").json()["entries"][0]["id"]


def _decision_url(intake, entry_id, check="sam_manufacturer"):
    return f"/api/intake/{intake}/sourcing/{entry_id}/{check}/decision"


def test_pick_and_clear_a_registration(client, intake, monkeypatch):
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(AMBIGUOUS))
    entry_id = _entry_id(client, intake)
    response = client.put(_decision_url(intake, entry_id), json={"kind": "sam_pick", "uei": "UEI2"})
    assert response.status_code == 200
    check = response.json()["entries"][0]["checks"]["sam_manufacturer"]
    assert check["decision"]["uei"] == "UEI2"
    assert not any("pick the right one" in w for w in response.json()["warnings"])
    cleared = client.delete(_decision_url(intake, entry_id)).json()
    assert cleared["entries"][0]["checks"]["sam_manufacturer"]["decision"] is None


@pytest.mark.parametrize("body", [
    {"kind": "sam_pick", "uei": "UEI9"},   # not a candidate
    {"kind": "noted"},                      # noted is for not_found
])
def test_decisions_that_do_not_fit_are_422(client, intake, monkeypatch, body):
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(AMBIGUOUS))
    entry_id = _entry_id(client, intake)
    assert client.put(_decision_url(intake, entry_id), json=body).status_code == 422


def test_a_decision_on_a_check_that_is_not_done_is_422(client, intake):
    entry_id = _entry_id(client, intake)  # skipped
    assert client.put(_decision_url(intake, entry_id), json={"kind": "noted"}).status_code == 422


def test_unknown_entry_or_check_is_404(client, intake):
    assert client.put(_decision_url(intake, "line-nope"), json={"kind": "noted"}).status_code == 404
    entry_id = _entry_id(client, intake)
    assert client.put(_decision_url(intake, entry_id, "sam_vendor"), json={"kind": "noted"}).status_code == 404


def test_suggest_fields_without_a_provider_is_503(client, intake):
    assert client.post(f"/api/intake/{intake}/sourcing/suggest-fields").status_code == 503


def test_suggest_fields_fills_the_codes(client, intake, monkeypatch):
    from tests.test_sourcing.test_suggest import FakeProvider

    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: FakeProvider())
    data = client.post(f"/api/intake/{intake}/sourcing/suggest-fields").json()["data"]
    assert data["psc_code"] == "7025" and data["psc_code_reason"]


def test_warnings_include_person_checks_and_codes(client, intake):
    warnings = client.get(f"/api/intake/{intake}/sourcing").json()["warnings"]
    assert warnings[:3] == [
        "Agency inventory has not been confirmed as checked (FAR 8.002).",
        "Excess property (GSAXcess) has not been confirmed as checked (FAR 8.002).",
        "PSC and NAICS codes are missing.",
    ]


def test_a_decision_on_an_intake_without_sourcing_is_404_and_writes_nothing(client, temp_output_dir):
    client.post("/api/intake", json={"requisition_number": "PR-N", "procurement_name": "Widgets",
                                     "requirement_kind": "supply"})
    assert client.put(_decision_url("PR-N", "line-x"), json={"kind": "noted"}).status_code == 404
    assert client.delete(_decision_url("PR-N", "line-x")).status_code == 404
    assert not (Path(temp_output_dir) / "sourcing" / "sourcing-PR-N.json").exists()


def test_a_decision_on_an_unknown_intake_is_404(client):
    assert client.put(_decision_url("PR-404", "line-x"), json={"kind": "noted"}).status_code == 404


def test_comment_is_stripped_and_capped(client, intake, monkeypatch):
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(SamFinding(match="not_found")))
    entry_id = _entry_id(client, intake)
    client.get(f"/api/intake/{intake}/sourcing")
    ok = client.put(_decision_url(intake, entry_id), json={"kind": "noted", "comment": "  fine  "})
    assert ok.json()["entries"][0]["checks"]["sam_manufacturer"]["decision"]["comment"] == "fine"
    padded = "x" * 500 + "   "
    assert client.put(_decision_url(intake, entry_id), json={"kind": "noted", "comment": padded}).status_code == 200
    too_long = client.put(_decision_url(intake, entry_id), json={"kind": "noted", "comment": "x" * 501})
    assert too_long.status_code == 422


def test_check_again_keeps_a_decision_while_the_finding_is_unchanged(client, intake, monkeypatch):
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(AMBIGUOUS))
    entry_id = _entry_id(client, intake)
    client.put(_decision_url(intake, entry_id), json={"kind": "sam_pick", "uei": "UEI2"})
    client.post(f"/api/intake/{intake}/sourcing/run", json={"force": True})
    body = client.get(f"/api/intake/{intake}/sourcing").json()
    check = body["entries"][0]["checks"]["sam_manufacturer"]
    assert (check["status"], check["decision"]["uei"]) == ("done", "UEI2")
    assert not any("pick the right one" in w for w in body["warnings"])


def test_check_again_drops_a_decision_when_the_finding_changed(client, intake, monkeypatch):
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(AMBIGUOUS))
    entry_id = _entry_id(client, intake)
    client.put(_decision_url(intake, entry_id), json={"kind": "sam_pick", "uei": "UEI2"})
    changed = SamFinding(match="ambiguous", candidates=[SamEntity(legal_name="Acme LLC", uei="UEI1"),
                                                        SamEntity(legal_name="Acme Co", uei="UEI3")])
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(changed))
    client.post(f"/api/intake/{intake}/sourcing/run", json={"force": True})
    body = client.get(f"/api/intake/{intake}/sourcing").json()
    check = body["entries"][0]["checks"]["sam_manufacturer"]
    assert (check["status"], check["decision"]) == ("done", None)
    assert any("pick the right one" in w for w in body["warnings"])
