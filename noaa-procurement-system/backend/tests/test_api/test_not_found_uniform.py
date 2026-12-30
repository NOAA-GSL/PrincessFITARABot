"""With sign-in on, a record that is someone else's answers exactly as one that does not exist.

Otherwise the difference tells which requisition numbers, packages and quotes
are in use. Every route that takes an intake, package or quote id is listed in
ROUTES. ``test_every_route_is_guarded_or_listed`` reads the routes from the app
itself and fails when one is in neither ROUTES nor the short lists of routes
that need no such guard: a route added later is a failure until someone has
decided which it is, whatever its parameters are called and whether or not it
is in the published schema.
"""
import io
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Route

from app.config import get_settings
from app.main import app

ANN, BOB = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}
# Ann's records, and ids of the same shape that nobody has.
THEIRS = {"intake_id": "PR-9", "package_id": "pkg-PR-9"}
MISSING = {"intake_id": "PR-0", "package_id": "pkg-PR-0", "quote_id": "0000zzzz"}

# (method, path as the app declares it, a body the route accepts or None)
ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/api/intake/{intake_id}", None),
    ("PUT", "/api/intake/{intake_id}", {"purpose": "x"}),
    ("GET", "/api/intake/{intake_id}/checklist", None),
    ("PATCH", "/api/intake/{intake_id}/checklist/{key}", {"provided": True}),
    ("DELETE", "/api/intake/{intake_id}", None),
    ("GET", "/api/estimates/{intake_id}", None),
    ("POST", "/api/estimates/{intake_id}/seed", {"replace": True}),
    ("POST", "/api/estimates/{intake_id}/research", {}),
    ("POST", "/api/estimates/{intake_id}/quote-prices", {}),
    ("DELETE", "/api/estimates/{intake_id}/lines/{line_id}/quote-price", None),
    ("POST", "/api/estimates/{intake_id}/lines", {"description": "Mouse"}),
    ("PATCH", "/api/estimates/{intake_id}/lines/{line_id}", {"quantity": 3}),
    ("DELETE", "/api/estimates/{intake_id}/lines/{line_id}", None),
    ("POST", "/api/estimates/{intake_id}/lines/{line_id}/sources", SOURCE),
    ("PATCH", "/api/estimates/{intake_id}/lines/{line_id}/sources/{source_id}", {"unit_price": 1.0}),
    ("DELETE", "/api/estimates/{intake_id}/lines/{line_id}/sources/{source_id}", None),
    ("GET", "/api/intake/{intake_id}/sourcing", None),
    ("POST", "/api/intake/{intake_id}/sourcing/run", {"force": True}),
    ("PUT", "/api/intake/{intake_id}/sourcing/{entry_id}/{check}/decision", {"kind": "noted"}),
    ("DELETE", "/api/intake/{intake_id}/sourcing/{entry_id}/{check}/decision", None),
    ("POST", "/api/intake/{intake_id}/sourcing/suggest-fields", None),
    ("GET", "/api/packages/{package_id}", None),
    ("DELETE", "/api/packages/{package_id}", None),
    ("GET", "/api/packages/{package_id}/download", None),
    ("POST", "/api/quotes/{quote_id}/analyze", {"quote_id": "any", "use_llm": False}),
    ("GET", "/api/quotes/{quote_id}", None),
    ("PUT", "/api/quotes/{quote_id}", {"vendor_name": "Mine now"}),
]
IDS = [f"{method} {path}" for method, path, _ in ROUTES]

# Routes that need no record guard, each for a stated reason. Nothing else may be outside ROUTES.
# Answer without sign-in: they show no record.
OPEN = {
    ("GET", "/api/health"), ("GET", "/api/health/ready"),
    ("GET", "/api/openapi.json"), ("GET", "/api/docs"), ("GET", "/api/redoc"), ("GET", "/docs/oauth2-redirect"),
}
# Need sign-in and name no single record in their address. What they show or change
# is decided inside each (lists filter by owner; create, upload, generate and the
# file route check the record they are given): see test_owner_scope.py,
# test_access_holes.py and the tests further down this file.
SIGNED_IN = {
    ("GET", "/api/intake"), ("POST", "/api/intake"),
    ("POST", "/api/quotes/upload"), ("GET", "/api/quotes"),
    ("POST", "/api/packages/generate"), ("GET", "/api/packages"),
    ("GET", "/api/files/{file_path:path}"),
    ("GET", "/api/defaults"), ("PUT", "/api/defaults"),
}
# The workflow app's API: its own token rule, applied by ServiceGate before any route is looked up.
SERVICE = {
    ("POST", "/api/service/intakes"), ("GET", "/api/service/intakes/{intake_id}"),
    ("GET", "/api/service/intakes/{intake_id}/documents/{filename}"),
    ("POST", "/api/service/preparations"), ("GET", "/api/service/preparations/{external_ref}"),
    ("POST", "/api/service/quotes/read"),
}
SERVICE_SECRET = "s3cret-test-token-0123456789-abcdefgh"


@pytest.fixture(autouse=True)
def identity_on(monkeypatch: pytest.MonkeyPatch, example_defaults: Path) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])


@pytest.fixture
def anns(client: TestClient, temp_output_dir: Path) -> dict[str, str]:
    """Ann's intake PR-9 with an estimate, a quote and a package. Returns the ids a path may need."""
    new = {"requisition_number": "PR-9", "procurement_name": "Laptops"}
    assert client.post("/api/intake", json=new, headers=ANN).status_code == 200
    assert client.post("/api/estimates/PR-9/seed", json={}, headers=ANN).status_code == 200
    lines = client.post("/api/estimates/PR-9/lines", json={"description": "Laptop"}, headers=ANN).json()["lines"]
    line_id = lines[0]["id"]
    sources = client.post(f"/api/estimates/PR-9/lines/{line_id}/sources", json=SOURCE, headers=ANN).json()
    source_id = sources["lines"][0]["sources"][0]["id"]
    up = client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                     data={"intake_id": "PR-9"}, headers=ANN)
    quote_id = up.json()["id"]
    quote_file = temp_output_dir / "quote-analysis" / f"{quote_id}.json"
    quote = json.loads(quote_file.read_text())
    quote.update(status="completed", extracted_data={"vendor_name": "Secret Vendor Inc", "line_items": [
        {"description": "Secret item", "quantity": 1, "unit_price": 99.0, "total": 99.0}]})
    quote_file.write_text(json.dumps(quote))
    assert client.put("/api/intake/PR-9", json={"quote_id": quote_id}, headers=ANN).status_code == 200
    pkg = temp_output_dir / "packages" / "pkg-PR-9"
    pkg.mkdir(parents=True)
    (pkg / "doc.pdf").write_bytes(b"%PDF-1.4 x")
    (pkg / "pkg-PR-9.zip").write_bytes(b"PK")
    (pkg / "package.json").write_text(json.dumps({
        "id": "pkg-PR-9", "intake_id": "PR-9", "requisition_number": "PR-9", "procurement_name": "Laptops",
        "status": "completed", "documents": [], "created_at": "2026-12-01T00:00:00", "owner_email": "ann@noaa.gov"}))
    return {"quote_id": quote_id, "line_id": line_id, "source_id": source_id, "key": "eo_14222",
            "entry_id": "entry-1", "check": "sam_vendor"}


def _snapshot(output_dir: Path) -> dict[str, bytes]:
    files = [p for base in (output_dir, output_dir.parent / "uploads") for p in base.rglob("*") if p.is_file()]
    return {str(p): p.read_bytes() for p in files}


def _same(theirs, missing, theirs_ids: dict[str, str]) -> None:
    """Same status and, once the id asked for is put in, the same bytes."""
    body = theirs.content
    for name, value in theirs_ids.items():
        body = body.replace(value.encode(), MISSING[name].encode())
    assert (theirs.status_code, body) == (missing.status_code, missing.content)
    assert theirs.headers.get("content-type") == missing.headers.get("content-type")


def _declared(routes: list, prefix: str = "") -> set[tuple[str, str]]:
    """Every (method, full path) the app answers, read from the routes themselves.

    Not from the published schema (a route may be left out of it) and not by
    parameter name. A router that was included is walked into; any other kind
    of entry stops the test, so nothing is passed over unread.
    """
    found: set[tuple[str, str]] = set()
    for route in routes:
        if isinstance(route, Route):                        # FastAPI's own route class is one of these
            assert route.methods, f"{prefix}{route.path} answers every method"
            methods = set(route.methods)
            if "GET" in methods:
                methods.discard("HEAD")                     # added by the framework alongside GET
            found |= {(method, prefix + route.path) for method in methods}
        elif hasattr(route, "original_router") and hasattr(route, "include_context"):
            found |= _declared(route.original_router.routes, prefix + route.include_context.prefix)
        else:
            pytest.fail(f"a kind of route this test cannot read: {type(route).__name__}")
    return found


def test_every_route_is_guarded_or_listed() -> None:
    guarded = {(method, path) for method, path, _ in ROUTES}
    groups = (guarded, OPEN, SIGNED_IN, SERVICE)
    assert sum(len(g) for g in groups) == len(set().union(*groups)), "a route is in two lists"
    declared = _declared(app.routes)
    assert declared - set().union(*groups) == set(), "routes nobody has decided about"
    assert set().union(*groups) - declared == set(), "listed, but the app has no such route"
    assert all(path.startswith("/api/service/") for _, path in SERVICE)


def test_the_route_walk_sees_what_the_schema_and_parameter_names_do_not() -> None:
    """A hidden route, one that takes its id as a query parameter, and one under a router inside a router."""
    inner, outer, other = APIRouter(), APIRouter(), FastAPI()

    @inner.get("/hidden/{anything}", include_in_schema=False)
    def hidden(anything: str) -> None: ...

    @inner.delete("/things")
    def by_query(intake_id: str) -> None: ...

    @other.post("/direct/{record}")
    def direct(record: str) -> None: ...

    outer.include_router(inner, prefix="/v2")
    other.include_router(outer, prefix="/api")
    found = _declared(other.routes)
    assert {("GET", "/api/v2/hidden/{anything}"), ("DELETE", "/api/v2/things"), ("POST", "/direct/{record}")} <= found
    assert "/api/v2/hidden/{anything}" not in other.openapi()["paths"]


def _url(path: str) -> str:
    return path.replace("{file_path:path}", "packages/x/y").replace("{", "").replace("}", "")


def test_only_the_listed_routes_answer_without_sign_in(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """The lists above are what the app does: nothing outside OPEN answers a request with no sign-in header."""
    for method, path in sorted({(m, p) for m, p, _ in ROUTES} | SIGNED_IN):
        assert client.request(method, _url(path)).status_code == 401, (method, path)
    for method, path in sorted(OPEN):
        assert client.request(method, _url(path)).status_code == 200, (method, path)
    # The service API is not there at all until it has a token, and then asks for it: sign-in is not its rule.
    for method, path in sorted(SERVICE):
        assert client.request(method, _url(path), headers=ANN).status_code == 404, (method, path)
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", SERVICE_SECRET)
    for method, path in sorted(SERVICE):
        assert client.request(method, _url(path), headers=ANN).status_code == 401, (method, path)


@pytest.mark.parametrize(("method", "path", "body"), ROUTES, ids=IDS)
def test_someone_elses_answers_as_missing(
    client: TestClient, temp_output_dir: Path, anns: dict[str, str],
    method: str, path: str, body: dict[str, Any] | None,
) -> None:
    theirs_ids = {**THEIRS, "quote_id": anns["quote_id"]}
    theirs_url, missing_url = path.format(**{**anns, **theirs_ids}), path.format(**{**anns, **MISSING})
    before = _snapshot(temp_output_dir)

    # A request the route would carry out for the owner.
    kwargs: dict[str, Any] = {} if body is None else {"json": body}
    theirs = client.request(method, theirs_url, headers=BOB, **kwargs)
    missing = client.request(method, missing_url, headers=BOB, **kwargs)
    assert "Secret" not in theirs.text and "ann@" not in theirs.text
    # 404 everywhere; research is switched off in tests, which is a 409 before any intake is looked up.
    assert theirs.status_code == (409 if path.endswith("/research") else 404)
    _same(theirs, missing, theirs_ids)

    # A body that does not validate: refused the same way, before anything is looked up.
    if body is not None:
        bad_theirs = client.request(method, theirs_url, headers=BOB, content=b'{"quantity": {"a": [')
        bad_missing = client.request(method, missing_url, headers=BOB, content=b'{"quantity": {"a": [')
        _same(bad_theirs, bad_missing, theirs_ids)
        assert bad_theirs.status_code >= 400

    # Not signed in: 401 either way.
    assert client.request(method, theirs_url, **kwargs).status_code == 401
    assert client.request(method, missing_url, **kwargs).status_code == 401

    assert _snapshot(temp_output_dir) == before          # nothing of Ann's was touched
    # The same request from Ann is not turned away as "not found" (the row is a real route for her).
    if method == "GET":
        assert client.request(method, theirs_url, headers=ANN).status_code == 200


def test_research_answers_the_same_when_research_is_on(
    client: TestClient, anns: dict[str, str], agent_mode: object
) -> None:
    theirs = client.post("/api/estimates/PR-9/research", json={}, headers=BOB)
    missing = client.post("/api/estimates/PR-0/research", json={}, headers=BOB)
    assert theirs.status_code == 404
    _same(theirs, missing, THEIRS)


def test_generate_answers_the_same(client: TestClient, temp_output_dir: Path, anns: dict[str, str]) -> None:
    before = _snapshot(temp_output_dir)
    theirs = client.post("/api/packages/generate", json={"intake_id": "PR-9"}, headers=BOB)
    missing = client.post("/api/packages/generate", json={"intake_id": "PR-0"}, headers=BOB)
    assert theirs.status_code == 404
    _same(theirs, missing, THEIRS)
    assert _snapshot(temp_output_dir) == before


def test_upload_for_an_intake_answers_the_same(client: TestClient, temp_output_dir: Path, anns: dict[str, str]) -> None:
    before = _snapshot(temp_output_dir)

    def upload(intake_id: str, name: str = "q.pdf"):
        return client.post("/api/quotes/upload", files={"file": (name, io.BytesIO(b"%PDF-1.4"), "application/pdf")},
                           data={"intake_id": intake_id}, headers=BOB)

    theirs, missing = upload("PR-9"), upload("PR-0")
    assert theirs.status_code == 404
    _same(theirs, missing, THEIRS)
    _same(upload("PR-9", "q.txt"), upload("PR-0", "q.txt"), THEIRS)
    assert _snapshot(temp_output_dir) == before          # no quote was stored under either number


def test_linking_or_seeding_from_a_quote_answers_the_same(
    client: TestClient, temp_output_dir: Path, anns: dict[str, str]
) -> None:
    assert client.post("/api/intake", json={"requisition_number": "PR-7", "procurement_name": "Mice"},
                       headers=BOB).status_code == 200
    ids = {"quote_id": anns["quote_id"]}
    theirs = client.put("/api/intake/PR-7", json={"quote_id": anns["quote_id"]}, headers=BOB)
    missing = client.put("/api/intake/PR-7", json={"quote_id": MISSING["quote_id"]}, headers=BOB)
    assert theirs.status_code == 404
    _same(theirs, missing, ids)
    theirs = client.post("/api/estimates/PR-7/seed", json={"quote_id": anns["quote_id"]}, headers=BOB)
    missing = client.post("/api/estimates/PR-7/seed", json={"quote_id": MISSING["quote_id"]}, headers=BOB)
    assert theirs.status_code == 404
    _same(theirs, missing, ids)
    assert json.loads((temp_output_dir / "sessions" / "intake-PR-7.json").read_text()).get("quote_id") is None


def test_files_answer_the_same(client: TestClient, anns: dict[str, str]) -> None:
    theirs = client.get("/api/files/packages/pkg-PR-9/doc.pdf", headers=BOB)
    missing = client.get("/api/files/packages/pkg-PR-0/doc.pdf", headers=BOB)
    assert theirs.status_code == 404
    _same(theirs, missing, THEIRS)


def test_the_bodies_are_the_ones_the_routes_always_gave(client: TestClient, anns: dict[str, str]) -> None:
    """Pinned, so a change to one side of the comparison is noticed here as well."""
    quote_id = anns["quote_id"]
    expected = {
        "/api/intake/PR-9": "Intake session not found: PR-9",
        "/api/estimates/PR-9": "Estimate not found: PR-9",
        "/api/intake/PR-9/sourcing": "Intake session not found: PR-9",
        "/api/packages/pkg-PR-9": "Package not found: pkg-PR-9",
        "/api/packages/pkg-PR-9/download": "Package ZIP not found: pkg-PR-9",
        f"/api/quotes/{quote_id}": f"Quote not found: {quote_id}",
    }
    for url, detail in expected.items():
        r = client.get(url, headers=BOB)
        assert (r.status_code, r.json()) == (404, {"detail": detail})
    r = client.post("/api/packages/generate", json={"intake_id": "PR-9"}, headers=BOB)
    assert (r.status_code, r.json()) == (404, {"detail": "Intake not found: PR-9"})


def test_with_sign_in_off_a_missing_record_answers_as_before(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    assert client.get("/api/intake/PR-0").json() == {"detail": "Intake session not found: PR-0"}
    assert client.get("/api/estimates/PR-0").json() == {"detail": "Estimate not found: PR-0"}
    assert client.get("/api/packages/pkg-PR-0").json() == {"detail": "Package not found: pkg-PR-0"}
    assert client.get("/api/quotes/0000zzzz").json() == {"detail": "Quote not found: 0000zzzz"}
