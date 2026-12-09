"""Text that cannot be written down as UTF-8 (half of a surrogate pair, from a JSON escape).

A body that holds such text is refused before anything is stored. A record
that holds it already (stored before the rule) is never a server error: the
list leaves it out, and reading it alone is a plain refusal. An id that fails
the rules for an id is not repeated in the answer.

Everything here happens inside pytest's temporary directory, the defaults
file included: the ``out`` fixture checks before any test sends anything.
"""
import io
import json
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from pydantic_core import PydanticSerializationError

from app import defaults as defaults_module
from app import errors
from app.config import get_settings
from app.main import app
from tests.test_api.test_defaults import _valid_payload

S = "a\ud800b"                       # as json.loads gives it for "a\ud800b"
LONG = "A" * 300
SECRET = "s3cret-test-token-0123456789-abcdefgh"
PDF = b"%PDF-1.4 a quote"
SOURCE = {"source_type": "gsa_advantage", "name": "GSA Advantage",
          "reference": "https://www.gsaadvantage.gov/item/123", "unit_price": 6100.0, "as_of_date": "2026-09-30"}


@pytest.fixture(autouse=True)
def out(example_defaults: Path, temp_output_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    s = get_settings()
    base = Path(s.OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    assert tmp_path.resolve() in Path(s.UPLOAD_DIR).resolve().parents, "not a pytest temp dir"
    assert tmp_path.resolve() in defaults_module.defaults_path().resolve().parents, "not a pytest temp dir"
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    return temp_output_dir


@pytest.fixture
def quiet() -> TestClient:
    """A client that turns an unhandled error into the 500 a browser would get."""
    return TestClient(app, raise_server_exceptions=False)


def _send(client: TestClient, method: str, url: str, body: object, **headers: str):
    """The body as a browser could send it: the half pair as a JSON escape."""
    payload = json.dumps(body).encode()
    assert b"\\ud800" in payload
    return client.request(method, url, content=payload, headers={"content-type": "application/json", **headers})


def _files(tmp_path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*")
            if p.is_file() and p.suffix != ".lock"}


@pytest.fixture
def made(quiet: TestClient) -> dict[str, str]:
    """An intake with an estimate line that has a source, a sourcing entry and a quote."""
    assert quiet.post("/api/intake", json={"requisition_number": "PR-1", "procurement_name": "x"}).status_code == 200
    assert quiet.post("/api/estimates/PR-1/seed", json={}).status_code == 200
    line = quiet.post("/api/estimates/PR-1/lines", json={"description": "Laptop", "quantity": 2}).json()["lines"][0]
    sourced = quiet.post(f"/api/estimates/PR-1/lines/{line['id']}/sources", json=SOURCE)
    assert sourced.status_code == 200
    upload = quiet.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")},
                        data={"intake_id": "PR-1"})
    assert upload.status_code == 200
    return {"line": line["id"], "source": sourced.json()["lines"][0]["sources"][0]["id"], "quote": upload.json()["id"]}


BODIES = [
    ("POST", "/api/intake", {"requisition_number": "PR-2", "procurement_name": S}),
    ("POST", "/api/intake", {"requisition_number": "PR-2", "procurement_name": "x", "extra": {"deep": [S]}}),
    ("POST", "/api/intake", {"requisition_number": "PR-2", "procurement_name": "x", S: 1}),
    ("PUT", "/api/intake/PR-1", {"purpose": S}),
    ("PUT", "/api/intake/PR-1", {"salient_characteristics": ["fine", S]}),
    ("PUT", "/api/intake/PR-1", {"quote_id": S}),
    ("PATCH", "/api/intake/PR-1/checklist/market_research", {"provided": True, "note": S}),
    ("POST", "/api/packages/generate", {"intake_id": S}),
    ("POST", "/api/estimates/PR-1/seed", {"quote_id": S, "replace": True}),
    ("POST", "/api/estimates/PR-1/lines", {"description": S}),
    ("PATCH", "/api/estimates/PR-1/lines/{line}", {"description": S}),
    ("POST", "/api/estimates/PR-1/lines/{line}/sources", {**SOURCE, "name": S}),
    ("PATCH", "/api/estimates/PR-1/lines/{line}/sources/{source}", {"name": S}),
    ("POST", "/api/estimates/PR-1/research", {"line_ids": [S]}),
    ("POST", "/api/estimates/PR-1/quote-prices", {"line_ids": [S]}),
    ("PUT", "/api/quotes/{quote}", {"vendor_name": S}),
    ("PUT", "/api/quotes/{quote}", {"line_items": [{"description": S}]}),
    ("POST", "/api/quotes/{quote}/analyze", {"quote_id": S, "use_llm": False}),
    ("POST", "/api/intake/PR-1/sourcing/run", {"force": True, "note": S}),
    ("PUT", "/api/intake/PR-1/sourcing/e1/mandatory/decision", {"kind": "noted", "comment": S}),
    ("POST", "/api/service/intakes", {"external_ref": "PROC-1", "owner_email": "ann@noaa.gov", "procurement_name": S}),
    ("POST", "/api/service/intakes", {"external_ref": "PROC-1", "owner_email": "ann@noaa.gov",
                                      "procurement_name": "x", "estimated_value": S}),
]


@pytest.mark.parametrize(("method", "url", "body"), BODIES, ids=[f"{m} {u} {i}" for i, (m, u, _) in enumerate(BODIES)])
def test_a_body_with_text_that_cannot_be_stored_is_422_and_stores_nothing(
    quiet: TestClient, made: dict[str, str], tmp_path: Path, method: str, url: str, body: dict
) -> None:
    before = _files(tmp_path)
    r = _send(quiet, method, url.format(**made), body, **{"X-Service-Token": SECRET})
    assert r.status_code == 422, r.text
    assert "detail" in r.json()                 # an answer a browser can read
    assert _files(tmp_path) == before


@pytest.mark.parametrize("where", ["a field", "a field the settings do not have", "a name inside a section"])
def test_settings_with_text_that_cannot_be_stored_are_422_and_the_file_is_as_it_was(
    quiet: TestClient, example_defaults: Path, where: str
) -> None:
    """The whole body is looked at, as for every other body: also what the settings would not keep."""
    before = example_defaults.read_bytes()
    body = _valid_payload()
    assert quiet.put("/api/defaults", json=body).status_code == 200      # the body is otherwise one that is accepted
    accepted = example_defaults.read_bytes()
    if where == "a field":
        body["office"]["name"] = S
    elif where == "a field the settings do not have":
        body["note"] = S
    else:
        body["office"][S] = "x"
    r = _send(quiet, "PUT", "/api/defaults", body)
    assert r.status_code == 422, r.text
    assert example_defaults.read_bytes() == accepted and before


# ── a record that holds such text already ───────────────────────────────────

def _stored(out: Path, intake_id: str, **fields: object) -> None:
    (out / "sessions" / f"intake-{intake_id}.json").write_text(json.dumps({
        "id": intake_id, "requisition_number": intake_id, "procurement_name": "Laptops", "status": "draft",
        "created_at": "2026-12-02T00:00:00", "updated_at": "2026-12-02T00:00:00", **fields}))


def test_the_list_leaves_out_a_record_it_cannot_show_and_logs_its_id_only(
    quiet: TestClient, out: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _stored(out, "PR-1")
    _stored(out, "PR-BAD", procurement_name=S, purpose="Secret purpose")
    with caplog.at_level(logging.WARNING):
        r = quiet.get("/api/intake")
    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()["intakes"]] == ["PR-1"] and r.json()["total"] == 1
    assert "PR-BAD" in caplog.text
    assert "Secret purpose" not in caplog.text and "Laptops" not in caplog.text and "ud800" not in caplog.text


def test_reading_such_a_record_alone_is_a_plain_refusal(quiet: TestClient, out: Path) -> None:
    _stored(out, "PR-BAD", procurement_name=S)
    r = quiet.get("/api/intake/PR-BAD")
    assert 400 <= r.status_code < 500, r.text
    assert isinstance(r.json()["detail"], str)
    # ...and it can still be put right, or removed.
    assert quiet.put("/api/intake/PR-BAD", json={"procurement_name": "Laptops"}).status_code == 200
    assert quiet.get("/api/intake/PR-BAD").status_code == 200
    assert quiet.delete("/api/intake/PR-BAD").status_code == 200


def test_the_package_list_leaves_out_a_record_it_cannot_show_and_logs_its_id_only(
    quiet: TestClient, out: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for package_id, name in (("pkg-PR-1", "Laptops"), ("pkg-PR-BAD", S)):
        folder = out / "packages" / package_id
        folder.mkdir()
        (folder / "package.json").write_text(json.dumps({
            "id": package_id, "intake_id": package_id[4:], "requisition_number": package_id[4:],
            "procurement_name": name, "status": "completed", "documents": [], "created_at": "2026-12-02T00:00:00",
            "validation_warnings": ["Secret warning"]}))
    with caplog.at_level(logging.WARNING):
        r = quiet.get("/api/packages")
    assert r.status_code == 200, r.text
    assert [p["id"] for p in r.json()["packages"]] == ["pkg-PR-1"] and r.json()["total"] == 1
    assert "pkg-PR-BAD" in caplog.text
    assert "Secret warning" not in caplog.text and "Laptops" not in caplog.text and "ud800" not in caplog.text
    # Reading it alone is a plain refusal, and it can still be removed.
    alone = quiet.get("/api/packages/pkg-PR-BAD")
    assert 400 <= alone.status_code < 500 and isinstance(alone.json()["detail"], str)
    assert quiet.delete("/api/packages/pkg-PR-BAD").status_code == 200


def test_the_quote_list_leaves_out_a_record_it_cannot_show_and_logs_its_id_only(
    quiet: TestClient, made: dict[str, str], out: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (out / "quote-analysis" / "0000bad0.json").write_text(json.dumps({
        "quote_id": "0000bad0", "status": "completed", "intake_id": "PR-1", "filename": "q.pdf",
        "extracted_data": {"vendor_name": S, "quote_number": "Secret number"}}))
    with caplog.at_level(logging.WARNING):
        r = quiet.get("/api/quotes", params={"intake_id": "PR-1"})
    assert r.status_code == 200, r.text
    assert [q["quote_id"] for q in r.json()["quotes"]] == [made["quote"]] and r.json()["total"] == 1
    assert "0000bad0" in caplog.text
    assert "Secret number" not in caplog.text and "ud800" not in caplog.text
    alone = quiet.get("/api/quotes/0000bad0")
    assert 400 <= alone.status_code < 500 and isinstance(alone.json()["detail"], str)


# ── the handlers themselves, on an app of their own ─────────────────────────

class _Body(BaseModel):
    count: int


@pytest.fixture
def small() -> TestClient:
    small_app = FastAPI()
    errors.install(small_app)

    @small_app.get("/refused/{status}")
    def refused(status: int) -> None:
        raise HTTPException(status_code=status, detail=f"Not found: {S}")

    @small_app.get("/plain/{status}")
    def plain(status: int) -> None:
        raise HTTPException(status_code=status, detail="Not found: PR-1")

    @small_app.get("/answer")
    def answer() -> dict:
        return {"name": S}

    @small_app.post("/body")
    def body(body: _Body) -> dict:
        return {}

    @small_app.get("/encode")
    def encode() -> None:
        S.encode()

    @small_app.get("/named/{name}")
    def named(name: str) -> dict:
        return {"name": S}

    @small_app.get("/fault/{kind}")
    def fault(kind: str) -> None:
        """A mistake in the program, not text that cannot be written down."""
        if kind == "codec":
            "Secret caf\u00e9".encode("ascii")
        raise PydanticSerializationError("Unable to serialize unknown type: <class 'Secret'>")

    return TestClient(small_app, raise_server_exceptions=False)


def test_a_refusal_that_cannot_be_written_down_keeps_its_status(small: TestClient) -> None:
    for status in (404, 409, 422):
        r = small.get(f"/refused/{status}")
        assert r.status_code == status and isinstance(r.json()["detail"], str) and "ud800" not in r.text
        assert small.get(f"/plain/{status}").json() == {"detail": "Not found: PR-1"}      # others are untouched


def test_an_answer_that_cannot_be_written_down_is_a_plain_refusal(small: TestClient) -> None:
    for url in ("/answer", "/encode"):
        r = small.get(url)
        assert 400 <= r.status_code < 500, r.text
        assert isinstance(r.json()["detail"], str)


def test_such_an_answer_is_logged_by_its_kind_and_route_only(small: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    for url, kind, route in (("/named/secret-name", "PydanticSerializationError", "/named/{name}"),
                             ("/encode", "UnicodeEncodeError", "/encode")):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="app.errors"):
            assert small.get(url).status_code == 422
        said = [r.getMessage() for r in caplog.records if r.name == "app.errors"]
        assert len(said) == 1 and kind in said[0] and f"GET {route}" in said[0], said
        assert "secret-name" not in caplog.text and "ud800" not in caplog.text and "surrogate" not in caplog.text


@pytest.mark.parametrize(("kind", "error"), [("codec", "UnicodeEncodeError"), ("type", "PydanticSerializationError")])
def test_a_fault_of_the_same_kind_that_is_not_such_text_is_a_server_error_and_is_logged(
    small: TestClient, caplog: pytest.LogCaptureFixture, kind: str, error: str
) -> None:
    """Only text that cannot be written down is the sender's to put right: anything else is not answered 422."""
    with caplog.at_level(logging.WARNING, logger="app.errors"):
        r = small.get(f"/fault/{kind}")
    assert r.status_code == 500 and r.json() == {"detail": "Internal Server Error"}
    said = [r for r in caplog.records if r.name == "app.errors"]
    assert len(said) == 1 and said[0].levelno == logging.ERROR
    assert error in said[0].getMessage() and "GET /fault/{kind}" in said[0].getMessage()
    assert "Secret" not in caplog.text and "codec" not in caplog.text


def test_a_validation_refusal_never_fails_on_what_it_would_repeat(small: TestClient) -> None:
    r = _send(small, "POST", "/body", {"count": S})
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"] == ["body", "count"] and "ud800" not in r.text
    usual = small.post("/body", json={"count": "x"})
    assert usual.status_code == 422 and usual.json()["detail"][0]["input"] == "x"         # others are untouched


# ── P5: an id that fails the rules for an id is not repeated ────────────────

@pytest.mark.parametrize("signed_in", [False, True])
def test_an_id_that_is_refused_is_not_repeated_in_the_answer(
    quiet: TestClient, made: dict[str, str], monkeypatch: pytest.MonkeyPatch, signed_in: bool
) -> None:
    who = {}
    if signed_in:
        s = get_settings()
        monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
        monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])
        who = {"X-User": "admin@noaa.gov"}
    bad_quote = "not a quote id!"
    answers = [
        quiet.get(f"/api/intake/{LONG}", headers=who),
        quiet.put(f"/api/intake/{LONG}", json={"purpose": "x"}, headers=who),
        quiet.delete(f"/api/intake/{LONG}", headers=who),
        quiet.get(f"/api/intake/{LONG}/sourcing", headers=who),
        quiet.get(f"/api/estimates/{LONG}", headers=who),
        quiet.post(f"/api/estimates/{LONG}/seed", json={}, headers=who),
        quiet.get(f"/api/packages/{LONG}", headers=who),
        quiet.delete(f"/api/packages/{LONG}", headers=who),
        quiet.get(f"/api/packages/{LONG}/download", headers=who),
        quiet.post("/api/packages/generate", json={"intake_id": LONG}, headers=who),
        quiet.post("/api/packages/generate", json={"intake_id": "a\x00b" + "Z" * 40}, headers=who),
        quiet.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")},
                   data={"intake_id": LONG}, headers=who),
    ]
    for r in answers:
        assert r.status_code == 404, r.text
        assert "AAAA" not in r.text and "ZZZZ" not in r.text
    answers = [
        quiet.get(f"/api/quotes/{bad_quote}", headers=who),
        quiet.put(f"/api/quotes/{bad_quote}", json={"vendor_name": "x"}, headers=who),
        quiet.put("/api/intake/PR-1", json={"quote_id": bad_quote}, headers=who),
        quiet.post("/api/estimates/PR-1/seed", json={"quote_id": bad_quote, "replace": True}, headers=who),
    ]
    for r in answers:
        assert r.status_code == 404, r.text
        assert "not a quote" not in r.text
    # An id that could be one, and names nothing, is still named: the person typed it.
    assert quiet.get("/api/intake/PR-0", headers=who).json() == {"detail": "Intake session not found: PR-0"}
    assert quiet.get("/api/quotes/0000zzzz", headers=who).json() == {"detail": "Quote not found: 0000zzzz"}
