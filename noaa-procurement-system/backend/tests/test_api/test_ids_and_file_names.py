"""Ids and names that become file names: what is refused, and what an existing record may still be called.

An id that could never be a file name answers as a record that is not there,
never as a server error. A new requisition number is held to more than an
existing one, so that records made before the rules can still be opened.

Everything here happens inside pytest's temporary directory: the ``out``
fixture checks where OUTPUT_DIR and UPLOAD_DIR point before any test sends anything.
"""
import io
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import identity
from app.config import get_settings
from app.main import app

BOB = {"X-User": "bob@noaa.gov"}
PDF = b"%PDF-1.4 a quote"
LONG = "A" * 300


@pytest.fixture(autouse=True)
def out(example_defaults: Path, temp_output_dir: Path, tmp_path: Path) -> Path:
    s = get_settings()
    base = Path(s.OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    assert tmp_path.resolve() in Path(s.UPLOAD_DIR).resolve().parents, "not a pytest temp dir"
    return temp_output_dir


@pytest.fixture
def quiet() -> TestClient:
    """A client that turns an unhandled error into the 500 a browser would get."""
    return TestClient(app, raise_server_exceptions=False)


def _upload(client: TestClient, name: str, **kwargs: object):
    return client.post("/api/quotes/upload", files={"file": (name, io.BytesIO(PDF), "application/pdf")}, **kwargs)


def _files(tmp_path: Path) -> set[str]:
    return {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()}


# ── N8: a record whose id holds a backslash, made before backslashes were refused ──

def _legacy(out: Path, intake_id: str = "A\\B") -> Path:
    (out / "sessions" / f"intake-{intake_id}.json").write_text(json.dumps({
        "id": intake_id, "requisition_number": intake_id, "procurement_name": "Laptops", "status": "draft",
        "created_at": "2026-12-02T00:00:00", "updated_at": "2026-12-02T00:00:00"}))
    pkg = out / "packages" / f"pkg-{intake_id}"
    pkg.mkdir()
    (pkg / f"pkg-{intake_id}.zip").write_bytes(b"PK legacy")
    (pkg / "doc.pdf").write_bytes(PDF)
    (pkg / "package.json").write_text(json.dumps({
        "id": f"pkg-{intake_id}", "intake_id": intake_id, "requisition_number": intake_id,
        "procurement_name": "Laptops", "status": "completed", "documents": [],
        "created_at": "2026-12-01T00:00:00"}))
    return pkg


def test_with_sign_in_off_a_record_with_a_backslash_in_its_id_still_opens(client: TestClient, out: Path) -> None:
    pkg = _legacy(out)
    assert client.get("/api/intake/A%5CB").json()["id"] == "A\\B"
    assert client.put("/api/intake/A%5CB", json={"purpose": "x"}).status_code == 200
    assert client.get("/api/packages/pkg-A%5CB").json()["id"] == "pkg-A\\B"
    assert [p["id"] for p in client.get("/api/packages").json()["packages"]] == ["pkg-A\\B"]
    got = client.get("/api/packages/pkg-A%5CB/download")
    assert got.status_code == 200 and got.content == b"PK legacy"
    assert client.get("/api/files/packages/pkg-A%5CB/doc.pdf").content == PDF
    assert pkg.is_dir()


def test_with_sign_in_off_a_record_with_a_backslash_in_its_id_can_be_generated_again(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.packages.generate_package_documents", lambda *a, **k: None)
    pkg = _legacy(out)
    assert client.post("/api/estimates/A%5CB/seed", json={}).status_code == 200
    line = client.post("/api/estimates/A%5CB/lines", json={"description": "Laptop", "quantity": 2}).json()
    source = {"source_type": "gsa_advantage", "name": "GSA Advantage", "unit_price": 6100.0,
              "reference": "https://www.gsaadvantage.gov/item/123", "as_of_date": "2026-09-30"}
    line_id = line["lines"][0]["id"]
    assert client.post(f"/api/estimates/A%5CB/lines/{line_id}/sources", json=source).status_code == 200
    r = client.post("/api/packages/generate", json={"intake_id": "A\\B", "convert_to_pdf": False})
    assert r.status_code == 200 and r.json()["id"] == "pkg-A\\B" and r.json()["status"] == "generating"
    # The package that was there stays the package until the new one has been made.
    assert json.loads((pkg / "package.json").read_text())["status"] == "completed"
    assert json.loads((pkg / ".pending.json").read_text())["intake_id"] == "A\\B"
    assert client.get("/api/packages/pkg-A%5CB").json()["regenerating"] is True


def test_with_sign_in_off_a_record_with_a_backslash_in_its_id_can_be_deleted(client: TestClient, out: Path) -> None:
    pkg = _legacy(out)
    assert client.delete("/api/packages/pkg-A%5CB").status_code == 200
    assert not pkg.exists() and not (out / "sessions" / "intake-A\\B.json").exists()
    _legacy(out, "C\\D")
    assert client.delete("/api/intake/C%5CD").status_code == 200


def test_an_existing_intake_with_a_backslash_can_be_started_over_but_a_new_one_cannot_be_made(
    client: TestClient, out: Path
) -> None:
    _legacy(out)
    again = client.post("/api/intake", json={"requisition_number": "A\\B", "procurement_name": "Mice"})
    assert again.status_code == 200 and again.json()["id"] == "A\\B"
    new = client.post("/api/intake", json={"requisition_number": "X\\Y", "procurement_name": "Mice"})
    assert new.status_code == 422
    assert not (out / "sessions" / "intake-X\\Y.json").exists()


# ── N9: quote ids ───────────────────────────────────────────────────────────

def test_a_new_quote_id_is_a_whole_uuid(client: TestClient, out: Path) -> None:
    quote_id = _upload(client, "q.pdf").json()["id"]
    assert len(quote_id) == 32 and int(quote_id, 16) >= 0
    assert identity.quote_id_ok(quote_id)
    assert client.get(f"/api/quotes/{quote_id}").status_code == 200


def test_a_quote_with_one_of_the_earlier_short_ids_still_opens(client: TestClient, out: Path) -> None:
    (out / "quote-analysis" / "abcd1234.json").write_text(json.dumps({
        "quote_id": "abcd1234", "status": "uploaded", "intake_id": None, "filename": "q.pdf", "file_size": 3,
        "uploaded_at": "2026-12-01T00:00:00"}))
    assert client.get("/api/quotes/abcd1234").json()["quote_id"] == "abcd1234"
    assert client.put("/api/quotes/abcd1234", json={"vendor_name": "Acme"}).status_code == 200


@pytest.mark.parametrize("taken", ["the record", "the upload"])
def test_an_upload_never_overwrites_a_quote_that_is_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, taken: str
) -> None:
    first, second = uuid.UUID(int=1), uuid.UUID(int=2)
    record = out / "quote-analysis" / f"{first.hex}.json"
    upload = Path(get_settings().UPLOAD_DIR) / "quotes" / f"{first.hex}-q.pdf"
    upload.parent.mkdir(parents=True, exist_ok=True)
    theirs = record if taken == "the record" else upload
    theirs.write_bytes(b"someone's own")
    ids = iter([first, second])
    monkeypatch.setattr("app.api.routes.quotes.uuid.uuid4", lambda: next(ids))

    r = _upload(client, "q.pdf")
    assert r.status_code == 200 and r.json()["id"] == second.hex
    assert theirs.read_bytes() == b"someone's own"
    # Nothing of the attempt under the first id is left beside what was there.
    other = upload if taken == "the record" else record
    assert not other.exists()
    assert Path(r.json()["upload_path"]).read_bytes() == PDF


# ── N10: the uploaded file's name ───────────────────────────────────────────

@pytest.mark.parametrize(("sent", "kept"), [
    ("../../evil.pdf", "evil.pdf"), ("/abs/evil.pdf", "evil.pdf"), ("a/b.pdf", "b.pdf"),
    ("C:\\Users\\ann\\quote.pdf", "quote.pdf"), ("..\\..\\evil.pdf", "evil.pdf"), ("..pdf", "..pdf"),
    ("Quote (final) v2.PDF", "Quote (final) v2.PDF"),
])
def test_only_the_last_part_of_an_uploaded_name_is_used(
    quiet: TestClient, out: Path, tmp_path: Path, sent: str, kept: str
) -> None:
    before = _files(tmp_path)
    r = _upload(quiet, sent)
    assert r.status_code == 200, r.text
    quote_id = r.json()["id"]
    assert r.json()["filename"] == kept
    assert _files(tmp_path) - before == {f"uploads/quotes/{quote_id}-{kept}", f"output/quote-analysis/{quote_id}.json"}
    assert json.loads((out / "quote-analysis" / f"{quote_id}.json").read_text())["filename"] == kept


@pytest.mark.parametrize("sent", ["x.pdf/", "dir/", "a.pdf\\", "/"])
def test_an_uploaded_name_with_no_last_part_is_422(quiet: TestClient, tmp_path: Path, sent: str) -> None:
    before = _files(tmp_path)
    assert _upload(quiet, sent).status_code == 422
    assert _files(tmp_path) == before


@pytest.mark.parametrize("sent", ["\x1b[31m.pdf", "q" * 300 + ".pdf", "é" * 101 + ".pdf"])
def test_an_uploaded_name_that_cannot_be_a_file_name_is_422(quiet: TestClient, tmp_path: Path, sent: str) -> None:
    before = _files(tmp_path)
    assert _upload(quiet, sent).status_code == 422
    assert _files(tmp_path) == before


@pytest.mark.parametrize("sent", ["a\x00b.pdf", "a\nb.pdf", "a\tb.pdf", "a\rb.pdf", "a\x7fb.pdf", "a\ud800.pdf", "",
                                  None, "dir/", "..\\"])
def test_the_name_rule_itself_refuses_what_a_browser_would_have_escaped(sent: str | None) -> None:
    """The test client escapes some control characters in a file name before sending; a raw request need not."""
    from fastapi import HTTPException

    from app.api.routes.quotes import _upload_name

    with pytest.raises(HTTPException) as refused:
        _upload_name(sent)
    assert refused.value.status_code == 422


def test_an_upload_that_is_not_a_pdf_is_still_a_400(quiet: TestClient, tmp_path: Path) -> None:
    before = _files(tmp_path)
    for sent in ("q.txt", "..", "dir/q.txt"):
        r = _upload(quiet, sent)
        assert (r.status_code, r.json()) == (400, {"detail": "Only PDF files are supported"})
    assert _files(tmp_path) == before


# ── N11: ids too long to be a file name, and what a new number may hold ─────

SURROGATE = "a\ud800b"


@pytest.mark.parametrize(("method", "path", "body"), [
    ("GET", "/api/intake/{id}", None), ("PUT", "/api/intake/{id}", {"purpose": "x"}),
    ("DELETE", "/api/intake/{id}", None), ("GET", "/api/intake/{id}/checklist", None),
    ("GET", "/api/intake/{id}/sourcing", None), ("GET", "/api/estimates/{id}", None),
    ("POST", "/api/estimates/{id}/seed", {}), ("POST", "/api/estimates/{id}/lines", {"description": "Mouse"}),
    ("GET", "/api/packages/{id}", None), ("DELETE", "/api/packages/{id}", None),
    ("GET", "/api/packages/{id}/download", None), ("GET", "/api/quotes/{id}", None),
    ("PUT", "/api/quotes/{id}", {"vendor_name": "x"}),
    ("POST", "/api/quotes/{id}/analyze", {"quote_id": "any", "use_llm": False}),
    ("GET", "/api/files/packages/{id}/doc.pdf", None),
])
@pytest.mark.parametrize("signed_in", [False, True])
@pytest.mark.parametrize("bad", [LONG, "a%00b", "é" * 150], ids=["300 characters", "a NUL", "300 bytes"])
def test_an_id_that_cannot_be_a_file_name_is_not_found(
    quiet: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch,
    method: str, path: str, body: dict | None, signed_in: bool, bad: str,
) -> None:
    if signed_in:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    sent = {} if body is None else {"json": body}
    r = quiet.request(method, path.format(id=bad), headers=BOB if signed_in else None, **sent)
    # The file route calls a path it cannot use a bad request; everything else says "not found".
    assert r.status_code == (400 if "/files/" in path and bad == "a%00b" else 404), r.text
    assert list((out / "sessions").iterdir()) == [] and list((out / "packages").iterdir()) == []


@pytest.mark.parametrize("bad", [LONG, "a\x00b", "é" * 150])
def test_an_id_in_a_request_body_that_cannot_be_a_file_name_is_not_a_500(
    quiet: TestClient, out: Path, bad: str
) -> None:
    assert quiet.post("/api/intake", json={"requisition_number": "PR-1", "procurement_name": "x"}).status_code == 200
    payload = json.dumps({"intake_id": bad}).encode()
    r = quiet.post("/api/packages/generate", content=payload, headers={"content-type": "application/json"})
    assert r.status_code in (404, 422)
    payload = json.dumps({"quote_id": bad}).encode()
    r = quiet.put("/api/intake/PR-1", content=payload, headers={"content-type": "application/json"})
    assert r.status_code in (404, 422)
    r = quiet.post("/api/estimates/PR-1/seed", content=payload, headers={"content-type": "application/json"})
    assert r.status_code in (404, 422)
    r = quiet.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")},
                   data={"intake_id": "A" * 300})
    assert r.status_code in (404, 422)
    assert json.loads((out / "sessions" / "intake-PR-1.json").read_text()).get("quote_id") is None


@pytest.mark.parametrize("number", [
    LONG, "A" * 197, "é" * 99, "a\nb", "a\tb", "a\rb", "a\x00b", "a\x1bb", "a\x7fb", "a\x85b", "\n", SURROGATE,
])
@pytest.mark.parametrize("signed_in", [False, True])
def test_a_new_number_that_is_too_long_or_holds_a_control_character_is_422(
    quiet: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, number: str, signed_in: bool
) -> None:
    if signed_in:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    payload = json.dumps({"requisition_number": number, "procurement_name": "x"}).encode()
    r = quiet.post("/api/intake", content=payload, headers={"content-type": "application/json", **BOB})
    assert r.status_code == 422, r.text
    assert list((out / "sessions").iterdir()) == []


def test_the_longest_number_that_is_accepted_works_all_the_way_through(client: TestClient, out: Path) -> None:
    """Its intake, estimate and package names all fit."""
    number = "A" * 196
    assert client.post("/api/intake", json={"requisition_number": number, "procurement_name": "x"}).status_code == 200
    assert client.get(f"/api/intake/{number}").status_code == 200
    assert client.post(f"/api/estimates/{number}/seed", json={}).status_code == 200
    assert client.get(f"/api/packages/pkg-{number}").status_code == 404
    assert identity.plain_name(f"pkg-{number}") and not identity.plain_name(f"pkg-{number}A")


def test_plain_name_takes_a_backslash_only_where_it_is_not_a_separator(monkeypatch: pytest.MonkeyPatch) -> None:
    assert identity.plain_name("a\\b")                      # an ordinary character in a file name here
    monkeypatch.setattr(identity, "_SEPARATORS", identity._separators("\\", "/"))
    assert not identity.plain_name("a\\b") and not identity.plain_name("a/b") and identity.plain_name("ab")
