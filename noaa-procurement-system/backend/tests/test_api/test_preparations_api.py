"""The workflow app's two calls for "Prepare this purchase": ask for a preparation, read it. Key for key.

The request is the one the workflow app sends (its app/bot_client.py) and
the answers are read as it reads them (its app/preparation.py).
"""
import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import identity
from app.api.routes import intake as intake_route
from app.api.routes import packages as packages_route
from app.api.routes import preparations
from app.config import get_settings
from app.main import app
from app.preparation import runner, store
from app.preparation.models import NO_SEARCH, STOPPED, TIMED_OUT, Brief, Preparation
from app.sourcing import sam
from tests.conftest import FakeAgentProvider, FillerSpy, grounded_reply
from tests.test_preparation.test_runner import (
    CARD_FORMS,
    CARD_FORMS_IT,
    NOT_IT,
    READ,
    HeldForms,
    answer_everything,
    mandatory_replies,
)
from tests.test_sourcing.test_sam_representation import KEY as SAM_KEY
from tests.test_sourcing.test_sam_representation import answers as sam_far
from tests.test_sourcing.test_sam_representation import record as sam_record

# Long enough to count: a token setting under 32 characters switches the API off.
SECRET = "s3cret-test-token-0123456789-abcdefgh"
TOKEN = {"X-Service-Token": SECRET}
REF = "PROC-2026-0007"
URL = "/api/service/preparations"
# As the workflow app sends it: the amount a number, the IT answer null while nobody has settled it.
BODY = {
    "external_ref": REF, "owner_email": "Pat.Lee@noaa.gov",
    "what": "A label printer for the mail room", "why": "The old one failed.",
    "estimated_cost": 420.0, "purchase_path": "micropurchase",
    "return_url": "https://workflow.example.gov/procurement/7",
    "prohibited_items": ["Food or bottled water", "Entertainment, gifts or awards"],
    "extra_approvals": [{"key": "training", "label": "Training course"},
                        {"key": "atypical", "label": "Atypical expense (treadmill desk and the like)"}],
    "is_it_purchase": None,
}
# What the workflow app sends first, before each preparation: POST /api/service/intakes.
INTAKE = {"external_ref": REF, "owner_email": "pat.lee@noaa.gov", "procurement_name": BODY["what"],
          "is_it_purchase": False, "purchase_path": "micropurchase", "estimated_value": "420",
          "return_url": BODY["return_url"]}
READY_KEYS = {"status", "schema", "answers", "reasons", "sources", "flags", "model", "prepared_at", "sample"}
ANSWER_KEYS = {"items", "price_sources", "vendor_website", "price_reasonable", "purchase_kind",
               "is_it", "is_property", "extra_approvals", "third_party", "sec508"}
# The kinds of flag the workflow app knows (its FLAG_KINDS); "sec889" is a warning there, like the first two.
FLAG_KINDS = {"prohibited", "third_party", "sec889", "extra_approval", "note"}
BUSY = {"detail": "A preparation is already under way."}


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch, example_defaults: Path) -> None:
    """The service API switched on. Creating an intake reads the defaults, so the example file stands in."""
    s = get_settings()
    monkeypatch.setattr(s, "SERVICE_API_TOKEN", SECRET)
    monkeypatch.setattr(s, "RETURN_URL_PREFIX", "https://workflow.example.gov/")


@pytest.fixture
def live(temp_output_dir: Path, on: None) -> Iterator[TestClient]:
    """The application started, and stopped afterwards: a preparation runs on its event loop between requests."""
    with TestClient(app) as started:
        yield started


def ask(client: TestClient, **changes: object) -> object:
    return client.post(URL, json={**BODY, **changes}, headers=TOKEN)


def look(client: TestClient, ref: str = REF) -> object:
    return client.get(f"{URL}/{ref}", headers=TOKEN)


def result(client: TestClient, ref: str = REF) -> dict:
    """What the workflow app reads once the preparation is no longer pending."""
    deadline = time.monotonic() + 20
    while True:
        body = look(client, ref).json()
        if body.get("status") != "pending":
            return body
        assert time.monotonic() < deadline, "the preparation never ended"
        time.sleep(0.01)


def stored_intake(output_dir: Path, ref: str = REF) -> dict:
    return json.loads((output_dir / "sessions" / f"intake-{ref}.json").read_text())


def package(output_dir: Path) -> dict:
    return json.loads((output_dir / "packages" / f"pkg-{REF}" / "package.json").read_text())


def pending(output_dir: Path, *, asked_ago: float = 0, run_id: str = "someone-else") -> None:
    asked = (datetime.now(UTC) - timedelta(seconds=asked_ago)).isoformat()
    store.mutate(output_dir, REF, lambda current: Preparation(
        intake_id=REF, run_id=run_id, status="pending", started_at=asked, request={}))


# ── switched off, and the token ─────────────────────────────────────────────

def test_the_calls_do_not_exist_without_a_token_setting(client: TestClient) -> None:
    assert ask(client).status_code == 404
    assert client.post(URL, content=b"{not json", headers=TOKEN).status_code == 404
    assert look(client).status_code == 404


def test_a_wrong_or_missing_token_is_401_before_the_body_is_read(client: TestClient, on: None,
                                                                 temp_output_dir: Path) -> None:
    assert client.post(URL, json=BODY).status_code == 401
    assert client.post(URL, json=BODY, headers={"X-Service-Token": "no"}).status_code == 401
    assert client.post(URL, content=b"{not json").status_code == 401
    assert client.get(f"{URL}/{REF}").status_code == 401
    assert client.get(f"{URL}/{REF}", headers={"X-Service-Token": "no"}).status_code == 401
    assert not list((temp_output_dir / "sessions").iterdir()) and not (temp_output_dir / "preparations").exists()


@pytest.mark.parametrize(("token", "answer"), [({}, 401), ({"X-Service-Token": "no"}, 401), (TOKEN, 422)],
                         ids=["no token", "a wrong token", "the token"])
async def test_the_body_is_not_asked_for_until_the_token_has_been_accepted(on: None, temp_output_dir: Path,
                                                                           token: dict, answer: int) -> None:
    """Asked as a server asks the application: nothing of the body is taken from a caller who is refused."""
    asked: list[str] = []
    answered: list[int] = []

    async def receive() -> dict:
        asked.append("the body")
        return {"type": "http.request", "body": b"{not json", "more_body": False}

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            answered.append(message["status"])

    headers = [(b"content-type", b"application/json"), (b"content-length", b"9"),
               *((name.lower().encode(), value.encode()) for name, value in token.items())]
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
               "path": URL, "raw_path": URL.encode(), "root_path": "", "query_string": b"", "headers": headers,
               "client": ("testclient", 50000), "server": ("testserver", 80)}, receive, send)
    assert answered == [answer]
    assert bool(asked) is (answer != 401)


def test_the_calls_are_not_in_the_published_schema(client: TestClient, on: None) -> None:
    assert not [path for path in client.get("/api/openapi.json").json()["paths"] if "preparations" in path]


# ── asking, and reading what comes back ─────────────────────────────────────

def test_asked_and_read_key_for_key(live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy,
                                    temp_output_dir: Path) -> None:
    answer_everything(preparing, {**READ, "prohibited": [1], "extra_approvals": ["training"]})
    assert live.post("/api/service/intakes", json=INTAKE, headers=TOKEN).status_code == 200
    asked = ask(live)
    assert asked.status_code == 202 and asked.json() == {"id": REF, "status": "pending"}

    body = result(live)
    assert set(body) == READY_KEYS
    assert body["status"] == "ready" and body["schema"] == 1 and body["sample"] is False
    answers = body["answers"]
    assert set(answers) == ANSWER_KEYS
    for item in answers["items"]:
        assert set(item) == {"description", "part_number", "quantity", "unit_price", "link"}
    for row in answers["price_sources"]:
        assert set(row) == {"source", "type", "price", "link", "chosen"}
        assert row["type"] in {"GSA", "Mandatory source", "Prior purchase", "Open market"}
        assert row["chosen"] in {"Yes", ""}
    assert [row["chosen"] for row in answers["price_sources"]].count("Yes") == 1
    assert (answers["purchase_kind"], answers["is_it"], answers["is_property"], answers["sec508"]) == (
        "Supplies", "Yes", "No", "Yes")
    assert answers["third_party"] == "No" and answers["price_reasonable"]
    assert set(body["reasons"]) == {"is_it", "is_property", "purchase_kind", "third_party"}
    assert all(isinstance(reason, str) and reason for reason in body["reasons"].values())
    # As the workflow app reads it: every source an http or https address, every flag an object
    # with a kind it knows and a text, an extra approval under a key that was sent, and ticked too.
    assert body["sources"] and all(set(source) == {"title", "url"} for source in body["sources"])
    assert all(source["url"].startswith(("http://", "https://")) for source in body["sources"])
    assert all(isinstance(flag, dict) and isinstance(flag["text"], str) and flag["text"] for flag in body["flags"])
    assert {flag["kind"] for flag in body["flags"]} <= FLAG_KINDS
    assert body["flags"][:2] == [
        {"kind": "prohibited", "text": "This may include a prohibited item: Food or bottled water."},
        {"kind": "extra_approval", "key": "training", "text": "This may need an extra approval: Training course."},
    ]
    assert answers["extra_approvals"] == ["training"]
    assert body["model"] == "fake-model" and datetime.fromisoformat(body["prepared_at"])
    # The forms are the card set, with Section 508: the reading said IT over the intake's "not IT".
    assert sorted(fake_filler.calls) == CARD_FORMS_IT and package(temp_output_dir)["status"] == "completed"


def sam_answers(monkeypatch: pytest.MonkeyPatch, provides: str) -> list[httpx.Request]:
    """SAM.gov, stood in for: one active registration named Acme LLC. Returns the requests made of it."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        found = [sam_record("Acme LLC", "ACME00000001", far=sam_far(provides, "No"))]
        found = found if "legalBusinessName" in request.url.params else []
        return httpx.Response(200, json={"totalRecords": len(found), "entityData": found})

    client = sam.SamClient(SAM_KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: client)
    # The registration of the test expires on 2027-03-01: the day it is compared with is the test's own.
    monkeypatch.setattr("app.sourcing.sam.today", lambda: date(2026, 12, 11))
    return seen


def test_a_clean_match_in_sam_is_read_as_the_tick_its_reason_and_a_source(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy, temp_output_dir: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """``sec889`` is a ``tick`` in the workflow app: it takes "Yes" as ticked, and shows the reason beside it."""
    answer_everything(preparing)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = grounded_reply(("Acme", "acme.com", 300.0))
    seen = sam_answers(monkeypatch, "No")
    assert ask(live).status_code == 202
    body = result(live)
    assert set(body) == READY_KEYS and set(body["answers"]) == ANSWER_KEYS | {"sec889"}
    assert body["answers"]["sec889"] == "Yes"
    assert set(body["reasons"]) == {"is_it", "is_property", "purchase_kind", "third_party", "sec889"}
    reason = body["reasons"]["sec889"]
    assert reason.startswith("SAM.gov: Acme LLC (UEI ACME00000001) represents that it does not provide and does "
                             "not use covered telecommunications equipment or services (FAR 52.204-26)")
    assert reason.endswith("; SAM.gov lists its registration as active, expiring 2027-03-01. It was matched to the "
                           "suggested vendor by name, and its website in SAM.gov, acme.com, is the site of the "
                           "suggested source.")
    assert len(reason) <= 500 and {"kind": "note", "text": reason} in body["flags"]
    assert body["sources"][-1] == {"title": "SAM.gov entity record",
                                   "url": "https://sam.gov/entity/ACME00000001/coreData"}
    assert {flag["kind"] for flag in body["flags"]} <= FLAG_KINDS - {"sec889"}
    # Of the request, only the vendor's name was sent; and the key is in nothing the app reads or the bot keeps.
    assert [dict(request.url.params)["legalBusinessName"] for request in seen[:1]] == ["acme"]
    for request in seen:
        assert set(request.url.params) <= {"legalBusinessName", "dbaName", "registrationStatus", "includeSections"}
        for private in ("pat.lee", REF, "mail room", "420"):
            assert private not in str(request.url) and private not in str(dict(request.headers))
    kept = (temp_output_dir / "preparations" / f"prep-{REF}.json").read_text()
    assert SAM_KEY not in json.dumps(body) and SAM_KEY not in kept and "api_key" not in kept


def test_a_yes_in_sam_is_read_as_a_warning_of_the_kind_the_app_knows_and_no_tick(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = grounded_reply(("Acme", "acme.com", 300.0))
    sam_answers(monkeypatch, "Yes")
    assert ask(live).status_code == 202
    body = result(live)
    assert set(body["answers"]) == ANSWER_KEYS and "sec889" not in body["reasons"]
    [warning] = [flag for flag in body["flags"] if flag["kind"] == "sec889"]
    assert set(warning) == {"kind", "text"} and 0 < len(warning["text"]) <= 500
    assert "represents that it provides and does not use covered telecommunications" in warning["text"]
    assert {flag["kind"] for flag in body["flags"]} <= FLAG_KINDS


def test_what_is_stored_is_the_request_as_received_and_never_the_token(
        live: TestClient, temp_output_dir: Path) -> None:
    assert ask(live).status_code == 202
    result(live)
    kept = store.load(temp_output_dir, REF)
    assert kept.request == {**BODY, "owner_email": "pat.lee@noaa.gov", "estimated_cost": "420.00",
                            "estimate_source": None, "quote": None, "pr_number": None}
    assert SECRET not in (temp_output_dir / "preparations" / f"prep-{REF}.json").read_text()


def test_asking_makes_the_intake_when_there_is_none(live: TestClient, temp_output_dir: Path) -> None:
    """The workflow app asks for the intake first; the call does not depend on it."""
    assert ask(live, what="  A label printer\n for the mail room ").status_code == 202
    made = stored_intake(temp_output_dir)
    assert made["owner_email"] == "pat.lee@noaa.gov" and made["source"] == identity.SERVICE_MADE
    assert made["purchase_path"] == "micropurchase" and made["return_url"] == BODY["return_url"]
    # One line, as a name is; what it is for is the reason given.
    assert made["procurement_name"] == "A label printer for the mail room" and made["purpose"] == BODY["why"]
    assert made["estimated_value"] == "420.00" and made["is_it_purchase"] is None
    assert made["requisition_number"] == REF


@pytest.mark.parametrize("settled", [True, False, None], ids=["IT", "not IT", "not settled"])
def test_an_intake_made_by_asking_holds_what_a_person_settled_about_it(live: TestClient, temp_output_dir: Path,
                                                                       settled: bool | None) -> None:
    assert ask(live, is_it_purchase=settled).status_code == 202
    assert stored_intake(temp_output_dir)["is_it_purchase"] is settled


def test_an_intake_the_workflow_app_made_takes_the_title_and_the_reason_of_its_first_preparation(
        live: TestClient, temp_output_dir: Path) -> None:
    """The name is still the one the workflow app gave: nobody wrote another, so the request's title is its name."""
    live.post("/api/service/intakes", json={**INTAKE, "procurement_name": "As first asked"}, headers=TOKEN)
    assert ask(live, purchase_path="over_micropurchase").status_code == 202
    held = stored_intake(temp_output_dir)
    assert held["procurement_name"] == BODY["what"] and held["estimated_value"] == "420"
    assert held["purpose"] == BODY["why"] and held["purchase_path"] == "over_micropurchase"


def test_a_first_request_leaves_a_reason_written_in_the_wizard(live: TestClient, temp_output_dir: Path) -> None:
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    edit_intake(temp_output_dir, purpose="Written in the wizard.")
    assert ask(live, what="Another title", why="Another reason.").status_code == 202
    held = stored_intake(temp_output_dir)
    assert (held["procurement_name"], held["purpose"]) == ("Another title", "Written in the wizard.")


# ── asked again with a changed title or reason ──────────────────────────────

NEW_WHAT, NEW_WHY = "A label printer and its rolls", "The old one failed, and the rolls ran out."


def edit_intake(output_dir: Path, **fields: object) -> None:
    """As a person changes the request in the wizard: the stored intake with these fields."""
    path = output_dir / "sessions" / f"intake-{REF}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}))


def asked_once(client: TestClient, **changes: object) -> None:
    """The workflow app's two calls, and the preparation ended (with no provider, as failed)."""
    client.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    assert ask(client, **changes).status_code == 202
    result(client)


def title_and_reason(output_dir: Path) -> tuple[str, str]:
    held = stored_intake(output_dir)
    return held["procurement_name"], held["purpose"]


def test_a_title_and_a_reason_nobody_changed_since_the_last_request_are_the_new_request_s(
        live: TestClient, temp_output_dir: Path) -> None:
    asked_once(live)
    assert title_and_reason(temp_output_dir) == (BODY["what"], BODY["why"])
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == (NEW_WHAT, NEW_WHY)
    # And again: what the intake is held against is the request before this one, not the first.
    result(live)
    assert ask(live, what="A third title", why="A third reason.").status_code == 202
    assert title_and_reason(temp_output_dir) == ("A third title", "A third reason.")
    # Nothing else of the intake is the request's to replace.
    assert stored_intake(temp_output_dir)["estimated_value"] == "420"


def test_a_title_and_a_reason_changed_by_hand_since_the_last_request_stay(
        live: TestClient, temp_output_dir: Path) -> None:
    asked_once(live)
    edit_intake(temp_output_dir, procurement_name="Zebra ZD421 for the mail room", purpose="Written in the wizard.")
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == ("Zebra ZD421 for the mail room", "Written in the wizard.")
    # They stay at every later request too: the intake no longer holds what a request set.
    result(live)
    assert ask(live, what="A third title", why="A third reason.").status_code == 202
    assert title_and_reason(temp_output_dir) == ("Zebra ZD421 for the mail room", "Written in the wizard.")


@pytest.mark.parametrize(("edited", "held"), [
    ({"procurement_name": "Zebra ZD421 for the mail room"}, ("Zebra ZD421 for the mail room", NEW_WHY)),
    ({"purpose": "Written in the wizard."}, (NEW_WHAT, "Written in the wizard.")),
    # A change of a space or a capital is a change by hand like any other.
    ({"procurement_name": BODY["what"].upper()}, (BODY["what"].upper(), NEW_WHY)),
    ({"purpose": BODY["why"] + " "}, (NEW_WHAT, BODY["why"] + " ")),
], ids=["the title", "the reason", "the title's capitals", "a space after the reason"])
def test_the_title_and_the_reason_are_each_judged_on_their_own(
        live: TestClient, temp_output_dir: Path, edited: dict, held: tuple[str, str]) -> None:
    asked_once(live)
    edit_intake(temp_output_dir, **edited)
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == held


def test_a_title_the_last_request_gave_on_several_lines_is_known_as_the_one_line_it_set(
        live: TestClient, temp_output_dir: Path) -> None:
    # No intake yet: the request makes it, its title on one line.
    assert ask(live, what="A label printer\n  for the mail room", why="The old one\nfailed.").status_code == 202
    assert title_and_reason(temp_output_dir) == ("A label printer for the mail room", "The old one\nfailed.")
    result(live)
    assert ask(live, what="A label printer\nand its rolls", why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == ("A label printer and its rolls", NEW_WHY)


def test_a_reason_the_intake_no_longer_holds_is_given_again_as_at_a_first_request(
        live: TestClient, temp_output_dir: Path) -> None:
    asked_once(live)
    edit_intake(temp_output_dir, purpose="  ")
    assert ask(live, why=NEW_WHY).status_code == 202
    assert stored_intake(temp_output_dir)["purpose"] == NEW_WHY


def _pending_past_its_time_limit(output_dir: Path) -> None:
    pending(output_dir, asked_ago=get_settings().PREPARATION_TIMEOUT_SECONDS + 1)


def _not_a_preparation(output_dir: Path) -> None:
    (output_dir / "preparations" / f"prep-{REF}.json").write_bytes(b"\xff not a preparation {")


def _removed(output_dir: Path) -> None:
    store.delete(output_dir, REF)


def _not_text(output_dir: Path) -> None:
    store.mutate(output_dir, REF, lambda current: current.model_copy(
        update={"request": {**current.request, "what": [BODY["what"]], "why": None}}))


@pytest.mark.parametrize("lost", [_pending_past_its_time_limit, _not_a_preparation, _removed, _not_text], ids=[
    "it is still pending past its time limit", "it cannot be read", "it is gone", "its title and reason are not text"])
def test_whatever_became_of_the_last_request_the_title_and_the_reason_nobody_changed_are_the_new_request_s(
        live: TestClient, temp_output_dir: Path, lost: Callable[[Path], None]) -> None:
    """The intake is held against what the service wrote into it, which the intake itself records: not the request."""
    asked_once(live)
    lost(temp_output_dir)
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == (NEW_WHAT, NEW_WHY)
    assert store.load(temp_output_dir, REF).request["what"] == NEW_WHAT


def wrote(output_dir: Path) -> object:
    """What the intake records that the service itself last wrote into it."""
    return stored_intake(output_dir).get("service_wrote")


def test_the_intake_records_what_the_service_wrote_in_the_same_write_as_the_title_and_the_reason(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[dict] = []
    save = intake_route.save_intake

    def saving(intake_id: str, data: dict, sessions_dir: Path) -> None:
        saved.append(json.loads(json.dumps(data)))
        save(intake_id, data, sessions_dir)

    monkeypatch.setattr("app.api.routes.service.save_intake", saving)
    asked_once(live)
    assert ask(live, what="A label\x0bprinter\n and its rolls", why=NEW_WHY).status_code == 202
    # One write for the intake's post, one for each request; each holds the value and its record together.
    assert len(saved) == 3
    for written in saved:
        assert written["service_wrote"]["procurement_name"] == written["procurement_name"]
    assert [written["service_wrote"].get("purpose") for written in saved] == [None, BODY["why"], NEW_WHY]
    assert [written.get("purpose") for written in saved] == [None, BODY["why"], NEW_WHY]
    # Recorded as written: the title cleaned and on one line.
    assert saved[-1]["procurement_name"] == "A label printer and its rolls"


@pytest.mark.parametrize(("record", "held"), [
    ({"purpose": BODY["why"]}, (BODY["what"], NEW_WHY)),
    ({"procurement_name": BODY["what"]}, (NEW_WHAT, BODY["why"])),
    ({"procurement_name": [BODY["what"]], "purpose": None}, (BODY["what"], BODY["why"])),
    ({}, (BODY["what"], BODY["why"])),
    (None, (BODY["what"], BODY["why"])),
    ("A label printer for the mail room", (BODY["what"], BODY["why"])),
    (..., (BODY["what"], BODY["why"])),
], ids=["no title recorded", "no reason recorded", "neither is text", "nothing recorded", "no record", "not a record",
        "an intake from before there was a record"])
def test_a_title_or_a_reason_the_service_is_not_recorded_to_have_written_stays_and_the_other_is_judged(
        live: TestClient, temp_output_dir: Path, record: object, held: tuple[str, str]) -> None:
    """The safe side: nothing shows that the intake holds what the service wrote, so it is not replaced."""
    asked_once(live)
    if record is ...:
        path = temp_output_dir / "sessions" / f"intake-{REF}.json"
        path.write_text(json.dumps({key: value for key, value in stored_intake(temp_output_dir).items()
                                    if key != "service_wrote"}))
    else:
        edit_intake(temp_output_dir, service_wrote=record)
    app_asks(live, NEW_WHAT, NEW_WHY)
    assert title_and_reason(temp_output_dir) == held
    # And at every later request: what is kept is never recorded as the service's own.
    app_asks(live, "A third title", "A third reason.")
    assert title_and_reason(temp_output_dir)[0] == (held[0] if held[0] == BODY["what"] else "A third title")
    assert title_and_reason(temp_output_dir)[1] == (held[1] if held[1] == BODY["why"] else "A third reason.")


# ── the workflow app's two calls, as it makes them ──────────────────────────

def app_asks(client: TestClient, title: str, why: str = BODY["why"]) -> None:
    """ "Prepare this purchase" as the workflow app sends it, and the run ended.

    Its title column holds 255 characters, as typed: that is the name it
    posts for the intake. The preparation is asked for with the whole title.
    """
    made = client.post("/api/service/intakes", json={**INTAKE, "procurement_name": title[:255]}, headers=TOKEN)
    assert made.status_code == 200
    assert ask(client, what=title, why=why).status_code == 202
    result(client)


LONG = "A thermal label printer for the mail room, with " + ", ".join(f"roll {n} of labels" for n in range(1, 20))
NEW_LONG = "Two thermal label printers for the mail room, with " + ", ".join(f"box {n} of labels" for n in range(1, 20))
assert 255 < len(LONG) <= 2000 and 255 < len(NEW_LONG) <= 2000


@pytest.mark.parametrize(("title", "posted", "prepared", "new", "new_posted", "new_prepared"), [
    ("A label printer for the mail room", "A label printer for the mail room", "A label printer for the mail room",
     NEW_WHAT, NEW_WHAT, NEW_WHAT),
    ("A label  printer for the mail room", "A label  printer for the mail room", "A label printer for the mail room",
     "A label  printer and its rolls", "A label  printer and its rolls", "A label printer and its rolls"),
    ("A label printer\tfor the mail room", "A label printer\tfor the mail room", "A label printer for the mail room",
     NEW_WHAT, NEW_WHAT, NEW_WHAT),
    ("A label printer\nfor the mail room", "A label printer\nfor the mail room", "A label printer for the mail room",
     "A label printer\nand its rolls", "A label printer\nand its rolls", "A label printer and its rolls"),
    ("A label\x0bprinter", "A label printer", "A label printer", "A label\x0cprinter and its\x85rolls",
     "A label printer and its rolls", "A label printer and its rolls"),
    (LONG, LONG[:255], LONG, NEW_LONG, NEW_LONG[:255], NEW_LONG),
    (LONG, LONG[:255], LONG, NEW_WHAT, NEW_WHAT, NEW_WHAT),
], ids=["a short title", "two spaces", "a tab", "a line break", "a stray control character", "longer than 255",
        "longer than 255, then short"])
def test_the_name_the_intake_holds_after_each_of_the_workflow_app_s_calls_first_and_asked_again(
        live: TestClient, temp_output_dir: Path, title: str, posted: str, prepared: str,
        new: str, new_posted: str, new_prepared: str) -> None:
    """Nobody touches the intake in the wizard: after each request its name is that request's title, whole, on one line."""
    def name() -> str:
        return stored_intake(temp_output_dir)["procurement_name"]

    def post(sent: str) -> None:
        assert live.post("/api/service/intakes", json={**INTAKE, "procurement_name": sent[:255]},
                         headers=TOKEN).status_code == 200

    post(title)
    assert name() == posted
    assert ask(live, what=title).status_code == 202 and result(live)
    assert name() == prepared
    # The same title posted again ("Build the package", or the same request asked again) puts nothing back
    # as it was typed or cut: the name stays whole and on one line.
    post(title)
    assert name() == prepared
    assert ask(live, what=title).status_code == 202 and result(live)
    assert name() == prepared
    # The requestor changes the title and asks again.
    post(new)
    assert name() == new_posted
    assert ask(live, what=new, why=NEW_WHY).status_code == 202 and result(live)
    assert title_and_reason(temp_output_dir) == (new_prepared, NEW_WHY)
    post(new)
    assert name() == new_prepared


def test_a_request_whose_intake_write_failed_does_not_stop_later_requests_from_setting_the_title(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app_asks(live, BODY["what"])
    save, failed = intake_route.save_intake, []

    def fails_once(intake_id: str, data: dict, sessions_dir: Path) -> None:
        if not failed and data.get("procurement_name") == NEW_WHAT:
            failed.append(True)
            raise OSError(28, "No space left on device")
        save(intake_id, data, sessions_dir)

    monkeypatch.setattr("app.api.routes.service.save_intake", fails_once)
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 503
    assert failed and result(live)["status"] == "failed"
    assert title_and_reason(temp_output_dir) == (BODY["what"], BODY["why"])      # nothing of it reached the intake
    # The requestor asks again, as the failure tells them to. Nobody has touched the intake by hand.
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == (NEW_WHAT, NEW_WHY)


def test_an_intake_built_before_the_title_was_changed_follows_the_title_from_the_first_request_on(
        live: TestClient, temp_output_dir: Path) -> None:
    # "Build the package" made the intake under the title of that day.
    live.post("/api/service/intakes", json={**INTAKE, "procurement_name": "Printer"}, headers=TOKEN)
    # The requestor then improves the title and asks the agent: the first preparation.
    app_asks(live, "A label printer for the mail room")
    assert stored_intake(temp_output_dir)["procurement_name"] == "A label printer for the mail room"
    app_asks(live, NEW_WHAT, NEW_WHY)
    assert title_and_reason(temp_output_dir) == (NEW_WHAT, NEW_WHY)


@pytest.mark.parametrize(("edited", "kept"), [
    ({"procurement_name": "Zebra ZD421 for the mail room"}, ("Zebra ZD421 for the mail room", None)),
    ({"purpose": "Written in the wizard."}, (None, "Written in the wizard.")),
    ({"procurement_name": "Zebra ZD421 for the mail room", "purpose": "Written in the wizard."},
     ("Zebra ZD421 for the mail room", "Written in the wizard.")),
], ids=["the title", "the reason", "both"])
def test_what_was_changed_in_the_wizard_stays_through_both_of_the_workflow_app_s_calls_at_every_later_request(
        live: TestClient, temp_output_dir: Path, edited: dict, kept: tuple) -> None:
    app_asks(live, BODY["what"])
    # Saved in the wizard itself, not written into the file.
    assert live.put(f"/api/intake/{REF}", json=edited).status_code == 200
    for title, why in ((NEW_WHAT, NEW_WHY), ("A third title", "A third reason."), (LONG, "A fourth reason.")):
        assert live.post("/api/service/intakes", json={**INTAKE, "procurement_name": title[:255]},
                         headers=TOKEN).status_code == 200
        assert stored_intake(temp_output_dir)["procurement_name"] == (kept[0] or title[:255])
        assert ask(live, what=title, why=why).status_code == 202 and result(live)
        assert title_and_reason(temp_output_dir) == (kept[0] or title, kept[1] or why)


def test_a_wizard_save_without_the_name_and_the_purpose_leaves_both_and_their_record_so_a_later_title_follows(
        live: TestClient, temp_output_dir: Path) -> None:
    """The wizard's first step, saved from a page opened before the title changed: it sends neither field.

    Nothing of the title that came since is undone, the intake still
    records both as the service's own, and the next title and reason
    follow as if the page had never been saved.
    """
    app_asks(live, BODY["what"])
    page = live.get(f"/api/intake/{REF}").json()["data"]              # opened here; nobody types in it
    assert (page["procurement_name"], page["purpose"]) == (BODY["what"], BODY["why"])
    app_asks(live, NEW_WHAT, NEW_WHY)
    record = wrote(temp_output_dir)
    saved = live.put(f"/api/intake/{REF}", json={"requisition_number": page["requisition_number"],
                                                 "contract_type": "FFP", "office": "GSL", "current_step": 2})
    assert saved.status_code == 200
    assert stored_intake(temp_output_dir)["office"] == "GSL"
    assert title_and_reason(temp_output_dir) == (NEW_WHAT, NEW_WHY)
    assert wrote(temp_output_dir) == record
    assert record["procurement_name"] == NEW_WHAT and record["purpose"] == NEW_WHY
    app_asks(live, "A third title", "A third reason.")
    assert title_and_reason(temp_output_dir) == ("A third title", "A third reason.")


def test_a_wizard_save_that_sends_back_the_name_and_the_purpose_the_page_was_opened_with_ends_the_following(
        live: TestClient, temp_output_dir: Path) -> None:
    """Why the wizard must not send what nobody changed: the service cannot tell it from a change made by hand."""
    app_asks(live, BODY["what"])
    page = live.get(f"/api/intake/{REF}").json()["data"]
    app_asks(live, NEW_WHAT, NEW_WHY)
    saved = live.put(f"/api/intake/{REF}", json={"procurement_name": page["procurement_name"],
                                                 "purpose": page["purpose"], "current_step": 2})
    assert saved.status_code == 200
    app_asks(live, "A third title", "A third reason.")
    assert title_and_reason(temp_output_dir) == (BODY["what"], BODY["why"])


def test_a_request_refused_while_one_is_under_way_changes_neither_title_nor_reason(
        live: TestClient, temp_output_dir: Path) -> None:
    asked_once(live)
    store.mutate(temp_output_dir, REF, lambda current: current.model_copy(
        update={"status": "pending", "started_at": datetime.now(UTC).isoformat()}))
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 409
    assert title_and_reason(temp_output_dir) == (BODY["what"], BODY["why"])


def test_the_forms_of_a_request_asked_again_carry_its_new_title_and_reason(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy, temp_output_dir: Path) -> None:
    """The forms are filled from the intake: the Statement of Need takes its title and its purpose from there."""
    answer_everything(preparing)
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    assert ask(live).status_code == 202 and result(live)["status"] == "ready"
    assert (fake_filler.intake_data["procurement_name"], fake_filler.intake_data["purpose"]) == (
        BODY["what"], BODY["why"])
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202 and result(live)["status"] == "ready"
    assert "fill_statement_of_need" in fake_filler.calls
    assert (fake_filler.intake_data["procurement_name"], fake_filler.intake_data["purpose"]) == (NEW_WHAT, NEW_WHY)
    # A title changed by hand is the one the forms of the next request carry.
    edit_intake(temp_output_dir, procurement_name="Zebra ZD421 for the mail room")
    assert ask(live, what="A third title", why="A third reason.").status_code == 202
    assert result(live)["status"] == "ready"
    assert (fake_filler.intake_data["procurement_name"], fake_filler.intake_data["purpose"]) == (
        "Zebra ZD421 for the mail room", "A third reason.")


def test_pending_and_failed_as_the_workflow_app_reads_them(live: TestClient, temp_output_dir: Path) -> None:
    assert ask(live).status_code == 202             # no provider in the tests: the preparation fails
    assert result(live) == {"status": "failed", "message": NO_SEARCH}
    pending(temp_output_dir)
    assert look(live).json() == {"status": "pending"}


def test_a_reference_never_asked_for_is_404(live: TestClient, temp_output_dir: Path) -> None:
    assert look(live, "PROC-2026-0404").status_code == 404
    assert look(live, "..%2Fx").status_code == 404
    assert look(live, "x" * 65).status_code == 404
    # An intake with no preparation: the same.
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    assert look(live).status_code == 404


def test_a_preparation_beside_an_intake_that_is_not_the_workflow_app_s_is_not_read(
        live: TestClient, temp_output_dir: Path) -> None:
    """The one rule of the service API: what the workflow app did not make is neither read nor written here."""
    assert ask(live).status_code == 202
    result(live)
    record = stored_intake(temp_output_dir)
    (temp_output_dir / "sessions" / f"intake-{REF}.json").write_text(json.dumps({**record, "source": None}))
    assert look(live).status_code == 404


# ── asking again ────────────────────────────────────────────────────────────

def test_asking_again_while_one_is_under_way_is_409_and_changes_nothing(
        live: TestClient, temp_output_dir: Path) -> None:
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    pending(temp_output_dir)
    before = stored_intake(temp_output_dir)
    again = ask(live, purchase_path="over_micropurchase", why="Another reason.")
    assert again.status_code == 409 and again.json() == BUSY
    assert store.load(temp_output_dir, REF).run_id == "someone-else" and stored_intake(temp_output_dir) == before


def test_a_preparation_left_pending_past_its_time_limit_reads_as_out_of_time_and_may_be_asked_again(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy, temp_output_dir: Path) -> None:
    """Its process died, or it was stopped: nothing will finish it, and nothing at start-up settles it."""
    answer_everything(preparing)
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    pending(temp_output_dir, asked_ago=get_settings().PREPARATION_TIMEOUT_SECONDS + 1)
    assert look(live).json() == {"status": "failed", "message": TIMED_OUT}
    assert ask(live).status_code == 202
    assert store.load(temp_output_dir, REF).run_id != "someone-else"
    assert result(live)["status"] == "ready"


def test_a_preparation_under_way_with_no_intake_beside_it_is_409_and_is_left_as_it_is(
        live: TestClient, temp_output_dir: Path) -> None:
    """Making the intake would remove the preparation: it is looked for before anything is made."""
    pending(temp_output_dir)
    before = store.load(temp_output_dir, REF)
    again = ask(live)
    assert again.status_code == 409 and again.json() == BUSY
    assert store.load(temp_output_dir, REF) == before
    assert not list((temp_output_dir / "sessions").iterdir())


def two_at_once(live: TestClient, monkeypatch: pytest.MonkeyPatch, hold: tuple[object, str]) -> tuple[list, list]:
    """Two requests for one reference: the first is held where ``hold`` says while the second is sent.

    Gives the two answers and the runs that were begun.
    """
    began: list[str] = []
    held, go = threading.Event(), threading.Event()
    module, name = hold
    real, calls = getattr(module, name), []

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        began.append(run_id)
        await asyncio.sleep(30)

    def held_up(*args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 1:
            held.set()
            assert go.wait(10), "the test never let the first request go"
        return real(*args, **kwargs)

    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(module, name, held_up)
    answers: list[int] = []
    first = threading.Thread(target=lambda: answers.append(ask(live).status_code))
    second = threading.Thread(target=lambda: answers.append(ask(live).status_code))
    first.start()
    assert held.wait(10)
    second.start()
    second.join(0.5)        # answered by now, when nothing makes it wait for the first
    go.set()
    first.join(10)
    second.join(10)
    return answers, began


def test_two_requests_at_once_for_a_reference_with_no_intake_are_not_both_taken(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Making the intake removes a preparation left under the reference: never one the other request just stored."""
    answers, began = two_at_once(live, monkeypatch, (store, "delete"))
    assert sorted(answers) == [202, 409] and len(began) == 1
    kept = store.load(temp_output_dir, REF)
    assert kept.status == "pending" and kept.run_id == began[0]


def test_two_requests_at_once_for_an_intake_that_is_there_are_not_both_taken(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert live.post("/api/service/intakes", json=INTAKE, headers=TOKEN).status_code == 200
    answers, began = two_at_once(live, monkeypatch, (store, "mutate"))
    assert sorted(answers) == [202, 409] and len(began) == 1
    kept = store.load(temp_output_dir, REF)
    assert kept.status == "pending" and kept.run_id == began[0]


def test_a_new_request_replaces_the_earlier_result(live: TestClient, preparing: FakeAgentProvider,
                                                   fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    assert ask(live).status_code == 202
    first = result(live)
    assert len(first["answers"]["price_sources"]) == 3
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = grounded_reply(("CDW-G", "cdwg.com", 412.5))
    assert ask(live).status_code == 202
    second = result(live)
    assert [(row["price"], row["chosen"]) for row in second["answers"]["price_sources"]] == [("412.50", "Yes")]


def test_a_request_after_one_that_failed_is_taken(live: TestClient, preparing: FakeAgentProvider,
                                                  fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "get_provider", lambda: None)
    assert ask(live).status_code == 202 and result(live)["status"] == "failed"
    monkeypatch.setattr(runner, "get_provider", lambda: preparing)
    answer_everything(preparing)
    assert ask(live).status_code == 202 and result(live)["status"] == "ready"


# ── the IT answer ───────────────────────────────────────────────────────────

def test_a_settled_it_answer_is_the_answer_and_the_forms_follow_it(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy, temp_output_dir: Path) -> None:
    answer_everything(preparing, NOT_IT)
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    assert ask(live, is_it_purchase=True).status_code == 202
    body = result(live)
    assert (body["answers"]["is_it"], body["answers"]["sec508"]) == ("Yes", "Yes")
    assert stored_intake(temp_output_dir)["is_it_purchase"] is True and sorted(fake_filler.calls) == CARD_FORMS_IT


def test_a_settled_not_it_is_kept_over_a_reading_of_it(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy, temp_output_dir: Path) -> None:
    answer_everything(preparing)
    assert ask(live, is_it_purchase=False).status_code == 202
    body = result(live)
    assert (body["answers"]["is_it"], body["answers"]["sec508"]) == ("No", "Not applicable")
    assert stored_intake(temp_output_dir)["is_it_purchase"] is False and sorted(fake_filler.calls) == CARD_FORMS


def test_the_it_answer_may_be_left_out_altogether(live: TestClient, preparing: FakeAgentProvider,
                                                  fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    body = {key: value for key, value in BODY.items() if key != "is_it_purchase"}
    assert live.post(URL, json=body, headers=TOKEN).status_code == 202
    assert result(live)["answers"]["is_it"] == "Yes"


# ── what the agent is given ─────────────────────────────────────────────────

def test_the_run_is_given_the_purchase_and_nothing_of_whose_it_is(live: TestClient,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    given: list[tuple] = []

    async def run(*args: object) -> None:
        given.append(args)

    monkeypatch.setattr(runner, "run", run)
    assert ask(live, is_it_purchase=True, estimated_cost="$1,250.5").status_code == 202
    [(output_dir, intake_id, run_id, brief)] = given
    assert (output_dir, intake_id) == (Path(get_settings().OUTPUT_DIR), REF)
    assert run_id == store.load(output_dir, REF).run_id
    assert brief == Brief(
        what=BODY["what"], why=BODY["why"], estimated_cost="1250.50",
        prohibited_items=tuple(BODY["prohibited_items"]),
        extra_approvals=tuple((entry["key"], entry["label"]) for entry in BODY["extra_approvals"]),
        is_it_purchase=True)


# ── what is refused ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("change", [
    {"what": ""}, {"what": "   "}, {"what": "x" * 2001}, {"what": "\x0b\x00 \x85"}, {"what": "x" * 1999 + "\x0cxx"}, {"what": 7},
    {"why": ""}, {"why": " \n "}, {"why": "x" * 2001}, {"why": "\x0c"}, {"why": "x" * 1999 + "\x1bxx"}, {"why": None},
    {"estimated_cost": "abc"}, {"estimated_cost": "-5"}, {"estimated_cost": -0.01}, {"estimated_cost": True},
    {"estimated_cost": None}, {"estimated_cost": ""}, {"estimated_cost": "1e3"}, {"estimated_cost": [420]},
    {"estimated_cost": 1e30}, {"estimated_cost": "4 20"}, {"estimated_cost": 10 ** 400},
    {"estimated_cost": -(10 ** 400)}, {"estimated_cost": "9" * 400},
    {"purchase_path": "sideways"}, {"purchase_path": None},
    {"external_ref": "../x"}, {"external_ref": ""}, {"external_ref": "x" * 65},
    {"owner_email": "not-an-address"}, {"owner_email": None},
    {"return_url": "https://evil.example/"}, {"return_url": "https://workflow.example.gov/a b"},
    {"is_it_purchase": "yes"}, {"is_it_purchase": 1},
    {"prohibited_items": "Food"}, {"prohibited_items": [7]}, {"prohibited_items": ["x"] * 101},
    {"prohibited_items": ["x" * 1001]},
    {"extra_approvals": [{"key": "", "label": "x"}]}, {"extra_approvals": [{"label": "x"}]},
    {"extra_approvals": [{"key": "k" * 201, "label": "x"}]}, {"extra_approvals": [{"key": "k", "label": "x" * 1001}]},
    {"extra_approvals": [{"key": "k", "label": "x"}] * 101}, {"extra_approvals": ["training"]},
])
def test_a_request_that_cannot_be_used_is_422_and_nothing_is_stored(
        client: TestClient, on: None, temp_output_dir: Path, change: dict) -> None:
    refused = ask(client, **change)
    assert refused.status_code == 422
    assert not list((temp_output_dir / "sessions").iterdir()) and not (temp_output_dir / "preparations").exists()


# Every control character but the three that are ordinary in typed text: tab, line feed, carriage return.
STRAY = [chr(code) for code in (*range(0x09), 0x0b, 0x0c, *range(0x0e, 0x20), *range(0x7f, 0xa0))]


def test_a_stray_control_character_in_the_title_or_the_reason_is_taken_as_one_space() -> None:
    """Text pasted from a document can hold one (a vertical tab, a form feed): the requestor meant a gap."""
    import unicodedata

    assert STRAY == [chr(code) for code in range(0x110000)
                     if unicodedata.category(chr(code)) == "Cc" and chr(code) not in "\t\n\r"]
    for stray in STRAY:
        taken = preparations.PreparationRequest.model_validate(
            {**BODY, "what": f"A label{stray}printer", "why": f"It failed.{stray}{stray}It is needed."})
        assert (taken.what, taken.why) == ("A label printer", "It failed.  It is needed."), hex(ord(stray))
    # What is ordinary in typed text stays as it was typed.
    typed = "One line\tand a tab\nanother line\r\nand a third"
    taken = preparations.PreparationRequest.model_validate({**BODY, "what": typed, "why": typed})
    assert (taken.what, taken.why) == (typed, typed)
    # The text is counted once such characters are spaces, and the ends are trimmed after.
    longest = preparations.PreparationRequest.model_validate({**BODY, "what": "\x00" + "x" * 2000 + "\x0b"})
    assert longest.what == "x" * 2000


def test_a_stray_control_character_reaches_neither_the_run_nor_what_is_stored_nor_the_intake(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    briefs: list[Brief] = []

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        briefs.append(brief)

    monkeypatch.setattr(runner, "run", run)
    asked = ask(live, what="A label\x0bprinter\x0c for the\x00mail room",
                why="The old one failed.\x85It is needed by June.\x1b")
    assert asked.status_code == 202
    what, why = "A label printer  for the mail room", "The old one failed. It is needed by June."
    assert (briefs[0].what, briefs[0].why) == (what, why)
    request = store.load(temp_output_dir, REF).request
    assert (request["what"], request["why"]) == (what, why)
    made = stored_intake(temp_output_dir)
    assert (made["procurement_name"], made["purpose"]) == ("A label printer for the mail room", why)
    texts = "".join(value for held in (request, made) for value in held.values() if isinstance(value, str))
    assert not [stray for stray in STRAY if stray in texts + briefs[0].what + briefs[0].why]


def test_a_title_and_a_reason_pasted_with_stray_control_characters_are_known_again_when_asked_again(
        live: TestClient, temp_output_dir: Path) -> None:
    """What the last request set is what it set once cleaned: asked again, the intake still holds exactly that."""
    assert ask(live, what="A label\x0bprinter", why="It failed.\x0cIt is needed.").status_code == 202
    result(live)
    assert title_and_reason(temp_output_dir) == ("A label printer", "It failed. It is needed.")
    assert ask(live, what=NEW_WHAT, why=NEW_WHY).status_code == 202
    assert title_and_reason(temp_output_dir) == (NEW_WHAT, NEW_WHY)


@pytest.mark.parametrize("missing", ["external_ref", "owner_email", "what", "why", "estimated_cost", "purchase_path"])
def test_a_request_without_one_of_its_parts_is_422(client: TestClient, on: None, missing: str) -> None:
    body = {key: value for key, value in BODY.items() if key != missing}
    assert client.post(URL, json=body, headers=TOKEN).status_code == 422


def test_text_that_is_not_valid_unicode_is_refused(client: TestClient, on: None, temp_output_dir: Path) -> None:
    body = json.dumps({**BODY, "why": "half of a pair: MARK"}).replace("MARK", "\\ud800").encode()
    assert b"\\ud800" in body
    assert client.post(URL, content=body, headers=TOKEN).status_code == 422
    assert not list((temp_output_dir / "sessions").iterdir())


def test_a_refusal_does_not_repeat_what_was_sent(client: TestClient, on: None) -> None:
    refused = ask(client, why="private words " + "x" * 2001, owner_email="nobody")
    assert refused.status_code == 422 and "private words" not in refused.text and "nobody" not in refused.text


def test_a_body_that_is_not_json_or_is_too_large_is_refused(client: TestClient, on: None) -> None:
    assert client.post(URL, content=b"{not json", headers=TOKEN).status_code == 422
    assert client.post(URL, content=b"[]", headers=TOKEN).status_code == 422
    large = json.dumps({**BODY, "why": "x" * (70 * 1024)}).encode()
    assert client.post(URL, content=large, headers=TOKEN).status_code == 413


@pytest.mark.parametrize(("amount", "kept"), [
    (420.0, "420.00"), (420, "420.00"), ("420", "420.00"), (420.5, "420.50"), ("$1,250", "1250.00"),
    ("$ 1,250.5", "1250.50"), (0, "0.00"), (0.0, "0.00"), ("0", "0.00"), (1.999, "2.00"), (".5", "0.50"),
    ("3200.", "3200.00"), (12345678901.25, "12345678901.25"), (-0.0, "0.00"), (-0, "0.00"),
])
def test_an_amount_is_a_number_or_text_and_may_be_nothing(live: TestClient, temp_output_dir: Path,
                                                          monkeypatch: pytest.MonkeyPatch, amount: object,
                                                          kept: str) -> None:
    """The workflow app sends the number it read from what was typed, and asks only that it is an amount."""
    briefs: list[Brief] = []

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        briefs.append(brief)

    monkeypatch.setattr(runner, "run", run)
    assert ask(live, estimated_cost=amount).status_code == 202
    assert store.load(temp_output_dir, REF).request["estimated_cost"] == kept == briefs[0].estimated_cost


@pytest.mark.parametrize(("amount", "held"), [(0, None), (0.0, None), (-0.0, None), ("0.00", None), (420.5, "420.50")])
def test_an_amount_of_nothing_gives_a_new_intake_no_estimated_value(live: TestClient, temp_output_dir: Path,
                                                                     amount: object, held: str | None) -> None:
    """No figure yet is no estimated value: a value of nothing would be a purchase that costs nothing."""
    assert ask(live, estimated_cost=amount).status_code == 202
    assert stored_intake(temp_output_dir)["estimated_value"] == held


def test_the_lists_are_taken_as_the_workflow_app_s_own_configuration_may_hold_them(
        live: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its keys and labels are any text that is not empty, and an entry of its prohibited items may be blank."""
    briefs: list[Brief] = []

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        briefs.append(brief)

    monkeypatch.setattr(runner, "run", run)
    assert ask(live, prohibited_items=["Food", "", "  ", " Gifts "],
               extra_approvals=[{"key": "Bad Key", "label": " A label ", "document": "SF-182"},
                                {"key": "it-hardware.2", "label": "x"}]).status_code == 202
    assert briefs[0].prohibited_items == ("Food", "Gifts")
    # A key is given back exactly as it was sent: the workflow app matches it whole.
    assert briefs[0].extra_approvals == (("Bad Key", "A label"), ("it-hardware.2", "x"))


def test_a_request_with_neither_list_and_no_return_link_is_taken(live: TestClient) -> None:
    body = {key: value for key, value in BODY.items() if key not in ("prohibited_items", "extra_approvals")}
    assert live.post(URL, json={**body, "return_url": None}, headers=TOKEN).status_code == 202


# ── a reference that is someone else's ──────────────────────────────────────

def test_a_reference_that_is_someone_else_s_intake_is_refused_and_not_as_a_preparation_under_way(
        live: TestClient, temp_output_dir: Path) -> None:
    """The workflow app shows every 409 of this call as "A preparation is already under way."."""
    live.post("/api/service/intakes", json={**INTAKE, "owner_email": "ann@noaa.gov"}, headers=TOKEN)
    before = stored_intake(temp_output_dir)
    refused = ask(live)
    assert refused.status_code == 403
    assert refused.json() == {"detail": "That reference is already in use by an intake that belongs to someone else."}
    assert stored_intake(temp_output_dir) == before and store.load(temp_output_dir, REF) is None


def test_a_reference_that_is_an_intake_made_in_the_wizard_is_refused(live: TestClient, temp_output_dir: Path) -> None:
    made = live.post("/api/intake", json={"requisition_number": REF, "procurement_name": "Mine"})
    assert made.status_code == 200
    assert ask(live).status_code == 403 and store.load(temp_output_dir, REF) is None
    assert stored_intake(temp_output_dir)["procurement_name"] == "Mine"


def test_a_reference_with_someone_else_s_package_left_under_it_is_refused(
        live: TestClient, temp_output_dir: Path) -> None:
    left = temp_output_dir / "packages" / f"pkg-{REF}"
    left.mkdir()
    (left / "package.json").write_text(json.dumps({"id": f"pkg-{REF}", "intake_id": REF, "status": "completed",
                                                   "owner_email": "ann@noaa.gov", "documents": []}))
    assert ask(live).status_code == 403
    assert not list((temp_output_dir / "sessions").iterdir()) and store.load(temp_output_dir, REF) is None


def test_a_return_link_that_is_not_the_workflow_app_s_is_refused_before_anything_of_an_intake_that_is_there_changes(
        live: TestClient, temp_output_dir: Path) -> None:
    """Refused only as the intake is written, the earlier result would be gone and a stopped preparation left."""
    assert ask(live).status_code == 202
    result(live)
    before, intake = store.load(temp_output_dir, REF), stored_intake(temp_output_dir)
    assert ask(live, return_url="https://evil.example/procurement/7").status_code == 422
    assert store.load(temp_output_dir, REF) == before and stored_intake(temp_output_dir) == intake


# ── what cannot be read just now ────────────────────────────────────────────

def _unreadable(*args: object) -> None:
    raise OSError(5, "Input/output error")


def test_a_preparation_that_cannot_be_read_just_now_is_503_not_no_preparation(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The workflow app takes a 404 for a preparation that is lost, and lets it be asked for again."""
    assert ask(live).status_code == 202
    result(live)
    before = store.load(temp_output_dir, REF)
    with monkeypatch.context() as patch:
        patch.setattr(store, "load", _unreadable)
        cannot = look(live)
        assert cannot.status_code == 503 and "Input/output" not in cannot.text
        # Nor is it "none under way" for a new request: nothing is asked, and nothing changed.
        assert ask(live).status_code == 503
    assert store.load(temp_output_dir, REF) == before


def test_an_intake_that_cannot_be_read_just_now_is_503_on_both_calls(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ask(live).status_code == 202
    result(live)
    before = store.load(temp_output_dir, REF)

    def cannot_read(*args: object) -> None:
        raise identity.CannotReadError

    with monkeypatch.context() as patch:
        patch.setattr(identity, "intake_record", cannot_read)
        assert look(live).status_code == 503 and ask(live).status_code == 503
    assert store.load(temp_output_dir, REF) == before


def test_a_reference_that_cannot_be_held_for_the_request_just_now_is_503_and_nothing_is_stored(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "asking", _unreadable)
    cannot = ask(live)
    assert cannot.status_code == 503 and "Input/output" not in cannot.text
    assert not list((temp_output_dir / "sessions").iterdir()) and store.load(temp_output_dir, REF) is None


# ── the order of what a request changes ─────────────────────────────────────

def test_a_request_asked_again_writes_its_new_run_before_anything_changes_the_intake(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An earlier run still going writes nothing more from then on: it never works on an intake changed under it."""
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    pending(temp_output_dir, asked_ago=get_settings().PREPARATION_TIMEOUT_SECONDS + 1, run_id="earlier")
    seen: list[str] = []
    save = intake_route.save_intake

    def saved(intake_id: str, data: dict, sessions_dir: Path) -> None:
        seen.append(store.load(temp_output_dir, REF).run_id)
        save(intake_id, data, sessions_dir)

    monkeypatch.setattr("app.api.routes.service.save_intake", saved)
    assert ask(live, purchase_path="over_micropurchase").status_code == 202
    assert seen and "earlier" not in seen and seen == [store.load(temp_output_dir, REF).run_id] * len(seen)


def test_a_request_whose_intake_cannot_be_brought_up_to_date_leaves_no_preparation_waiting(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    """The run was never begun: it is said to have stopped, under its own run, and may be asked for again."""
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    ran: list[str] = []

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        ran.append(run_id)

    def cannot_read(*args: object) -> None:
        raise identity.CannotReadError

    monkeypatch.setattr(runner, "run", run)
    with monkeypatch.context() as patch:
        patch.setattr("app.api.routes.service.load_intake", cannot_read)
        assert ask(live).status_code == 503 and ran == []
    assert look(live).json() == {"status": "failed", "message": STOPPED}
    assert "could not be stored as stopped" not in caplog.text
    assert ask(live).status_code == 202 and len(ran) == 1


@pytest.mark.parametrize("there", [False, True], ids=["no intake yet", "an intake that is there"])
def test_an_intake_that_cannot_be_written_just_now_is_503_and_leaves_no_preparation_waiting(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, there: bool) -> None:
    """An error of the disk or the share, as for the preparation beside it: to be asked again, not a fault."""
    if there:
        assert live.post("/api/service/intakes", json=INTAKE, headers=TOKEN).status_code == 200
    ran: list[str] = []

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        ran.append(run_id)

    monkeypatch.setattr(runner, "run", run)
    with monkeypatch.context() as patch:
        patch.setattr("app.api.routes.service.save_intake", _unreadable)
        cannot = ask(live)
        assert cannot.status_code == 503 and "Input/output" not in cannot.text and ran == []
    kept = store.load(temp_output_dir, REF)
    assert kept is None if not there else (kept.status, kept.message) == ("failed", STOPPED)
    assert ask(live).status_code == 202 and len(ran) == 1


def test_a_request_whose_preparation_cannot_be_written_is_503_and_the_intake_is_as_it_was(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    before = stored_intake(temp_output_dir)
    monkeypatch.setattr(store, "mutate", _unreadable)
    assert ask(live, purchase_path="over_micropurchase").status_code == 503
    assert stored_intake(temp_output_dir) == before


# ── the run, and the application stopping ───────────────────────────────────

def test_the_run_is_a_task_the_route_keeps_until_it_has_ended(live: TestClient,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """Not a task of the request: the answer does not wait for it, and nothing but the route holds on to it."""
    go, kept = threading.Event(), []

    async def run(*args: object) -> None:
        kept.append(dict(preparations._runs))
        while not go.is_set():
            await asyncio.sleep(0.01)

    monkeypatch.setattr(runner, "run", run)
    began = time.monotonic()
    assert ask(live).status_code == 202 and time.monotonic() - began < 5
    assert look(live).json() == {"status": "pending"}       # the application answers while the run goes on
    [(task, whose)] = preparations._runs.items()
    assert isinstance(task, asyncio.Task) and not task.done() and whose[1] == REF
    go.set()
    deadline = time.monotonic() + 5
    while preparations._runs and time.monotonic() < deadline:
        time.sleep(0.01)
    assert preparations._runs == {} and kept and list(kept[0].values()) == [whose]


def test_a_run_that_raises_is_let_go_and_logged_by_its_type_only(live: TestClient, monkeypatch: pytest.MonkeyPatch,
                                                                 caplog: pytest.LogCaptureFixture) -> None:
    """A run stores its own failures: one that raises is a fault in the program, and is said to be."""
    async def run(*args: object) -> None:
        raise ValueError("private words from a prompt")

    monkeypatch.setattr(runner, "run", run)
    assert ask(live).status_code == 202
    deadline = time.monotonic() + 5
    while preparations._runs and time.monotonic() < deadline:
        time.sleep(0.01)
    assert preparations._runs == {}
    assert "service: a preparation's run raised ValueError" in caplog.text
    assert "private words" not in caplog.text and "never retrieved" not in caplog.text


async def test_a_request_whose_caller_goes_away_while_it_is_taken_still_has_its_run(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Taking the request and beginning its run are one step: no preparation is left pending with no run."""
    began: list[str] = []
    held, go = threading.Event(), threading.Event()
    mutate = store.mutate

    async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
        began.append(run_id)
        await asyncio.sleep(30)

    def held_up(*args: object) -> Preparation:
        held.set()
        assert go.wait(10), "the test never let the request go"
        return mutate(*args)

    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(store, "mutate", held_up)
    request = asyncio.ensure_future(preparations.start_preparation(
        preparations.PreparationRequest.model_validate(BODY), get_settings()))
    try:
        assert await asyncio.to_thread(held.wait, 10)
        request.cancel()                                # the caller has gone away
        with pytest.raises(asyncio.CancelledError):
            await request
        go.set()
        deadline = time.monotonic() + 10
        while preparations._taking and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0)
        kept = store.load(temp_output_dir, REF)
        assert kept.status == "pending" and began == [kept.run_id]
        assert [whose[2] for whose in preparations._runs.values()] == began
    finally:
        go.set()
        await preparations.stop()
    assert store.load(temp_output_dir, REF).message == STOPPED


async def _a_run_going(monkeypatch: pytest.MonkeyPatch, ended: asyncio.Event | None = None) -> tuple[asyncio.Task, list[str]]:
    """A preparation asked for and its run begun, waiting. Returns the run's task and what became of the run.

    With ``ended``, the run once told to stop does not end until that is set.
    """
    seen: list[str] = []

    async def run(*args: object) -> None:
        seen.append("began")
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            seen.append("told to stop")
            if ended is not None:
                await ended.wait()
            seen.append("ended")
            raise

    monkeypatch.setattr(runner, "run", run)
    await preparations.start_preparation(preparations.PreparationRequest.model_validate(BODY), get_settings())
    await asyncio.sleep(0)
    [task] = preparations._runs
    assert seen == ["began"]
    return task, seen


async def test_a_run_is_not_told_to_stop_before_it_has_been_stored_as_stopped(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Told first, it could store a result, or its forms be published, in the moment before the write."""
    task, seen = await _a_run_going(monkeypatch)
    stored, abandon = asyncio.Event(), runner.abandon

    async def held(*args: object) -> None:
        await stored.wait()
        await abandon(*args)

    monkeypatch.setattr(runner, "abandon", held)
    stopping = asyncio.ensure_future(preparations.stop())
    try:
        for _ in range(20):
            await asyncio.sleep(0.01)
        # The write is still waited for: the run has been told nothing, and is as it was.
        assert not stopping.done() and task.cancelling() == 0 and seen == ["began"]
        assert store.load(temp_output_dir, REF).status == "pending"
    finally:
        stored.set()
        await stopping
    assert task.cancelled() and seen == ["began", "told to stop", "ended"]
    assert store.load(temp_output_dir, REF).message == STOPPED


async def test_a_shutdown_cancelled_while_a_request_is_being_taken_still_takes_it_and_stops_its_run(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancelled with what it waited for, the request would be stored as pending and never have a run."""
    began: list[object] = []
    held, go = threading.Event(), threading.Event()
    accept = preparations._accept

    def held_up(*args: object) -> str:
        held.set()
        assert go.wait(10), "the test never let the request go"
        return accept(*args)

    async def run(*args: object) -> None:
        began.append(args)
        await asyncio.sleep(60)

    monkeypatch.setattr(preparations, "_accept", held_up)
    monkeypatch.setattr(runner, "run", run)
    request = asyncio.ensure_future(preparations.start_preparation(
        preparations.PreparationRequest.model_validate(BODY), get_settings()))
    try:
        assert await asyncio.to_thread(held.wait, 10)
        stopping = asyncio.ensure_future(preparations.stop())
        await asyncio.sleep(0.05)
        stopping.cancel()                               # the shutdown is cancelled while it waits
        await asyncio.sleep(0.05)
        # It goes on waiting: the threads are not to be ended under a request that is still being taken.
        assert not stopping.done() and not request.done()
        go.set()
        with pytest.raises(asyncio.CancelledError):
            await stopping
        assert (await request) == {"id": REF, "status": "pending"}
    finally:
        go.set()
    kept = store.load(temp_output_dir, REF)
    # Taken, and stored as stopped with its run cancelled: never pending with nothing behind it.
    assert (kept.status, kept.message) == ("failed", STOPPED)
    assert preparations._runs == {} and preparations._taking == set()


async def test_a_shutdown_cancelled_while_its_runs_are_being_stored_as_stopped_still_stores_and_stops_them(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    task, seen = await _a_run_going(monkeypatch)
    stored, abandon = asyncio.Event(), runner.abandon

    async def held(*args: object) -> None:
        await stored.wait()
        await abandon(*args)

    monkeypatch.setattr(runner, "abandon", held)
    stopping = asyncio.ensure_future(preparations.stop())
    await asyncio.sleep(0.05)
    stopping.cancel()
    await asyncio.sleep(0.05)
    assert not stopping.done() and seen == ["began"]
    stored.set()
    with pytest.raises(asyncio.CancelledError):
        await stopping
    assert task.cancelled() and seen == ["began", "told to stop", "ended"]
    kept = store.load(temp_output_dir, REF)
    assert (kept.status, kept.message) == ("failed", STOPPED) and preparations._runs == {}


async def test_a_shutdown_cancelled_while_its_runs_are_ending_waits_until_they_have_ended(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The threads are ended next (app.main): a run still going then would begin work on threads nothing ends."""
    ended = asyncio.Event()
    task, seen = await _a_run_going(monkeypatch, ended)
    stopping = asyncio.ensure_future(preparations.stop())
    deadline = time.monotonic() + 10
    while seen != ["began", "told to stop"] and time.monotonic() < deadline:
        await asyncio.sleep(0.01)
    assert store.load(temp_output_dir, REF).message == STOPPED
    stopping.cancel()
    await asyncio.sleep(0.05)
    assert not stopping.done() and not task.done()
    stopping.cancel()                                   # and told again: it still waits
    await asyncio.sleep(0.05)
    assert not stopping.done()
    ended.set()
    with pytest.raises(asyncio.CancelledError):
        await stopping
    assert task.cancelled() and seen == ["began", "told to stop", "ended"] and preparations._runs == {}


def test_a_request_being_taken_when_the_application_stops_is_taken_and_its_run_stopped_with_the_others(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not waited for, it would store its preparation as pending and begin its run after the threads were ended."""
    order: list[str] = []
    held, go = threading.Event(), threading.Event()
    mutate, stop = store.mutate, runner.stop

    async def run(*args: object) -> None:
        order.append("the run began")
        await asyncio.sleep(30)

    def held_up(*args: object) -> Preparation:
        if not held.is_set():
            held.set()
            assert go.wait(10), "the test never let the request go"
        return mutate(*args)

    async def stopped() -> None:
        order.append("the threads were ended")
        await stop()

    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(runner, "stop", stopped)
    monkeypatch.setattr(store, "mutate", held_up)
    answers: list[int] = []
    with TestClient(app) as started:
        asking = threading.Thread(target=lambda: answers.append(ask(started).status_code))
        asking.start()
        assert held.wait(10)
        threading.Timer(0.3, go.set).start()            # the application is stopping by then, and waiting
    asking.join(10)
    assert order == ["the run began", "the threads were ended"] and answers == [202]
    kept = store.load(temp_output_dir, REF)
    assert (kept.status, kept.message) == ("failed", STOPPED) and preparations._runs == {}


def test_the_application_stops_its_runs_before_it_ends_their_threads_and_says_that_they_stopped(
        temp_output_dir: Path, on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    stop = runner.stop

    async def run(*args: object) -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            order.append("the run was stopped")
            raise

    async def stopped() -> None:
        order.append("the threads were ended")
        await stop()

    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(runner, "stop", stopped)
    with TestClient(app) as started:
        assert ask(started).status_code == 202
        assert look(started).json() == {"status": "pending"}
    assert order == ["the run was stopped", "the threads were ended"] and preparations._runs == {}
    # Nothing will finish it: a reader is told so at once, and it may be asked for again at once.
    kept = store.load(temp_output_dir, REF)
    assert (kept.status, kept.message) == ("failed", STOPPED)
    with TestClient(app) as started:
        assert look(started).json() == {"status": "failed", "message": STOPPED}
        assert ask(started).status_code == 202


@pytest.mark.parametrize("error", [RuntimeError("the runs could not be stopped"), asyncio.CancelledError()],
                         ids=["raises", "is cancelled"])
async def test_the_run_s_threads_are_ended_even_when_stopping_the_runs_fails(
        temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    """Forms being made are waited for and the threads ended, whatever became of the step before."""
    from app.main import lifespan

    ended: list[str] = []
    stop = runner.stop

    async def cannot_stop() -> None:
        raise error

    async def stopped() -> None:
        await stop()
        ended.append("the threads were ended")

    monkeypatch.setattr(preparations, "stop", cannot_stop)
    monkeypatch.setattr(runner, "stop", stopped)
    running = lifespan(app)
    await running.__aenter__()
    with pytest.raises(type(error)):
        await running.__aexit__(None, None, None)
    assert ended == ["the threads were ended"]
    with pytest.raises(runner.ApplicationStopping):
        runner._pool("forms")


def test_forms_being_made_when_the_application_stops_are_finished_and_not_published(
        temp_output_dir: Path, on: None, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The run that asked for them was stopped, and gave no answers for them to match."""
    answer_everything(preparing)
    forms = HeldForms(monkeypatch, at_last_document=fake_filler)
    def let_go_once_the_run_is_stored_as_stopped() -> None:
        deadline = time.monotonic() + 10
        while store.load(temp_output_dir, REF).status == "pending" and time.monotonic() < deadline:
            time.sleep(0.01)
        forms._release.set()

    stopping = threading.Thread(target=let_go_once_the_run_is_stored_as_stopped)
    with TestClient(app) as started:
        assert ask(started).status_code == 202
        assert forms.started.wait(10)
        stopping.start()
    stopping.join(15)
    kept = store.load(temp_output_dir, REF)
    assert (kept.status, kept.message) == ("failed", STOPPED)
    record = package(temp_output_dir)
    assert (record["status"], record["documents"]) == ("failed", [])
    assert record["error"] == packages_route.PREPARATION_FAILED


def test_forms_that_end_while_a_stopped_run_is_waited_for_are_not_published(
        temp_output_dir: Path, on: None, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The run is stored as stopped before it is told to stop: forms that end at any moment after are not its own.

    Here they end once the run has been told, and before it has ended.
    """
    answer_everything(preparing)
    forms = HeldForms(monkeypatch, at_last_document=fake_filler)
    run = runner.run

    async def run_that_ends_only_once_its_forms_have(*args: object) -> None:
        try:
            await run(*args)
        except asyncio.CancelledError:
            forms._release.set()
            deadline = time.monotonic() + 10
            while package(temp_output_dir)["status"] == "generating" and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            raise

    monkeypatch.setattr(runner, "run", run_that_ends_only_once_its_forms_have)
    with TestClient(app) as started:
        assert ask(started).status_code == 202
        assert forms.started.wait(10)
    kept = store.load(temp_output_dir, REF)
    assert (kept.status, kept.message) == ("failed", STOPPED)
    record = package(temp_output_dir)
    assert (record["status"], record["documents"]) == ("failed", [])
    assert record["error"] == packages_route.PREPARATION_FAILED


def test_a_result_that_comes_as_the_application_stops_is_not_stored_over_the_run_s_having_stopped(
        temp_output_dir: Path) -> None:
    """Stored as stopped while it was still going, the run stores nothing more: it is read one way from then on."""
    pending(temp_output_dir, run_id="run-1")
    runner.give_up(temp_output_dir, REF, "run-1")
    before = store.load(temp_output_dir, REF)
    runner._finish(temp_output_dir, REF, "run-1", [], {"schema": 1}, None)
    runner._finish(temp_output_dir, REF, "run-1", [], None, TIMED_OUT)
    assert store.load(temp_output_dir, REF) == before and before.message == STOPPED


def test_a_run_that_ended_by_itself_is_not_said_to_have_stopped_when_the_application_stops(
        temp_output_dir: Path, on: None, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    with TestClient(app) as started:
        assert ask(started).status_code == 202
        assert result(started)["status"] == "ready"
    assert store.load(temp_output_dir, REF).status == "ready"


def test_a_run_given_up_is_not_said_to_have_stopped_once_it_is_another_s_or_has_ended(temp_output_dir: Path) -> None:
    runner.give_up(temp_output_dir, REF, "run-1")                   # nothing stored: nothing written
    assert store.load(temp_output_dir, REF) is None
    pending(temp_output_dir, run_id="run-2")
    runner.give_up(temp_output_dir, REF, "run-1")
    assert store.load(temp_output_dir, REF).status == "pending"
    store.mutate(temp_output_dir, REF, lambda current: current.model_copy(update={"status": "ready", "result": {}}))
    runner.give_up(temp_output_dir, REF, "run-2")
    assert store.load(temp_output_dir, REF).status == "ready"
    pending(temp_output_dir, run_id="run-3")
    runner.give_up(temp_output_dir, REF, "run-3")
    kept = store.load(temp_output_dir, REF)
    assert (kept.status, kept.message, kept.result) == ("failed", STOPPED, None) and kept.finished_at


# ── the preparation's lock is never waited for on the event loop ────────────

def test_the_application_answers_while_a_request_waits_for_the_preparation_s_lock(
        live: TestClient, temp_output_dir: Path) -> None:
    """A publish holds that lock while files move: a request that waits for it must not hold everything up."""
    live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)
    pending(temp_output_dir, asked_ago=10_000)
    answers: list[int] = []
    with store.held(temp_output_dir, REF):
        waiting = threading.Thread(target=lambda: answers.append(ask(live).status_code))
        waiting.start()
        waiting.join(0.3)
        assert waiting.is_alive() and answers == []
        # Reading never waits for the lock, and the rest of the application goes on.
        others: list[object] = []
        meanwhile = threading.Thread(daemon=True, target=lambda: others.extend(
            [look(live).json(), live.get("/api/health").status_code]))
        meanwhile.start()
        meanwhile.join(10)
        assert others == [{"status": "failed", "message": TIMED_OUT}, 200]
    waiting.join(10)
    assert answers == [202]


# ── what is logged ──────────────────────────────────────────────────────────

def test_nothing_of_a_request_is_logged_but_its_reference(live: TestClient, preparing: FakeAgentProvider,
                                                         fake_filler: FillerSpy,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    answer_everything(preparing)
    with caplog.at_level(logging.DEBUG):
        assert ask(live).status_code == 202
        result(live)
        ask(live, owner_email="nobody")
        client_error = ask(live, estimated_cost="private amount")
        assert client_error.status_code == 422
    logged = caplog.text.lower()
    for private in (SECRET.lower(), "pat.lee", "label printer for the mail room", "the old one failed",
                    "workflow.example.gov", "food or bottled water", "training course", "private amount"):
        assert private not in logged, private
    assert REF.lower() in logged


@pytest.mark.parametrize("there", [False, True], ids=["no intake yet", "an intake that is there"])
def test_a_reference_refused_only_as_the_intake_is_written_is_refused_the_same_way(
        live: TestClient, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, there: bool) -> None:
    """It became someone else's between the look and the write: still not "a preparation is under way"."""
    if there:
        live.post("/api/service/intakes", json=INTAKE, headers=TOKEN)

    def refused(*args: object, **kwargs: object) -> None:
        raise HTTPException(status_code=409, detail="That reference still has a package or quotes under it.")

    monkeypatch.setattr("app.api.routes.preparations.put_intake", refused)
    assert ask(live).status_code == 403
    # Nothing is left waiting: no preparation, or one that says it stopped.
    kept = store.load(temp_output_dir, REF)
    assert kept is None if not there else (kept.status, kept.message) == ("failed", STOPPED)


# ── where the estimate comes from ─────────────────────────────────────────────

@pytest.mark.parametrize(("sent", "kept"), [
    ("GSA Advantage, contract 47QTCA19D00MM", "GSA Advantage, contract 47QTCA19D00MM"),
    ("  GSA Advantage,\n contract\x0b47QTCA19D00MM ", "GSA Advantage, contract 47QTCA19D00MM"),
    ("https://www.gsaadvantage.gov/p/1", "https://www.gsaadvantage.gov/p/1"),
    ("", None), ("   ", None), (None, None),
])
def test_the_source_of_the_estimate_is_kept_as_one_line_or_not_at_all(
        sent: str | None, kept: str | None, live: TestClient, temp_output_dir: Path) -> None:
    assert ask(live, estimate_source=sent).status_code == 202
    result(live)
    assert store.load(temp_output_dir, REF).request["estimate_source"] == kept


def test_a_request_without_the_source_of_the_estimate_is_taken_as_before(
        live: TestClient, temp_output_dir: Path) -> None:
    assert "estimate_source" not in BODY and ask(live).status_code == 202


@pytest.mark.parametrize("sent", ["x" * 201, 7, ["GSA"]])
def test_a_source_of_the_estimate_that_is_too_long_or_no_text_is_refused(sent: object, live: TestClient) -> None:
    assert ask(live, estimate_source=sent).status_code == 422


def test_the_source_of_the_estimate_reaches_the_brief_and_no_other_field_does() -> None:
    from app.api.routes.preparations import PreparationRequest
    brief = PreparationRequest(**{**BODY, "estimate_source": "A quote from CDW-G"}).brief()
    assert brief.estimate_source == "A quote from CDW-G" and brief.estimated_cost == "420.00"
