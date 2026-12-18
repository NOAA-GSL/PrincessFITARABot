"""The workflow app's call that reads a requestor's quote, and the quote it sends with a preparation."""
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes import preparations
from app.api.routes.preparations import PreparationRequest
from app.preparation import quote as quote_reading
from app.preparation import store
from app.preparation.models import UNREACHABLE
from tests.conftest import FakeAgentProvider, FillerSpy
from tests.test_api.test_preparations_api import (
    BODY,
    REF,
    TOKEN,
    ask,
    live,  # noqa: F401  (a fixture)
    on,  # noqa: F401  (a fixture)
    result,
)
from tests.test_preparation.test_quote import REPLY, excel, pdf, word
from tests.test_preparation.test_runner import READ, mandatory_replies

URL = "/api/service/quotes/read"
FILE = word("Sample Vendor, Inc.", "Quote Q-1001", table=[["Thermal label printer", "2", "395.00"]])
# As the workflow app sends back what it was answered: the money as text, what was not read left out or null.
QUOTE = {"vendor": "Sample Vendor, Inc.", "number": "Q-1001", "date": "12/01/2026",
         "items": [{"description": "Thermal label printer", "part_number": "ZD421", "manufacturer": "Zebra",
                    "quantity": 2, "unit_price": "395.00"},
                   {"description": "Label rolls, case", "part_number": None, "manufacturer": None, "quantity": 1,
                    "unit_price": "25.00"}]}
ITEM = QUOTE["items"][0]


def send(client: TestClient, data: bytes = FILE, name: str = "quote.docx", **headers: str) -> object:
    return client.post(URL, params={"filename": name}, content=data,
                       headers={**TOKEN, "Content-Type": "application/octet-stream", **headers})


def stored(output_dir: Path) -> list[str]:
    return sorted(str(path.relative_to(output_dir)) for path in output_dir.rglob("*") if path.is_file())


# ── switched off, and the token ─────────────────────────────────────────────

def test_the_call_does_not_exist_without_a_token_setting(client: TestClient) -> None:
    assert send(client).status_code == 404


def test_a_wrong_or_missing_token_is_401(client: TestClient, on: None) -> None:  # noqa: F811
    assert client.post(URL, params={"filename": "quote.docx"}, content=FILE).status_code == 401
    assert send(client, **{"X-Service-Token": "no"}).status_code == 401


# ── a quote is read ──────────────────────────────────────────────────────────

@pytest.mark.parametrize(("name", "data"), [
    ("quote.docx", FILE),
    ("Quote Q-1001.PDF", pdf("Sample Vendor, Inc.", "Thermal label printer 2 395.00")),
    ("quote.xlsx", excel(["Sample Vendor, Inc."], ["Thermal label printer", 2, 395.0])),
])
def test_a_quote_is_read_and_nothing_of_it_is_stored(
        name: str, data: bytes, client: TestClient, on: None, preparing: FakeAgentProvider,  # noqa: F811
        temp_output_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    preparing.json_replies[quote_reading.QUOTE_TASK] = json.dumps(REPLY)
    before = stored(temp_output_dir)
    with caplog.at_level(logging.INFO):
        answer = send(client, data, name)
    assert answer.status_code == 200
    assert answer.json() == {"quote": {
        "vendor": "Sample Vendor, Inc.", "number": "Q-1001", "date": "12/01/2026", "valid_until": "12/31/2026",
        "period_start": "", "period_end": "", "total": "815.00", "title": "Thermal label printers",
        "items": [
            {"description": "Thermal label printer", "part_number": "ZD421", "manufacturer": "Zebra",
             "quantity": 2, "unit_price": "395.00"},
            {"description": "Label rolls, case", "part_number": "", "manufacturer": "", "quantity": 1,
             "unit_price": "25.00"}]}}
    # One call, without search, and the file's text in it.
    assert len(preparing.json_prompts) == 1 and "Thermal label printer" in preparing.json_prompts[0]
    assert preparing.prompts == [] and stored(temp_output_dir) == before
    # The log says that a quote was read and how many lines: nothing of what it says.
    assert "Sample Vendor" not in caplog.text and "Thermal" not in caplog.text and "quote.docx" not in caplog.text


@pytest.mark.parametrize("name", ["quote.txt", "quote.doc", "quote", ""])
def test_a_type_that_is_not_read_is_refused_before_the_file_is_looked_at(
        name: str, client: TestClient, on: None, preparing: FakeAgentProvider) -> None:  # noqa: F811
    answer = send(client, FILE, name)
    assert answer.status_code == 415 and answer.json() == {"detail": preparations.NOT_A_QUOTE_FILE}
    assert preparing.json_prompts == []


def test_a_file_that_is_not_what_its_name_says_is_refused(
        client: TestClient, on: None, preparing: FakeAgentProvider) -> None:  # noqa: F811
    answer = send(client, FILE, "quote.pdf")
    assert answer.status_code == 415 and answer.json() == {"detail": preparations.NOT_A_QUOTE_FILE}
    assert preparing.json_prompts == []


def test_a_file_that_is_too_large_is_refused(
        client: TestClient, on: None, preparing: FakeAgentProvider,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quote_reading, "MAX_FILE_BYTES", len(FILE) - 1)
    answer = send(client)
    assert answer.status_code == 413 and answer.json() == {"detail": preparations.QUOTE_TOO_LARGE}
    assert preparing.json_prompts == []


@pytest.mark.parametrize("reply", ["", "not JSON", json.dumps({**REPLY, "items": []})])
def test_a_file_nothing_can_be_read_from_is_422_with_a_sentence_for_the_requestor(
        reply: str, client: TestClient, on: None, preparing: FakeAgentProvider) -> None:  # noqa: F811
    preparing.json_replies[quote_reading.QUOTE_TASK] = reply
    answer = send(client)
    assert answer.status_code == 422 and answer.json() == {"detail": preparations.NOTHING_READ}
    # A scan: no text, so the model is not asked at all.
    asked = len(preparing.json_prompts)
    scan = send(client, pdf(), "scan.pdf")
    assert scan.status_code == 422 and scan.json() == {"detail": preparations.NOTHING_READ}
    assert len(preparing.json_prompts) == asked


def test_without_a_provider_the_agent_cannot_be_reached(client: TestClient, on: None) -> None:  # noqa: F811
    answer = send(client)
    assert answer.status_code == 503 and answer.json() == {"detail": UNREACHABLE}


def test_a_failure_of_the_provider_is_503_and_its_words_are_not_logged(
        client: TestClient, on: None, preparing: FakeAgentProvider,  # noqa: F811
        caplog: pytest.LogCaptureFixture) -> None:
    preparing.json_replies[quote_reading.QUOTE_TASK] = RuntimeError("Thermal label printer, said the provider")
    answer = send(client)
    assert answer.status_code == 503 and answer.json() == {"detail": UNREACHABLE}
    assert "RuntimeError" in caplog.text and "said the provider" not in caplog.text


# ── the quote that comes with a preparation ─────────────────────────────────

def test_a_request_without_a_quote_is_taken_as_before(live: TestClient, temp_output_dir: Path) -> None:  # noqa: F811
    assert "quote" not in BODY and ask(live).status_code == 202
    result(live)
    assert store.load(temp_output_dir, REF).request["quote"] is None
    assert ask(live, quote=None).status_code == 202


def test_the_quote_reaches_the_brief() -> None:
    brief = PreparationRequest(**{**BODY, "quote": QUOTE}).brief()
    assert (brief.quote.vendor, brief.quote.number, brief.quote.date) == ("Sample Vendor, Inc.", "Q-1001", "12/01/2026")
    assert [(item.description, item.part_number, item.manufacturer, item.quantity, str(item.unit_price))
            for item in brief.quote.items] == [("Thermal label printer", "ZD421", "Zebra", 2, "395.00"),
                                               ("Label rolls, case", None, None, 1, "25.00")]
    assert str(brief.quote.total()) == "815.00"
    assert brief.quote.changed is False
    assert PreparationRequest(**{**BODY, "quote": {**QUOTE, "changed": True}}).brief().quote.changed is True


def test_a_quote_is_kept_as_one_line_each_and_what_is_blank_is_none() -> None:
    sent = {"vendor": "  Sample\x0bVendor,\n Inc. ", "number": " ", "items": [
        {"description": " Thermal\tlabel  printer ", "part_number": "", "unit_price": "$1,395.5"}]}
    quote = PreparationRequest(**{**BODY, "quote": sent}).brief().quote
    assert (quote.vendor, quote.number, quote.date) == ("Sample Vendor, Inc.", None, None)
    assert (quote.items[0].description, quote.items[0].part_number, quote.items[0].quantity) == (
        "Thermal label printer", None, 1)
    assert str(quote.items[0].unit_price) == "1395.50"


@pytest.mark.parametrize("quote", [
    {**QUOTE, "items": []}, {"vendor": "Sample Vendor, Inc."}, {**QUOTE, "items": [ITEM] * 51},
    {**QUOTE, "vendor": "v" * 121}, {**QUOTE, "number": "n" * 101}, {**QUOTE, "date": "d" * 41},
    {**QUOTE, "vendor": 7}, "a quote", ["a quote"], {**QUOTE, "changed": "yes"}, {**QUOTE, "changed": 1},
    {**QUOTE, "items": [{**ITEM, "description": "  "}]}, {**QUOTE, "items": [{**ITEM, "description": "d" * 201}]},
    {**QUOTE, "items": [{**ITEM, "part_number": "n" * 121}]},
    {**QUOTE, "items": [{**ITEM, "unit_price": "0"}]}, {**QUOTE, "items": [{**ITEM, "unit_price": "0.004"}]},
    {**QUOTE, "items": [{**ITEM, "unit_price": "-5"}]}, {**QUOTE, "items": [{**ITEM, "unit_price": "five"}]},
    {**QUOTE, "items": [{**ITEM, "unit_price": "1e12"}]}, {**QUOTE, "items": [{**ITEM, "unit_price": 2e9}]},
    {**QUOTE, "items": [{**ITEM, "unit_price": None}]},
    {**QUOTE, "items": [{"description": "No price"}]},
    {**QUOTE, "items": [{**ITEM, "quantity": 0}]}, {**QUOTE, "items": [{**ITEM, "quantity": "2"}]},
    {**QUOTE, "items": [{**ITEM, "quantity": 1.5}]}, {**QUOTE, "items": [{**ITEM, "quantity": 1_000_001}]},
])
def test_a_quote_that_is_not_one_is_refused_and_nothing_is_asked_for(
        quote: object, live: TestClient, temp_output_dir: Path) -> None:  # noqa: F811
    assert ask(live, quote=quote).status_code == 422
    assert store.load(temp_output_dir, REF) is None


def test_a_preparation_with_a_quote_answers_with_the_quotes_items_and_prices(
        live: TestClient, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:  # noqa: F811
    preparing.json_replies["Task: read a purchase request"] = json.dumps(READ)
    mandatory_replies(preparing)
    assert ask(live, quote=QUOTE).status_code == 202
    body = result(live)
    assert body["status"] == "ready"
    assert body["answers"]["items"] == [
        {"description": "Thermal label printer", "part_number": "ZD421", "quantity": "2", "unit_price": "395.00",
         "link": ""},
        {"description": "Label rolls, case", "part_number": "", "quantity": "1", "unit_price": "25.00", "link": ""}]
    assert body["answers"]["price_sources"] == [
        {"source": "Sample Vendor Inc quote Q-1001 (no website)", "type": "Open market", "price": "815.00",
         "link": "", "chosen": ""}]
    assert any(flag["kind"] == "note" and flag["text"].startswith("The items, their quantities and their prices "
                                                                 "are taken from the quote the requestor uploaded")
               for flag in body["flags"])


@pytest.mark.parametrize(("sent", "kept"), [
    ({"period_start": "2027-01-01", "period_end": "2027-12-31"}, ("2027-01-01", "2027-12-31")),
    ({"period_start": " 2027-01-01 ", "period_end": "2027-12-31"}, ("2027-01-01", "2027-12-31")),
    ({}, (None, None)), ({"period_start": None, "period_end": None}, (None, None)),
    ({"period_start": "", "period_end": ""}, (None, None)),
    ({"period_start": "2027-01-01"}, (None, None)),                              # half a period is none
    ({"period_start": "2027-12-31", "period_end": "2027-01-01"}, (None, None)),  # nor is one that ends first
])
def test_a_quotes_period_of_performance_is_taken_whole_and_never_reaches_a_prompt(sent: dict, kept: tuple) -> None:
    quote = PreparationRequest(**{**BODY, "quote": {**QUOTE, **sent}}).brief().quote
    assert (quote.period_start, quote.period_end) == kept


@pytest.mark.parametrize("day", ["01/01/2027", "2027-02-30", "soon", 20270101])
def test_a_period_that_is_no_date_is_refused(day: object, client: TestClient, on: None) -> None:  # noqa: F811
    sent = {**BODY, "quote": {**QUOTE, "period_start": day, "period_end": "2027-12-31"}}
    assert client.post("/api/service/preparations", json=sent, headers=TOKEN).status_code == 422
