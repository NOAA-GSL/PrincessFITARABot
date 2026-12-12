"""An intake, an estimate or a quote is "not there" only when the filesystem says that nothing is under its name.

``Path.exists()`` and ``os.path.lexists()`` answer False to every error
from Python 3.13 on, and raise some of them before: a file on a disk or a
network share that answered with an error was "not found" on one Python and
a server error on the other. Here every such look is one that tells the
two apart, the same on both: nothing under the name is "not found", an
error is HTTP 503 in a request, with nothing written and nothing removed.
Outside a request (the stores, the two runners) a look that failed is
never taken as "nothing there": the store is asked itself, under its lock.

Faults as in ``tests.faults``; intakes and packages made as in
``test_generation_belongs_to_its_request``, with its stand-in form filler.
"""
import inspect
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import identity
from app.api.routes import intake as intake_route
from app.config import get_settings
from app.estimates import store as estimate_store
from app.models.estimate import Estimate
from app.preparation import runner as preparation_runner
from app.preparation import store as preparation_store
from app.preparation.models import Preparation
from app.research import runner as research_runner
from app.sourcing import service as sourcing_service
from app.sourcing import store as sourcing_store
from tests import faults
from tests.test_api.test_generation_belongs_to_its_request import (
    ADMIN,
    ANN,
    TOKEN,
    _service_intake,
    out,  # noqa: F401 - the fixture every test here runs under
)

REF = "PROC-1"
CANNOT_READ = {"detail": identity.CANNOT_READ}


def _intake_file(out: Path) -> Path:  # noqa: F811
    return out / "sessions" / f"intake-{REF}.json"


def _estimate_file(out: Path) -> Path:  # noqa: F811
    return out / "estimates" / f"estimate-{REF}.json"


def _everything(out: Path) -> dict[str, bytes | None]:  # noqa: F811
    """Every file and folder under the output and upload folders (a folder holds None), lock files left out."""
    paths = [p for base in (out, out.parent / "uploads") for p in base.rglob("*") if p.suffix != ".lock"]
    return {str(p): (p.read_bytes() if p.is_file() else None) for p in paths}


# ── the wizard's intake ──────────────────────────────────────────────────────

READS_AND_WRITES = [
    ("get", f"/api/intake/{REF}", None),
    ("put", f"/api/intake/{REF}", {"procurement_name": "Other laptops"}),
    ("get", f"/api/intake/{REF}/checklist", None),
    ("patch", f"/api/intake/{REF}/checklist/market_research", {"provided": True, "note": "sent"}),
]


@pytest.mark.parametrize(("who", "call"), [(ANN, "stat"), (ADMIN, "stat"), (ADMIN, "open")])
@pytest.mark.parametrize(("method", "address", "body"), READS_AND_WRITES)
def test_an_intake_that_cannot_be_looked_at_is_an_error_not_an_intake_that_is_not_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    who: dict, call: str, method: str, address: str, body: dict | None,
) -> None:
    """It was "not found" on Python 3.13 and later, and a server error before."""
    _service_intake(client, REF)
    before = _everything(out)
    fault = faults.fail(monkeypatch, call, lambda p: p == _intake_file(out))
    answer = client.request(method, address, headers=who, json=body)
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls >= 1
    assert _everything(out) == before


def test_an_intake_that_is_not_there_is_still_not_found(client: TestClient, out: Path) -> None:  # noqa: F811
    for method, address, body in READS_AND_WRITES:
        answer = client.request(method, address, headers=ADMIN, json=body)
        assert answer.status_code == 404 and answer.json() == {"detail": f"Intake session not found: {REF}"}
    assert client.delete(f"/api/intake/{REF}", headers=ADMIN).status_code == 404


def test_an_intake_that_went_between_the_look_and_the_reading_is_not_found(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _service_intake(client, REF)
    faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out), error=lambda: FileNotFoundError(2, "gone"))
    with pytest.raises(intake_route.HTTPException) as refused:
        intake_route.load_intake(REF, out / "sessions")
    assert refused.value.status_code == 404


def test_the_workflow_app_s_update_of_an_intake_that_cannot_be_looked_at_is_an_error(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Its owner was read a moment before; the look that followed said "not found" or failed the server."""
    _service_intake(client, REF)
    before = _everything(out)
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _intake_file(out))
    answer = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": REF, "owner_email": "ann@noaa.gov", "procurement_name": "Laptops",
        "purchase_path": "over_micropurchase"})
    fault.over()
    assert answer.status_code == 503 and fault.calls == 1
    assert _everything(out) == before


def _prepared(client: TestClient, out: Path) -> None:  # noqa: F811
    """An intake with an estimate and a preparation of its own."""
    _service_intake(client, REF)
    preparation_store.mutate(out, REF, lambda _: Preparation(
        intake_id=REF, run_id="run-1", status="ready", started_at="2026-12-10T00:00:00+00:00"))


def test_an_intake_that_cannot_be_looked_at_is_not_removed_and_nothing_of_it_goes(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _prepared(client, out)
    before = _everything(out)
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _intake_file(out))
    answer = client.delete(f"/api/intake/{REF}", headers=ANN)
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls == 1
    assert _everything(out) == before
    assert preparation_store.load(out, REF) is not None and estimate_store.exists(out, REF)
    assert client.delete(f"/api/intake/{REF}", headers=ANN).status_code == 200
    assert not _intake_file(out).exists() and preparation_store.load(out, REF) is None


def test_removing_an_intake_is_a_plain_function() -> None:
    """It waits for the preparation's lock, which must not be done on the event loop."""
    assert not inspect.iscoroutinefunction(intake_route.delete_intake)


def test_starting_an_intake_is_a_plain_function() -> None:
    """Starting one over waits for the locks of its preparation, its estimate and its sourcing checks."""
    assert not inspect.iscoroutinefunction(intake_route.create_intake)


@pytest.mark.parametrize("who", [ANN, ADMIN])
def test_an_intake_is_not_started_over_a_name_that_cannot_be_looked_at(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch, who: dict  # noqa: F811
) -> None:
    """Taken for new, the number was held to the rules for a new one; taken for free, it was written over."""
    _prepared(client, out)
    before = _everything(out)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == _intake_file(out))
    answer = client.post("/api/intake", headers=who, json={"requisition_number": REF, "procurement_name": "Mice"})
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls == 1
    assert _everything(out) == before and preparation_store.load(out, REF) is not None


def test_a_file_nobody_can_read_is_not_free_while_its_name_cannot_be_looked_at(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The second look of the same request: the first said the name is taken, the record held nothing."""
    _intake_file(out).parent.mkdir(parents=True, exist_ok=True)
    _intake_file(out).write_text("not a record")
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == _intake_file(out), armed=False)
    real = identity.intake_record

    def read_and_then_the_disk_fails(intake_id: str, settings: object) -> dict | None:
        fault.armed = True
        return real(intake_id, settings)

    monkeypatch.setattr(identity, "intake_record", read_and_then_the_disk_fails)
    answer = client.post("/api/intake", headers=ANN, json={"requisition_number": REF, "procurement_name": "Mice"})
    fault.over()
    assert answer.status_code == 503 and fault.calls == 1
    assert _intake_file(out).read_text() == "not a record"


# ── the sourcing checks of an intake ─────────────────────────────────────────

@pytest.mark.parametrize(("method", "address", "body"), [
    ("get", f"/api/intake/{REF}/sourcing", None),
    ("post", f"/api/intake/{REF}/sourcing/run", {"force": True}),
    ("put", f"/api/intake/{REF}/sourcing/entry-1/sam/decision", {"kind": "noted"}),
    ("delete", f"/api/intake/{REF}/sourcing/entry-1/sam/decision", None),
    ("post", f"/api/intake/{REF}/sourcing/suggest-fields", None),
])
def test_the_sourcing_of_an_intake_that_cannot_be_read_is_an_error_not_an_intake_that_is_not_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    method: str, address: str, body: dict | None,
) -> None:
    """An administrator, and anyone with sign-in off, was told "not found": every error read as no intake."""
    _service_intake(client, REF)
    before = _everything(out)
    fault = faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out))
    answer = client.request(method, address, headers=ADMIN, json=body)
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls == 1
    assert _everything(out) == before
    missing = client.request(method, address.replace(REF, "PROC-2"), headers=ADMIN, json=body)
    assert (missing.status_code, missing.json()) == (404, {"detail": "Intake session not found: PROC-2"})


def test_the_intake_sourcing_works_from_is_none_only_when_there_is_no_such_file_or_no_record_in_it(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    assert sourcing_service.read_intake(out, REF) is None
    _intake_file(out).parent.mkdir(parents=True, exist_ok=True)
    for stored in ("not a record", "[1, 2]"):
        _intake_file(out).write_text(stored)
        assert sourcing_service.read_intake(out, REF) is None
    _intake_file(out).write_bytes(b"\xff\xfe not text")
    assert sourcing_service.read_intake(out, REF) is None
    _intake_file(out).write_text('{"id": "PROC-1"}')
    assert sourcing_service.read_intake(out, REF) == {"id": REF}
    faults.fail(monkeypatch, "open", lambda p: p == _intake_file(out))
    with pytest.raises(OSError, match="Input/output error"):
        sourcing_service.read_intake(out, REF)


# ── the estimate ─────────────────────────────────────────────────────────────

def test_no_estimate_is_started_for_an_intake_that_cannot_be_looked_at(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    made = client.post("/api/service/intakes", headers=TOKEN, json={
        "external_ref": REF, "owner_email": "ann@noaa.gov", "procurement_name": "Laptops"})
    assert made.status_code == 200
    before = _everything(out)
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _intake_file(out))
    answer = client.post(f"/api/estimates/{REF}/seed", json={}, headers=ANN)
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls == 1
    assert _everything(out) == before and not estimate_store.exists(out, REF)
    assert client.post(f"/api/estimates/{REF}/seed", json={}, headers=ADMIN).status_code == 200
    assert client.post("/api/estimates/PROC-2/seed", json={}, headers=ADMIN).status_code == 404


def test_an_estimate_that_cannot_be_looked_at_is_an_error_not_an_intake_without_one(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    _service_intake(client, REF)
    before = _everything(out)
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "agent")
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _estimate_file(out))
    added = client.post(f"/api/estimates/{REF}/lines", json={"description": "Mouse", "quantity": 1}, headers=ANN)
    research = client.post(f"/api/estimates/{REF}/research", json={}, headers=ANN)
    fault.over()
    assert (added.status_code, added.json()) == (503, CANNOT_READ)
    assert (research.status_code, research.json()) == (503, CANNOT_READ)
    assert fault.calls == 2 and _everything(out) == before


def test_whether_an_estimate_is_stored_is_no_only_when_the_filesystem_says_so(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    assert not estimate_store.exists(out, REF) and not estimate_store.may_exist(out, REF)
    _estimate_file(out).write_text("{}")
    assert estimate_store.exists(out, REF) and estimate_store.may_exist(out, REF)
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _estimate_file(out))
    with pytest.raises(OSError, match="Input/output error"):
        estimate_store.exists(out, REF)
    assert estimate_store.may_exist(out, REF)          # not known: never "none"
    assert fault.calls == 2


# ── the three stores: nothing is skipped on the word of a look that failed ───

def _stored(out: Path, kind: str) -> tuple[Path, object]:  # noqa: F811
    folder, name, store = {
        "preparation": ("preparations", "prep", preparation_store),
        "estimate": ("estimates", "estimate", estimate_store),
        "sourcing": ("sourcing", "sourcing", sourcing_store),
    }[kind]
    path = out / folder / f"{name}-{REF}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    path.with_suffix(".lock").write_text("")
    return path, store


@pytest.mark.parametrize("kind", ["preparation", "estimate", "sourcing"])
def test_what_is_stored_for_an_intake_is_removed_though_its_name_could_not_be_looked_at(
    out: Path, monkeypatch: pytest.MonkeyPatch, kind: str  # noqa: F811
) -> None:
    """Both looks failed, and "delete the preparation first" did nothing at all on Python 3.13 and later."""
    path, store = _stored(out, kind)
    fault = faults.fail(monkeypatch, "stat", lambda p: p.parent == path.parent)
    store.delete(out, REF)
    fault.over()
    assert fault.calls >= 1 and not path.exists()


@pytest.mark.parametrize("kind", ["preparation", "estimate", "sourcing"])
def test_removing_what_was_never_stored_still_makes_no_lock_file(out: Path, kind: str) -> None:  # noqa: F811
    path, store = _stored(out, kind)
    path.unlink()
    path.with_suffix(".lock").unlink()
    store.delete(out, REF)
    assert list(path.parent.iterdir()) == []


def test_a_preparation_whose_name_cannot_be_looked_at_is_held_not_taken_for_none(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Taken for none, the forms of the run that is current were refused as those of a run that had gone."""
    preparation_store.mutate(out, REF, lambda _: Preparation(
        intake_id=REF, run_id="run-1", status="pending", started_at="2026-12-10T00:00:00+00:00"))
    fault = faults.fail(monkeypatch, "stat", lambda p: p.parent == out / "preparations")
    with preparation_store.held(out, REF) as current:
        assert current is not None and current.run_id == "run-1"
    assert preparation_store.if_current(out, REF, "run-1", lambda: "done") == "done"
    assert fault.calls >= 2


# ── the two runners ──────────────────────────────────────────────────────────

def _an_estimate(out: Path, **line: object) -> None:  # noqa: F811
    estimate_store.mutate(out, REF, lambda _: Estimate.model_validate({
        "intake_id": REF, "created_at": "2026-12-10T00:00:00+00:00", "updated_at": "2026-12-10T00:00:00+00:00",
        "lines": [{"id": "line-1", "description": "Laptop", "quantity": 1, **line}]}))


def test_research_writes_what_it_found_though_the_estimate_could_not_be_looked_at(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Taken for gone, the finding was dropped without a word and the line left running."""
    _an_estimate(out)
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _estimate_file(out))

    def note(current: Estimate | None) -> Estimate:
        assert current is not None
        current.lines[0].research_note = "written"
        return current

    research_runner._write(out, REF, note)
    fault.over()
    assert fault.calls == 1 and estimate_store.load(out, REF).lines[0].research_note == "written"


def test_research_still_writes_nothing_and_makes_no_lock_file_for_an_estimate_that_has_gone(out: Path) -> None:  # noqa: F811
    research_runner._write(out, REF, lambda current: pytest.fail("there is no estimate to change"))
    assert not (out / "estimates" / f"estimate-{REF}.lock").exists()


def test_a_preparation_settles_its_research_though_the_estimate_could_not_be_looked_at(
    out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Taken for gone, the run went on with no lines, and the line it had marked stayed running."""
    _an_estimate(out, research_status="running", research_run_id="research-1")
    fault = faults.fail(monkeypatch, "stat", lambda p: p == _estimate_file(out))
    lines = preparation_runner._settle_research(out, REF, "research-1")
    fault.over()
    assert fault.calls == 1 and [line.research_status for line in lines] == ["failed"]
    assert estimate_store.load(out, REF).lines[0].research_status == "failed"


# ── quotes ───────────────────────────────────────────────────────────────────

def _a_quote(client: TestClient, out: Path, who: dict = ANN) -> Path:  # noqa: F811
    sent = client.post("/api/quotes/upload", headers=who,
                       files={"file": ("quote.pdf", io.BytesIO(b"%PDF-1.4 a quote"), "application/pdf")})
    assert sent.status_code == 200, sent.text
    return out / "quote-analysis" / f"{sent.json()['id']}.json"


EXTRACTED = {"vendor_name": "Acme Inc", "line_items": []}


@pytest.mark.parametrize(("who", "call"), [(ANN, "stat"), (ADMIN, "stat"), (ADMIN, "open")])
@pytest.mark.parametrize(("method", "address", "body"), [
    ("get", "/api/quotes/{id}", None),
    ("put", "/api/quotes/{id}", EXTRACTED),
    ("post", "/api/quotes/{id}/analyze", None),
])
def test_a_quote_that_cannot_be_looked_at_is_an_error_not_a_quote_that_is_not_there(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    who: dict, call: str, method: str, address: str, body: dict | None,
) -> None:
    record = _a_quote(client, out)
    before = _everything(out)
    fault = faults.fail(monkeypatch, call, lambda p: p == record)
    answer = client.request(method, address.format(id=record.stem), headers=who, json=body)
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls >= 1
    assert _everything(out) == before


def test_a_quote_that_is_not_there_is_still_not_found(client: TestClient, out: Path) -> None:  # noqa: F811
    for method, address, body in (("get", "/api/quotes/abc", None), ("put", "/api/quotes/abc", EXTRACTED),
                                  ("post", "/api/quotes/abc/analyze", None)):
        answer = client.request(method, address, headers=ADMIN, json=body)
        assert (answer.status_code, answer.json()) == (404, {"detail": "Quote not found: abc"})


def test_a_new_quote_takes_no_name_that_cannot_be_looked_at(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Taken for free, the name was claimed whatever stood under it. Nothing is left of the upload."""
    for folder in (out / "quote-analysis", out.parent / "uploads" / "quotes"):
        folder.mkdir(parents=True, exist_ok=True)
    before = _everything(out)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p.parent == out / "quote-analysis")
    answer = client.post("/api/quotes/upload", headers=ANN,
                         files={"file": ("quote.pdf", io.BytesIO(b"%PDF-1.4 a quote"), "application/pdf")})
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls == 1
    assert _everything(out) == before


def test_a_quote_for_one_of_the_workflow_app_s_numbers_is_not_refused_on_a_look_that_failed(
    client: TestClient, out: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """The intake is there. Taken for not there, the number was said to be reserved for the workflow app."""
    monkeypatch.setattr(get_settings(), "SERVICE_REFERENCE_PREFIX", "PROC-")
    _service_intake(client, REF)
    before = _everything(out)
    fault = faults.fail(monkeypatch, "lstat", lambda p: p == _intake_file(out))
    answer = client.post("/api/quotes/upload", headers=ADMIN, data={"intake_id": REF},
                         files={"file": ("quote.pdf", io.BytesIO(b"%PDF-1.4 a quote"), "application/pdf")})
    fault.over()
    assert (answer.status_code, answer.json()) == (503, CANNOT_READ) and fault.calls == 1
    assert _everything(out) == before
