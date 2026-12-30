"""Estimates, sourcing, packages, quotes, files and settings follow the intake's owner."""
import inspect
import io
import json
import shutil
from pathlib import Path

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

from app import defaults as defaults_module
from app.api.routes.packages import start_package
from app.config import get_settings
from app.models import PackageGenerateRequest

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}


@pytest.fixture(autouse=True)
def identity_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])


@pytest.fixture
def anns(client: TestClient, temp_output_dir: Path) -> Path:
    """Ann's intake PR-9 with an (empty) estimate and a package directory holding one document."""
    client.post("/api/intake", json={"requisition_number": "PR-9", "procurement_name": "Laptops"}, headers=ANN)
    assert client.post("/api/estimates/PR-9/seed", json={}, headers=ANN).status_code == 200
    pkg = temp_output_dir / "packages" / "pkg-PR-9"
    pkg.mkdir(parents=True)
    (pkg / "doc.pdf").write_bytes(b"%PDF-1.4 x")
    (pkg / "pkg-PR-9.zip").write_bytes(b"PK")
    (pkg / "package.json").write_text(json.dumps({
        "id": "pkg-PR-9", "intake_id": "PR-9", "requisition_number": "PR-9", "procurement_name": "Laptops",
        "status": "completed", "documents": [], "created_at": "2026-12-01T00:00:00"}))
    return temp_output_dir


def test_estimates_and_sourcing(client: TestClient, anns: Path) -> None:
    assert client.get("/api/estimates/PR-9", headers=BOB).status_code == 404
    assert client.post("/api/estimates/PR-9/seed", json={}, headers=BOB).status_code == 404
    assert client.get("/api/intake/PR-9/sourcing", headers=BOB).status_code == 404
    assert client.get("/api/estimates/PR-9", headers=ANN).status_code == 200


def test_packages(client: TestClient, anns: Path) -> None:
    assert client.get("/api/packages/pkg-PR-9", headers=BOB).status_code == 404
    assert client.get("/api/packages/pkg-PR-9/download", headers=BOB).status_code == 404
    assert client.delete("/api/packages/pkg-PR-9", headers=BOB).status_code == 404
    assert client.post("/api/packages/generate", json={"intake_id": "PR-9"}, headers=BOB).status_code == 404
    assert client.get("/api/packages", headers=BOB).json()["total"] == 0
    assert client.get("/api/packages", headers=ANN).json()["total"] == 1
    assert client.get("/api/packages/pkg-PR-9", headers=ADMIN).status_code == 200


def test_files(client: TestClient, anns: Path) -> None:
    assert client.get("/api/files/packages/pkg-PR-9/doc.pdf", headers=ANN).status_code == 200
    assert client.get("/api/files/packages/pkg-PR-9/doc.pdf", headers=BOB).status_code == 404
    # Bob owns a package of his own; a path that climbs out of it must not reach Ann's files.
    client.post("/api/intake", json={"requisition_number": "PR-10", "procurement_name": "Mice"}, headers=BOB)
    mine = anns / "packages" / "pkg-PR-10"
    mine.mkdir()
    (mine / "package.json").write_text(json.dumps({"id": "pkg-PR-10", "intake_id": "PR-10"}))
    sneaky = "/api/files/packages/pkg-PR-10/%2e%2e/pkg-PR-9/doc.pdf"
    assert client.get(sneaky, headers=BOB).status_code == 404
    # Anything that is not inside a package directory is for administrators.
    assert client.get("/api/files/sessions/intake-PR-9.json", headers=ANN).status_code == 404
    assert client.get("/api/files/sessions/intake-PR-9.json", headers=ADMIN).status_code == 200


def test_quotes(client: TestClient, anns: Path) -> None:
    up = client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                     data={"intake_id": "PR-9"}, headers=ANN)
    qid = up.json()["id"]
    assert client.get(f"/api/quotes/{qid}", headers=ANN).status_code == 200
    assert client.get(f"/api/quotes/{qid}", headers=BOB).status_code == 404
    # (A body that validates: one that does not is a 422 for everyone, before any quote is looked up.)
    assert client.post(f"/api/quotes/{qid}/analyze", json={"quote_id": qid}, headers=BOB).status_code == 404
    assert client.post(f"/api/quotes/{qid}/analyze", headers=BOB).status_code == 404
    # An empty list, not a 404: the same answer as for an intake that does not exist.
    listed = client.get("/api/quotes", params={"intake_id": "PR-9"}, headers=BOB)
    assert (listed.status_code, listed.json()) == (200, {"quotes": [], "total": 0})
    bad = client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                      data={"intake_id": "PR-9"}, headers=BOB)
    assert bad.status_code == 404


@pytest.fixture
def temp_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Settings are read from and written to a copy, never the developer's own defaults.json."""
    repo = tmp_path / "repo"
    repo.mkdir()
    example = Path(__file__).resolve().parents[4] / "defaults.example.json"
    shutil.copy(example, repo / "defaults.example.json")
    shutil.copy(example, repo / "defaults.json")
    monkeypatch.setattr(defaults_module, "_repo_root", lambda: repo)
    defaults_module.invalidate_cache()
    yield repo / "defaults.json"
    defaults_module.invalidate_cache()


def _valid_settings(current: dict) -> dict:
    """The example file's settings with its placeholders (XXX-XXX-XXXX and the like) filled in, so PUT accepts them."""
    payload = json.loads(json.dumps(current))
    for contact in payload["contacts"].values():
        contact.update(name="Pat Lee", phone="303-555-0100", email="pat.lee@noaa.gov")
    return payload


def test_settings_are_for_administrators(client: TestClient, temp_defaults: Path) -> None:
    before = temp_defaults.read_bytes()
    current = client.get("/api/defaults", headers=ADMIN)
    assert current.status_code == 200
    payload = _valid_settings(current.json())
    assert client.put("/api/defaults", json=payload, headers=ANN).status_code == 403
    assert temp_defaults.read_bytes() == before
    # The same body from an administrator is saved.
    assert client.put("/api/defaults", json=payload, headers=ADMIN).status_code == 200
    assert temp_defaults.read_bytes() != before


def test_reading_settings_needs_a_signed_in_person(client: TestClient, temp_defaults: Path) -> None:
    r = client.get("/api/defaults")
    assert (r.status_code, r.json()) == (401, {"detail": "Not signed in"})
    assert client.get("/api/defaults", headers=ANN).status_code == 200          # anyone signed in may read them


def test_reading_settings_with_sign_in_off_is_as_before(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, temp_defaults: Path
) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    assert client.get("/api/defaults").status_code == 200


def test_the_route_checks_the_owner_and_the_plain_function_does_not(client: TestClient, anns: Path) -> None:
    """``start_package`` is for callers that have done their own check (the service API).

    It takes no ``Depends`` defaults, so calling it directly cannot go wrong by
    leaving an argument out; the owner check lives in the route around it.
    """
    for name, parameter in inspect.signature(start_package).parameters.items():
        # The one default is a plain None, by keyword only: the run of a preparation, when one is asking.
        assert parameter.default is inspect.Parameter.empty or (
            (name, parameter.default, parameter.kind) == ("preparation_run", None, inspect.Parameter.KEYWORD_ONLY)), name
    request = PackageGenerateRequest(intake_id="PR-9", convert_to_pdf=False)
    # No owner check: it gets as far as generation, which stops because this
    # intake's estimate has no lines ("estimate not ready", 409).
    with pytest.raises(HTTPException) as e:
        start_package(request, BackgroundTasks(), get_settings())
    assert e.value.status_code == 409
    # The route: the same 409 for the owner, "not found" for anyone else.
    body = {"intake_id": "PR-9", "convert_to_pdf": False}
    assert client.post("/api/packages/generate", json=body, headers=ANN).status_code == 409
    theirs = client.post("/api/packages/generate", json=body, headers=BOB)
    assert (theirs.status_code, theirs.json()) == (404, {"detail": "Intake not found: PR-9"})


def test_identity_off_changes_nothing(client: TestClient, monkeypatch: pytest.MonkeyPatch, anns: Path) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    assert client.get("/api/packages/pkg-PR-9").status_code == 200
    assert client.get("/api/files/sessions/intake-PR-9.json").status_code == 200
    assert client.get("/api/estimates/PR-9").status_code == 200
