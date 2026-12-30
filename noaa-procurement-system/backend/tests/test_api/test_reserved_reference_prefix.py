"""SERVICE_REFERENCE_PREFIX: numbers the workflow app hands out are not for the wizard to start.

The workflow app's references run in sequence (PROC-2026-0008), so anyone
signed in could take the next one in advance, and a quote left under it
would keep it blocked. With the setting on, the wizard refuses to start a
NEW intake, or to file a quote, under a number that begins with the prefix.
The service API is not affected, and an intake it made is used in the wizard
as before.
"""
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings

ANN, BOB, ADMIN = {"X-User": "ann@noaa.gov"}, {"X-User": "bob@noaa.gov"}, {"X-User": "admin@noaa.gov"}
SECRET = "s3cret-test-token-0123456789-abcdefgh"
TOKEN = {"X-Service-Token": SECRET}
RESERVED = {"detail": "That number is reserved for purchase requests made in the workflow app."}
PDF = b"%PDF-1.4 a quote"


@pytest.fixture(autouse=True)
def out(monkeypatch: pytest.MonkeyPatch, example_defaults: Path, temp_output_dir: Path, tmp_path: Path) -> Path:
    s = get_settings()
    base = Path(s.OUTPUT_DIR).resolve()
    assert base == temp_output_dir.resolve() and tmp_path.resolve() in base.parents, "not a pytest temp dir"
    assert tmp_path.resolve() in Path(s.UPLOAD_DIR).resolve().parents, "not a pytest temp dir"
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["admin@noaa.gov"])
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    monkeypatch.setattr(s, "SERVICE_REFERENCE_PREFIX", "PROC-")
    return temp_output_dir


def _files(tmp_path: Path) -> set[str]:
    return {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()}


def _start(client: TestClient, number: str, who: dict | None = ANN):
    return client.post("/api/intake", json={"requisition_number": number, "procurement_name": "Laptops"}, headers=who)


def _service(client: TestClient, ref: str, owner: str = "ann@noaa.gov"):
    return client.post("/api/service/intakes", headers=TOKEN,
                       json={"external_ref": ref, "owner_email": owner, "procurement_name": "Laptops"})


def _upload(client: TestClient, intake_id: str, who: dict | None):
    return client.post("/api/quotes/upload", files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")},
                       data={"intake_id": intake_id}, headers=who)


def test_the_setting_is_off_unless_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERVICE_REFERENCE_PREFIX", raising=False)
    assert Settings(_env_file=None).SERVICE_REFERENCE_PREFIX is None


@pytest.mark.parametrize("number", ["PROC-2026-0008", "proc-2026-0008", "Proc-1", "PROC 2026/8", "PROC-"])
@pytest.mark.parametrize("who", [ANN, ADMIN, None], ids=["a person", "an administrator", "sign-in off"])
def test_the_wizard_does_not_start_an_intake_under_a_reserved_number(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, number: str, who: dict | None
) -> None:
    if who is None:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    if number == "PROC 2026/8":
        monkeypatch.setattr(get_settings(), "SERVICE_REFERENCE_PREFIX", "proc-2026")     # compared as the id is made
    before = _files(tmp_path)
    r = _start(client, number, who)
    assert (r.status_code, r.json()) == (422, RESERVED)
    assert _files(tmp_path) == before


@pytest.mark.parametrize("prefix", [None, "", "   "])
def test_without_the_setting_any_number_can_be_started(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, prefix: str | None
) -> None:
    monkeypatch.setattr(get_settings(), "SERVICE_REFERENCE_PREFIX", prefix)
    assert _start(client, "PROC-2026-0008").status_code == 200


def test_other_numbers_are_started_as_before(client: TestClient) -> None:
    for number in ("PR-9", "XPROC-1", "PROC", "PRO-C-1"):
        assert _start(client, number).status_code == 200, number


def test_the_setting_is_read_without_the_space_around_it(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "SERVICE_REFERENCE_PREFIX", " PROC-\n")
    assert _start(client, "PROC-1").status_code == 422
    assert _start(client, "PR-9").status_code == 200


def test_the_service_api_is_not_affected_and_its_intake_is_used_in_the_wizard_as_before(
    client: TestClient, out: Path
) -> None:
    # Someone tried the next number first: nothing of theirs is in the way.
    assert _start(client, "PROC-2026-0008", BOB).status_code == 422
    assert _upload(client, "PROC-2026-0008", ADMIN).status_code == 422
    made = _service(client, "PROC-2026-0008")
    assert made.status_code == 200 and made.json()["created"] is True
    assert _service(client, "PROC-2026-0008").json()["created"] is False
    # Its owner works on it in the wizard: reads, edits, files a quote, starts it over.
    assert client.get("/api/intake/PROC-2026-0008", headers=ANN).status_code == 200
    assert client.put("/api/intake/PROC-2026-0008", json={"purpose": "x"}, headers=ANN).status_code == 200
    quote = _upload(client, "PROC-2026-0008", ANN)
    assert quote.status_code == 200
    linked = client.put("/api/intake/PROC-2026-0008", json={"quote_id": quote.json()["id"]}, headers=ANN)
    assert linked.status_code == 200
    again = _start(client, "PROC-2026-0008", ANN)
    assert again.status_code == 200
    record = json.loads((out / "sessions" / "intake-PROC-2026-0008.json").read_text())
    assert record["source"] == "service" and record["owner_email"] == "ann@noaa.gov"
    # Anyone else is told what they would be told if nobody had it yet.
    r = _start(client, "PROC-2026-0008", BOB)
    assert (r.status_code, r.json()) == (422, RESERVED)


def test_a_reserved_number_answers_the_same_whether_or_not_it_is_in_use(client: TestClient, out: Path) -> None:
    """Otherwise the answer would tell which of the workflow app's requests exist."""
    assert _service(client, "PROC-2026-0008").status_code == 200
    (out / "sessions" / "intake-PROC-2026-0010.json").write_text("{not a record")
    before = _files(out)
    free = _start(client, "PROC-2026-0009", BOB)
    for number in ("PROC-2026-0008", "proc-2026-0008", "PROC-2026-0010"):
        taken = _start(client, number, BOB)
        assert (taken.status_code, taken.json()) == (free.status_code, free.json()) == (422, RESERVED), number
    assert _files(out) == before
    # Its owner and an administrator start it over as before; it stays its owner's and the workflow app's.
    for who in (ANN, ADMIN):
        assert _start(client, "PROC-2026-0008", who).status_code == 200
        record = json.loads((out / "sessions" / "intake-PROC-2026-0008.json").read_text())
        assert record["source"] == "service" and record["owner_email"] == "ann@noaa.gov"
    # A number that is not reserved still says that it is in use.
    assert _start(client, "PR-9", ANN).status_code == 200
    assert _start(client, "PR-9", BOB).status_code == 409


def test_an_owner_who_deletes_a_reserved_intake_in_the_wizard_cannot_start_it_again_there(client: TestClient) -> None:
    """Only the workflow app starts its numbers. It can: nothing of the deleted intake is in its way."""
    assert _service(client, "PROC-2026-0008").status_code == 200
    assert client.delete("/api/intake/PROC-2026-0008", headers=ANN).status_code == 200
    r = _start(client, "PROC-2026-0008", ANN)
    assert (r.status_code, r.json()) == (422, RESERVED)
    again = _service(client, "PROC-2026-0008")
    assert again.status_code == 200 and again.json()["created"] is True


@pytest.mark.parametrize("who", [ADMIN, None], ids=["an administrator", "sign-in off"])
def test_a_quote_is_not_filed_under_a_reserved_number_that_has_no_intake(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, who: dict | None
) -> None:
    if who is None:
        monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", None)
    before = _files(tmp_path)
    for number in ("PROC-2026-0009", "proc-2026-0009"):
        r = _upload(client, number, who)
        assert (r.status_code, r.json()) == (422, RESERVED)
    assert _files(tmp_path) == before
    # ...so nothing is left under it to stop the workflow app.
    assert _service(client, "PROC-2026-0009", "bob@noaa.gov").status_code == 200
    # A number that is not reserved takes a quote without an intake, as before.
    assert _upload(client, "PR-77", who).status_code == 200


def test_a_person_learns_nothing_new_from_filing_a_quote_under_a_reserved_number(client: TestClient) -> None:
    """Someone else's intake and no intake answer the same, as for any other number."""
    assert _service(client, "PROC-2026-0008").status_code == 200
    theirs, missing = _upload(client, "PROC-2026-0008", BOB), _upload(client, "PROC-2026-0009", BOB)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json()["detail"].replace("0008", "0009") == missing.json()["detail"]
