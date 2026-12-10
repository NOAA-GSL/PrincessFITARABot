"""Sourcing endpoints."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import identity
from app.main import app
from app.models.sourcing import SamEntity, SamFinding
from app.sourcing import store
from tests import faults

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


# ── an error of the disk while the checks are read or started ────────────────

def _intake_file(out: Path, intake: str) -> Path:
    return out / "sessions" / f"intake-{intake}.json"


def _sourcing_file(out: Path, intake: str) -> Path:
    return out / "sourcing" / f"sourcing-{intake}.json"


def _statuses(out: Path, intake: str) -> list[str]:
    stored = store.load(out, intake)
    return [check.status for entry in stored.entries for check in entry.checks.values()]


def _after_the_first(path: Path):
    """Picks every look at ``path`` but the first."""
    seen: list[Path] = []

    def hit(found: Path) -> bool:
        if found != path:
            return False
        seen.append(found)
        return len(seen) > 1

    return hit


@pytest.mark.parametrize(("method", "tail", "body", "status"), [
    ("get", "", None, 200),
    ("post", "/run", {"force": True}, 202),
])
def test_the_intake_is_read_once_so_no_error_follows_the_checks_being_started(
    client, intake, temp_output_dir, monkeypatch, method, tail, body, status
):
    """A second reading that failed was a 503 after the write: the run was dropped and its checks stayed running."""
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(SamFinding(match="not_found")))
    fault = faults.fail(monkeypatch, "open", _after_the_first(_intake_file(temp_output_dir, intake)))
    answer = client.request(method, f"/api/intake/{intake}/sourcing{tail}", json=body)
    fault.over()
    assert answer.status_code == status and fault.calls == 0
    assert "running" in [c["status"] for c in answer.json()["entries"][0]["checks"].values()]
    assert _statuses(temp_output_dir, intake) and "running" not in _statuses(temp_output_dir, intake)


@pytest.mark.parametrize(("method", "tail", "body"), [("get", "", None), ("post", "/run", {"force": True})])
def test_an_intake_that_cannot_be_read_starts_no_check_and_writes_nothing(
    client, intake, temp_output_dir, monkeypatch, method, tail, body
):
    before = _sourcing_file(temp_output_dir, intake).read_bytes()
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(SamFinding(match="not_found")))
    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(temp_output_dir, intake))
    answer = client.request(method, f"/api/intake/{intake}/sourcing{tail}", json=body)
    fault.over()
    assert (answer.status_code, answer.json()) == (503, {"detail": identity.CANNOT_READ})
    assert _sourcing_file(temp_output_dir, intake).read_bytes() == before


@pytest.mark.parametrize(("method", "tail", "body"), [("get", "", None), ("post", "/run", {"force": True})])
@pytest.mark.parametrize("folder", ["estimates", "sourcing"])
def test_a_stored_estimate_or_sourcing_file_that_cannot_be_read_is_a_server_error_and_nothing_is_started(
    intake, temp_output_dir, monkeypatch, method, tail, body, folder
):
    """Not the 503 of an intake that could not be read, and not checks made anew as if none were stored."""
    name = {"estimates": f"estimate-{intake}.json", "sourcing": f"sourcing-{intake}.json"}[folder]
    before = _sourcing_file(temp_output_dir, intake).read_bytes()
    lookups: list[str] = []

    class Counting(FakeSam):
        async def lookup(self, name, *, fresh=False):
            lookups.append(name)
            return self.finding

    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: Counting(SamFinding(match="not_found")))
    fault = faults.fail(monkeypatch, "open", lambda p: p == temp_output_dir / folder / name)
    answer = TestClient(app, raise_server_exceptions=False).request(
        method, f"/api/intake/{intake}/sourcing{tail}", json=body
    )
    fault.over()
    assert answer.status_code == 500 and fault.calls == 1
    assert identity.CANNOT_READ not in answer.text
    assert _sourcing_file(temp_output_dir, intake).read_bytes() == before and lookups == []


@pytest.mark.parametrize(("method", "tail", "body"), [("get", "", None), ("post", "/run", {"force": True})])
def test_checks_that_cannot_be_stored_are_a_server_error_never_said_as_something_that_could_not_be_read(
    intake, temp_output_dir, monkeypatch, method, tail, body
):
    """A full disk is not "could not be read just now, try again shortly"."""
    import os

    before = _sourcing_file(temp_output_dir, intake).read_bytes()
    lookups: list[str] = []

    class Counting(FakeSam):
        async def lookup(self, name, *, fresh=False):
            lookups.append(name)
            return self.finding

    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: Counting(SamFinding(match="not_found")))
    real = os.replace

    def full(src, dst, *args, **kwargs):
        if Path(dst) == _sourcing_file(temp_output_dir, intake):
            raise OSError(28, "No space left on device")
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", full)
    answer = TestClient(app, raise_server_exceptions=False).request(
        method, f"/api/intake/{intake}/sourcing{tail}", json=body
    )
    monkeypatch.setattr(os, "replace", real)
    assert answer.status_code == 500 and identity.CANNOT_READ not in answer.text
    assert _sourcing_file(temp_output_dir, intake).read_bytes() == before and lookups == []


@pytest.mark.parametrize("method", ["put", "delete"])
def test_a_decision_that_was_stored_is_answered_from_the_intake_as_it_was_read_before(
    client, intake, temp_output_dir, monkeypatch, method
):
    """A second reading of the intake that failed was a 503 for a decision already written."""
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: FakeSam(AMBIGUOUS))
    entry_id = _entry_id(client, intake)
    fault = faults.fail(monkeypatch, "open", _after_the_first(_intake_file(temp_output_dir, intake)))
    body = {"kind": "sam_pick", "uei": "UEI2"} if method == "put" else None
    answer = client.request(method, _decision_url(intake, entry_id), json=body)
    fault.over()
    assert answer.status_code == 200 and fault.calls == 0


def test_at_package_generation_sourcing_that_cannot_be_read_is_none_and_an_estimate_leaves_the_warnings_out(
    client, intake, temp_output_dir, monkeypatch
):
    """As the README says it: the sourcing warnings never fail a generation."""
    import json

    from app.api.routes.packages import _sourcing_warnings
    from app.sourcing import rules

    client.get(f"/api/intake/{intake}/sourcing")        # the checks have ended: skipped, no SAM key
    stored = json.loads(_intake_file(temp_output_dir, intake).read_text())
    assert rules.STILL_RUNNING not in _sourcing_warnings(temp_output_dir, stored)
    fault = faults.fail(monkeypatch, "open", lambda p: p == _sourcing_file(temp_output_dir, intake))
    assert rules.STILL_RUNNING in _sourcing_warnings(temp_output_dir, stored)
    fault.over()
    faults.fail(monkeypatch, "open", lambda p: p == temp_output_dir / "estimates" / f"estimate-{intake}.json")
    assert _sourcing_warnings(temp_output_dir, stored) == []
