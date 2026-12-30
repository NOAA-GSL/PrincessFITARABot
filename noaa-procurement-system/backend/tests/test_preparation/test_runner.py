"""The whole preparation: steps 1 to 7, the shared time limit, failures and notes."""
import asyncio
import json
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient

from app.api.routes import packages as packages_route
from app.config import get_settings
from app.estimates import store as estimate_store
from app.llm.base import SearchCitation, SearchResult, SearchSupport
from app.main import app
from app.models.estimate import Estimate, EstimateLine, PriceSource
from app.models.package import PackageGenerateRequest
from app.preparation import itemise, mandatory, reading, reasonable, runner, store, vendor
from app.preparation.models import (
    NO_SEARCH,
    PARTLY_TIMED_OUT,
    STOPPED,
    TIMED_OUT,
    UNREACHABLE,
    Brief,
    Preparation,
    Quote,
    StepRecord,
    now_iso,
)
from app.research import runner as research_runner
from tests import faults
from tests.conftest import FakeAgentProvider, FillerSpy, grounded_reply

REF = "PROC-2026-0007"
WHAT = "A label printer for the mail room"
BRIEF = Brief(
    what=WHAT, why="The old one failed.", estimated_cost="420.00",
    prohibited_items=("Food or bottled water", "Entertainment, gifts or awards"),
    extra_approvals=(("training", "Training course"), ("atypical", "Atypical expense")),
)
ITEM = {"description": "Thermal label printer", "manufacturer": "Zebra", "part_number": "ZD421", "quantity": 1}
ITEMS_REPLY = json.dumps({"items": [ITEM]})
READ = {
    "kind": "supplies", "kind_reason": "A product, not a service.",
    "is_it": True, "is_it_reason": "A printer is IT hardware.",
    "is_property": False, "is_property_reason": "Under $5,000 and not a sensitive item.",
    "is_office_supplies": False, "is_it_hardware": True,
    "prohibited": [], "extra_approvals": [],
}
NOT_IT = {**READ, "is_it": False, "is_it_reason": "A stapler is not IT.", "is_it_hardware": False}
NOTHING = "No reliable price found."
# The card set of forms, with and without Section 508.
CARD_FORMS = ["create_package_summary", "fill_it_compliance_checklist", "fill_statement_of_need"]
CARD_FORMS_IT = sorted([*CARD_FORMS, "fill_section_508"])
ABILITYONE, UNICOR, CSP = (mandatory.RULES_BY_KEY[key] for key in ("abilityone", "unicor", "csp"))
NO_PRICE_ON_UNICOR = mandatory.outcome_sentence("UNICOR", 1, 0)
NO_PRICE_ON_ABILITYONE = mandatory.outcome_sentence("AbilityOne", 1, 0)
# GSA Advantage counts as market research for every purchase that is not office supplies. A web search does not
# see its listings, so it is not searched for: the requestor is sent there.
GSA_ADVANTAGE_DIRECT = mandatory.not_searchable_sentence(mandatory.RULES_BY_KEY["gsa_advantage"])
# CSP Enterprises is not searched for: for IT hardware the requestor is sent to its ordering portal.
CSP_ON_ITS_PORTAL = mandatory.not_searchable_sentence(CSP)


def searched_and_found_nothing(name: str) -> SearchResult:
    """As the search service reports a search for the source that gave no price."""
    return SearchResult(text=NOTHING, search_queries=[f"{name} price"])


def mandatory_replies(provider: FakeAgentProvider, **found: SearchResult | Exception) -> None:
    """Script the mandatory sources that are searched for: nothing found, unless ``found`` gives a reply.

    Set before any item's needle: a mandatory-source prompt holds the item
    too, and the first needle that matches a prompt answers it.
    """
    assert set(found) <= {"gsa_os4", "abilityone", "unicor"}, "CSP Enterprises and GSA Advantage are not searched for"
    for key, name in (("gsa_os4", "GSA OS4"), ("abilityone", "AbilityOne"), ("unicor", "UNICOR")):
        said = mandatory.RULES_BY_KEY[key].said
        provider.replies[f"Mandatory source to check: {name}"] = found.get(key, searched_and_found_nothing(said))


def answer_everything(provider: FakeAgentProvider, read: dict = READ) -> None:
    """Good answers for every step: two research prices, and AbilityOne lists the item."""
    provider.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    provider.json_replies[reading.READ_TASK] = json.dumps(read)
    mandatory_replies(provider, abilityone=grounded_reply(("AbilityOne", "abilityone.gov", 395.0)))
    provider.replies["Thermal label printer"] = grounded_reply(
        ("GSA Advantage", "gsaadvantage.gov", 389.0), ("CDW-G", "cdwg.com", 412.5))


def write_intake(output_dir: Path, **fields: object) -> Path:
    path = output_dir / "sessions" / f"intake-{REF}.json"
    path.write_text(json.dumps({
        "id": REF, "status": "draft", "created_at": "2026-12-07T00:00:00", "updated_at": "2026-12-07T00:00:00",
        "requisition_number": REF, "procurement_name": WHAT, "contract_type": "FFP",
        "requirement_kind": "supply", "requirement_kind_reason": "No service period or service terms found.",
        "is_it_purchase": None, "is_sole_source": False, "checklist_provided": {},
        "purchase_path": "micropurchase", "owner_email": "pat.lee@noaa.gov", **fields,
    }))
    return path


def read_intake(output_dir: Path) -> dict:
    return json.loads((output_dir / "sessions" / f"intake-{REF}.json").read_text())


def write_pending(output_dir: Path, run_id: str = "run-1", started_at: str | None = None) -> None:
    store.mutate(output_dir, REF, lambda current: Preparation(
        intake_id=REF, run_id=run_id, status="pending", started_at=started_at or now_iso(), request={}))


async def run(output_dir: Path, run_id: str = "run-1", brief: Brief = BRIEF) -> Preparation:
    await runner.run(output_dir, REF, run_id, brief)
    prep = store.load(output_dir, REF)
    assert prep is not None
    return prep


def notes(prep: Preparation) -> list[str]:
    return [flag["text"] for flag in prep.result["flags"] if flag["kind"] == "note"]


def outcomes(prep: Preparation) -> dict[str, str | None]:
    return {record.step: record.outcome for record in prep.steps}


def package(output_dir: Path) -> dict:
    return json.loads((output_dir / "packages" / f"pkg-{REF}" / "package.json").read_text())


def limit(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    monkeypatch.setattr(get_settings(), "PREPARATION_TIMEOUT_SECONDS", seconds)


class LoopClock:
    """Makes the event loop's time pass at once: a wait runs out without anything having waited.

    The run's own shares of the time limit are counted on another clock
    (time.monotonic), so they are as long as the limit says; ``jump`` then
    ends whichever of its waits are shorter than the jump.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._loop = asyncio.get_running_loop()
        self._ahead = 0.0
        real = self._loop.time
        monkeypatch.setattr(self._loop, "time", lambda: real() + self._ahead)

    def jump(self, seconds: float) -> None:
        """From any thread. The time passes once the loop has gone round: what is running now is waiting by then."""
        self._loop.call_soon_threadsafe(self._pass, seconds)

    def _pass(self, seconds: float) -> None:
        self._ahead += seconds


# With a limit of LIMIT seconds: past the wait for the forms and short of the end of the run; past both.
LIMIT = 1000
PAST_THE_FORMS, PAST_THE_RUN = 975, 5000


class HeldForms:
    """The forms of a run, held up on their thread until the test lets them go.

    With ``at_last_document`` (the fake filler) they are held when the
    package has been started and all but its last document made; without,
    before anything of the package has been started. ``on_start`` is called
    on that thread once it is held; ``fails`` is raised when it is let go.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, on_start: Callable[[], None] | None = None, *,
                 at_last_document: FillerSpy | None = None, fails: Exception | None = None) -> None:
        self.started, self._release = threading.Event(), threading.Event()
        self._on_start, self._fails = on_start, fails
        if at_last_document is not None:
            at_last_document.before["create_package_summary"] = self._hold
            return
        generate = runner._generate

        def held_up(intake_id: str, run_id: str) -> str:
            self._hold()
            return generate(intake_id, run_id)

        monkeypatch.setattr(runner, "_generate", held_up)

    def _hold(self) -> None:
        self.started.set()
        if self._on_start:
            self._on_start()
        assert self._release.wait(20), "the test never let the forms go"
        if self._fails:
            raise self._fails

    def finish(self) -> None:
        """Let them go, and come back when their thread has ended."""
        self._release.set()
        runner.shut_down()
        runner.start()


def folder(output_dir: Path) -> list[str]:
    return sorted(path.name for path in (output_dir / "packages" / f"pkg-{REF}").iterdir())


class SlowSearches(FakeAgentProvider):
    """Searches whose prompt holds ``slow`` (every one, when it is empty) never come back in time."""
    slow = ""

    async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
        if self.slow in prompt:
            self.prompts.append(prompt)
            await asyncio.sleep(30)
        return await super().search(prompt, http_timeout_seconds=http_timeout_seconds)


@pytest.fixture
def slow_searches(monkeypatch: pytest.MonkeyPatch) -> SlowSearches:
    provider = SlowSearches()
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: provider)
    return provider


@pytest.fixture
def ready_to_run(temp_output_dir: Path, example_defaults: Path) -> Path:
    """An intake as the workflow app's request leaves it, and a preparation asked for just now."""
    write_intake(temp_output_dir)
    write_pending(temp_output_dir)
    return temp_output_dir


def test_tests_never_get_a_real_provider() -> None:
    assert runner.get_provider() is None


# ── everything found ─────────────────────────────────────────────────────────

async def test_everything_found(ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and prep.message is None and prep.finished_at
    result = prep.result
    assert set(result) == {"schema", "answers", "reasons", "sources", "flags", "model", "prepared_at", "sample"}
    assert result["schema"] == 1 and result["model"] == "fake-model" and result["sample"] is False
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", result["prepared_at"])
    unicor_sentence = NO_PRICE_ON_UNICOR
    statement = (
        "3 sources with a website priced the item, from $389.00 to $412.50. "
        "AbilityOne (abilityone.gov) at $395.00 is suggested because it is a mandatory source. "
        f"{CSP_ON_ITS_PORTAL} AbilityOne lists the item with a price (checked by web search). {unicor_sentence} "
        f"{GSA_ADVANTAGE_DIRECT}"
    )
    assert result["answers"] == {
        "purchase_kind": "Supplies", "is_it": "Yes", "sec508": "Yes", "is_property": "No", "extra_approvals": [],
        "items": [{"description": "Thermal label printer", "part_number": "ZD421", "quantity": "1",
                   "unit_price": "400.75", "link": "https://gsaadvantage.gov/"}],
        "price_sources": [
            {"source": "GSA Advantage (gsaadvantage.gov)", "type": "GSA", "price": "389.00",
             "link": "https://gsaadvantage.gov/", "chosen": ""},
            {"source": "CDW-G (cdwg.com)", "type": "Open market", "price": "412.50",
             "link": "https://cdwg.com/", "chosen": ""},
            {"source": "AbilityOne (abilityone.gov)", "type": "Mandatory source", "price": "395.00",
             "link": "https://abilityone.gov/", "chosen": "Yes"},
        ],
        "vendor_website": "https://abilityone.gov/", "third_party": "No",
        "price_reasonable": statement,
    }
    assert result["reasons"] == {"purchase_kind": "A product, not a service.",
                                 "is_it": "A printer is IT hardware.",
                                 "is_property": "Under $5,000 and not a sensitive item.",
                                 "third_party": runner.THIRD_PARTY_REASON}
    assert result["sources"] == [
        {"title": "GSA Advantage (gsaadvantage.gov)", "url": "https://gsaadvantage.gov/"},
        {"title": "CDW-G (cdwg.com)", "url": "https://cdwg.com/"},
        {"title": "AbilityOne (abilityone.gov)", "url": "https://abilityone.gov/"},
    ]
    # The purchase is IT hardware, so CSP Enterprises applies. It is not searched for: the requestor is sent
    # to its ordering portal, as the workflow app shows it, a note among the flags. The search for UNICOR
    # found no price, and that is said. AbilityOne is no vendor's registered name: nothing was asked of SAM.gov,
    # and of a mandatory source's own site nothing is said of Section 889 either.
    assert result["flags"] == [{"kind": "note", "text": CSP_ON_ITS_PORTAL}, {"kind": "note", "text": unicor_sentence},
                               {"kind": "note", "text": GSA_ADVANTAGE_DIRECT}]
    assert outcomes(prep)["sec889"] == "skipped"
    assert "sec889" not in result["answers"]
    assert CSP_ON_ITS_PORTAL == (
        "CSP Enterprises was not checked as a mandatory source: its prices for government buyers are on its "
        "ordering portal behind a sign-in (https://doc.csporders.com/), which a web search cannot see. Check the "
        "price there or use a CSP Enterprises quote, and have CSP Enterprises confirm the price before ordering.")
    assert len(CSP_ON_ITS_PORTAL) <= runner.MAX_FLAG_TEXT
    assert not any("CSP" in prompt or "csp" in prompt for prompt in preparing.prompts)
    assert "cspenterprises" not in json.dumps(result)
    assert [(s.step, s.outcome) for s in prep.steps] == [
        ("itemise", "ok"), ("read", "ok"), ("research", "ok"), ("mandatory", "ok"),
        ("vendor", "ok"), ("sec889", "skipped"), ("reasonable", "ok"), ("forms", "ok")]
    assert all(s.started_at and s.finished_at for s in prep.steps)
    # Step 7: the card set for an IT purchase, because the reading was written into the intake.
    assert sorted(fake_filler.calls) == CARD_FORMS_IT
    made = package(ready_to_run)
    assert made["status"] == "completed" and made["purchase_path"] == "micropurchase"
    intake = read_intake(ready_to_run)
    assert intake["is_it_purchase"] is True
    assert (intake["requirement_kind"], intake["requirement_kind_reason"]) == ("supply", "A product, not a service.")


async def test_the_result_is_what_the_workflow_app_reads(ready_to_run: Path, preparing: FakeAgentProvider,
                                                         fake_filler: FillerSpy) -> None:
    read = {**READ, "prohibited": [2], "extra_approvals": ["atypical"]}
    answer_everything(preparing, read)
    preparing.replies["Thermal label printer"] = grounded_reply(("Amazon", "amazon.com", 300.0))
    mandatory_replies(preparing)
    result = (await run(ready_to_run)).result
    assert result["sample"] is False
    assert all(isinstance(flag, dict) and isinstance(flag["kind"], str) and isinstance(flag["text"], str)
               and 0 < len(flag["text"]) <= 500 for flag in result["flags"])
    assert all(source["url"].startswith(("http://", "https://")) for source in result["sources"])
    # An extra approval carries the key as it was sent, and the same key is among the answers.
    assert {"kind": "extra_approval", "key": "atypical",
            "text": "This may need an extra approval: Atypical expense."} in result["flags"]
    assert result["answers"]["extra_approvals"] == ["atypical"]
    assert {"kind": "prohibited",
            "text": "This may include a prohibited item: Entertainment, gifts or awards."} in result["flags"]
    # A marketplace as the suggested vendor is a warning, and the answer says so.
    assert result["answers"]["third_party"] == "Yes" and "third_party" not in result["reasons"]
    assert {"kind": "third_party", "text": "The suggested vendor's site is Amazon Marketplace, where other sellers "
            "sell or payment is taken for them. Check who the seller is before buying."} in result["flags"]
    assert not [flag for flag in result["flags"] if "marketplace or payment processor" in flag["text"]]
    # Fields this build does not prepare are left for the requestor.
    for left_out in ("vendor_contact", "sec508_standards", "third_party_processor", "third_party_why",
                     "green", "green_why"):
        assert left_out not in result["answers"]
    # The Section 889 tick is the agent's only on a clean single match in SAM.gov (see test_sec889). Here the
    # source is on a marketplace, whose seller is not known: nothing is looked up under the marketplace's name,
    # the tick is left out, a note says why, and no flag is of a kind the app does not know.
    assert "sec889" not in result["answers"] and "sec889" not in result["reasons"]
    assert runner.SEC889_ON_A_MARKETPLACE.format(site="amazon.com") in [
        flag["text"] for flag in result["flags"] if flag["kind"] == "note"]
    assert {flag["kind"] for flag in result["flags"]} <= {"prohibited", "third_party", "sec889", "extra_approval",
                                                          "note"}
    assert json.loads(json.dumps(result)) == result


async def test_nothing_a_model_wrote_is_logged(ready_to_run: Path, preparing: FakeAgentProvider,
                                               fake_filler: FillerSpy, caplog: pytest.LogCaptureFixture) -> None:
    answer_everything(preparing)
    preparing.json_replies[reading.READ_TASK] = "not json at all, says the model"
    with caplog.at_level("DEBUG"):
        prep = await run(ready_to_run)
    assert prep.status == "ready"
    for written in ("Thermal", "Zebra", "ZD421", "says the model", "CDW", "lists it at", WHAT, "pat.lee"):
        assert written not in caplog.text, written


# ── the IT answer ────────────────────────────────────────────────────────────

async def test_a_settled_it_answer_is_kept_and_the_reading_is_a_note(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    write_intake(temp_output_dir, is_it_purchase=False)
    write_pending(temp_output_dir)
    answer_everything(preparing, NOT_IT)
    prep = await run(temp_output_dir, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=True))
    answers = prep.result["answers"]
    assert (answers["is_it"], answers["sec508"]) == ("Yes", "Yes")
    assert prep.result["reasons"]["is_it"] == runner.IT_SETTLED_REASON
    assert ("A person answered that this is an IT purchase, and that answer is kept. The agent's own reading "
            "was that it is not an IT purchase. Check the answer.") in notes(prep)
    assert read_intake(temp_output_dir)["is_it_purchase"] is True
    assert "fill_section_508" in fake_filler.calls


async def test_a_settled_not_it_is_kept_too(ready_to_run: Path, preparing: FakeAgentProvider,
                                            fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=False))
    answers = prep.result["answers"]
    assert (answers["is_it"], answers["sec508"]) == ("No", "Not applicable")
    assert runner.IT_DISAGREES.format(settled="not an IT", read="an IT") in notes(prep)
    assert read_intake(ready_to_run)["is_it_purchase"] is False
    assert sorted(fake_filler.calls) == CARD_FORMS


async def test_a_settled_answer_the_reading_agrees_with_raises_no_note(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=True))
    assert not [text for text in notes(prep) if "A person answered" in text]


async def test_an_unsettled_it_answer_is_the_reading_whatever_the_intake_held(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    # The workflow app's own intake call sends "not IT" while the question is unanswered.
    write_intake(temp_output_dir, is_it_purchase=False)
    write_pending(temp_output_dir)
    answer_everything(preparing)
    prep = await run(temp_output_dir)
    assert prep.result["answers"]["is_it"] == "Yes"
    assert read_intake(temp_output_dir)["is_it_purchase"] is True
    assert "fill_section_508" in fake_filler.calls


async def test_unsettled_and_not_read_leaves_the_intake_and_the_answer_alone(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    write_intake(temp_output_dir, is_it_purchase=True)
    write_pending(temp_output_dir)
    answer_everything(preparing)
    preparing.json_replies[reading.READ_TASK] = "not json"
    prep = await run(temp_output_dir)
    answers = prep.result["answers"]
    for left_out in ("is_it", "sec508", "is_property", "extra_approvals"):
        assert left_out not in answers
    assert runner.NOT_READ in notes(prep)
    assert read_intake(temp_output_dir)["is_it_purchase"] is True


async def test_settled_and_not_read_gives_the_settled_answer_only(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    preparing.json_replies[reading.READ_TASK] = RuntimeError("down")
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=True))
    answers = prep.result["answers"]
    assert (answers["is_it"], answers["sec508"]) == ("Yes", "Yes") and "is_property" not in answers
    assert runner.NOT_READ_IT_SETTLED in notes(prep) and runner.NOT_READ not in notes(prep)
    assert read_intake(ready_to_run)["is_it_purchase"] is True
    # Settled as IT, whether it is hardware is still not known: what to do if CSP Enterprises applies is said.
    assert mandatory.not_read_sentence() in notes(prep)


async def test_settled_as_not_it_and_not_read_says_nothing_of_csp_enterprises(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    """The source for IT hardware cannot apply to a purchase a person has answered is not IT."""
    answer_everything(preparing)
    preparing.json_replies[reading.READ_TASK] = RuntimeError("down")
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=False))
    assert runner.NOT_READ_IT_SETTLED in notes(prep)
    assert "GSA OS4 was not checked: the purchase could not be read." in notes(prep)
    assert "GSA OS4 was not checked: the purchase could not be read." in prep.result["answers"]["price_reasonable"]
    assert "CSP" not in json.dumps(prep.result) and "csporders" not in json.dumps(prep.result)


async def test_settled_as_not_it_and_read_as_it_hardware_says_nothing_of_csp_enterprises(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    """The person's answer wins: "is_it: No" is not read beside a sentence about the source for IT hardware."""
    assert READ["is_it_hardware"] is True
    answer_everything(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=False))
    assert prep.result["answers"]["is_it"] == "No"
    # That the reading differs is still said, in the note about the IT answer itself.
    assert runner.IT_DISAGREES.format(settled="not an IT", read="an IT") in notes(prep)
    assert "CSP" not in json.dumps(prep.result) and "csporders" not in json.dumps(prep.result)
    # Answered "Yes", or by nobody, the reading has the requestor sent to the portal as before.
    for settled in (True, None):
        write_pending(ready_to_run)
        prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00",
                                                   is_it_purchase=settled))
        assert CSP_ON_ITS_PORTAL in notes(prep)


async def _hangs(provider: object, found: object, lines: object, *, time_limit: float | None = None,
                 is_it: bool | None = None) -> mandatory.MandatoryResult:
    """A check of the mandatory sources that does not end by itself: the run has to stop it."""
    await asyncio.sleep(30)
    raise AssertionError("never reached")


@pytest.mark.parametrize("read", [False, True], ids=["not read", "read as IT hardware"])
async def test_settled_as_not_it_says_nothing_of_csp_enterprises_when_the_run_itself_stops_the_check(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, read: bool) -> None:
    """The run then says of the sources what the check would have: it is given the person's answer too."""
    limit(monkeypatch, 4)
    monkeypatch.setattr(runner, "SEARCH_BY", 0.15)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.05)
    monkeypatch.setattr(mandatory, "check", _hangs)
    answer_everything(preparing)
    if not read:
        preparing.json_replies[reading.READ_TASK] = RuntimeError("down")
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=False))
    assert prep.status == "ready" and outcomes(prep)["mandatory"] == "error:TimeoutError"
    assert "AbilityOne and UNICOR were not checked: the check ran out of time." in notes(prep)
    assert ("GSA OS4 was not checked: the purchase could not be read." in notes(prep)) is (not read)
    assert "CSP" not in json.dumps(prep.result) and "csporders" not in json.dumps(prep.result)


async def test_not_settled_and_not_read_still_says_what_to_do_about_csp_enterprises_when_the_run_stops_the_check(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 4)
    monkeypatch.setattr(runner, "SEARCH_BY", 0.15)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.05)
    monkeypatch.setattr(mandatory, "check", _hangs)
    answer_everything(preparing)
    preparing.json_replies[reading.READ_TASK] = RuntimeError("down")
    prep = await run(ready_to_run)
    assert mandatory.not_read_sentence() in notes(prep) and "CSP Enterprises" in mandatory.not_read_sentence()


async def test_hardware_is_it_when_nobody_settled_it(ready_to_run: Path, preparing: FakeAgentProvider,
                                                     fake_filler: FillerSpy) -> None:
    answer_everything(preparing, {**READ, "is_it": False, "is_it_reason": "Not software."})
    prep = await run(ready_to_run)
    assert prep.result["answers"]["is_it"] == "Yes"
    # Not the model's reason for "not IT".
    assert prep.result["reasons"]["is_it"] == runner.IT_HARDWARE_REASON
    assert read_intake(ready_to_run)["is_it_purchase"] is True


async def test_a_person_s_kind_on_the_intake_is_kept(temp_output_dir: Path, example_defaults: Path,
                                                     preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    # A kind with no reason was chosen by a person.
    write_intake(temp_output_dir, requirement_kind="service", requirement_kind_reason=None)
    write_pending(temp_output_dir)
    answer_everything(preparing)
    await run(temp_output_dir)
    intake = read_intake(temp_output_dir)
    assert (intake["requirement_kind"], intake["requirement_kind_reason"]) == ("service", None)


# ── little or nothing found ──────────────────────────────────────────────────

async def test_nothing_found(ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    preparing.json_replies[reading.READ_TASK] = json.dumps(READ)
    # A bare nothing-found reply: nothing shows that a search for the source ran.
    preparing.replies[mandatory.MANDATORY_TASK] = SearchResult(text=NOTHING)
    prep = await run(ready_to_run)
    assert prep.status == "ready"
    answers = prep.result["answers"]
    assert answers["items"] == [{"description": "Thermal label printer", "part_number": "ZD421",
                                 "quantity": "1", "unit_price": "", "link": ""}]
    for missing in ("price_sources", "vendor_website", "third_party", "price_reasonable"):
        assert missing not in answers
    assert prep.result["sources"] == []
    assert notes(prep) == [
        runner.NO_PRICE.format(item="Thermal label printer"),
        CSP_ON_ITS_PORTAL,
        "AbilityOne could not be confirmed either way by web search; check AbilityOne directly.",
        "UNICOR could not be confirmed either way by web search; check UNICOR directly.",
        GSA_ADVANTAGE_DIRECT,
        runner.NO_STATEMENT, runner.NO_PACKAGE,
    ]
    assert not [text for text in notes(prep) if "does not list" in text or "found no price" in text]
    assert [(s.step, s.outcome) for s in prep.steps][2:] == [
        ("research", "no_answer"), ("mandatory", "no_answer"), ("vendor", "skipped"), ("sec889", "skipped"),
        ("reasonable", "skipped"), ("forms", "skipped")]
    assert fake_filler.calls == []


async def test_earlier_forms_are_pointed_out(ready_to_run: Path, preparing: FakeAgentProvider,
                                             fake_filler: FillerSpy) -> None:
    pkg = ready_to_run / "packages" / f"pkg-{REF}"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"id": f"pkg-{REF}", "intake_id": REF, "status": "completed"}))
    prep = await run(ready_to_run)
    assert notes(prep)[-2:] == [runner.NO_PACKAGE, runner.OLD_PACKAGE]


async def test_a_package_that_failed_earlier_is_not_called_stored_forms(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    pkg = ready_to_run / "packages" / f"pkg-{REF}"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"id": f"pkg-{REF}", "intake_id": REF, "status": "failed"}))
    prep = await run(ready_to_run)
    assert runner.OLD_PACKAGE not in notes(prep)


async def test_some_steps_failing(ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = RuntimeError("down")
    preparing.json_replies[reading.READ_TASK] = "not json"
    mandatory_replies(preparing)
    preparing.replies["label printer"] = grounded_reply(("GSA Advantage", "gsaadvantage.gov", 389.0))
    prep = await run(ready_to_run)
    assert prep.status == "ready"
    assert prep.result["answers"] == {
        "purchase_kind": "Supplies",
        "items": [{"description": WHAT, "part_number": "", "quantity": "1",
                   "unit_price": "389.00", "link": "https://gsaadvantage.gov/"}],
        "price_sources": [{"source": "GSA Advantage (gsaadvantage.gov)", "type": "GSA", "price": "389.00",
                           "link": "https://gsaadvantage.gov/", "chosen": "Yes"}],
        "vendor_website": "https://gsaadvantage.gov/", "third_party": "No",
        "price_reasonable": (
            "One source with a website priced the item: GSA Advantage (gsaadvantage.gov), $389.00. "
            "GSA Advantage (gsaadvantage.gov) is suggested because it is the only source with a website that "
            f"priced the item, and it is a GSA source. "
            f"{mandatory.not_read_sentence()} "
            f"{NO_PRICE_ON_ABILITYONE} {NO_PRICE_ON_UNICOR} {GSA_ADVANTAGE_DIRECT}"),
    }
    assert prep.result["reasons"] == {"purchase_kind": reading.NO_SERVICE_WORD_REASON,
                                      "third_party": runner.THIRD_PARTY_REASON}
    assert notes(prep) == [runner.ITEMS_GUESSED, runner.NOT_READ, mandatory.not_read_sentence(),
                           NO_PRICE_ON_ABILITYONE, NO_PRICE_ON_UNICOR, GSA_ADVANTAGE_DIRECT]
    assert [(s.step, s.outcome) for s in prep.steps][:2] == [("itemise", "error:RuntimeError"), ("read", "no_answer")]
    # Not read and not settled, so the intake's IT answer stays unset and the package is the non-IT card set.
    assert read_intake(ready_to_run)["is_it_purchase"] is None
    assert sorted(fake_filler.calls) == CARD_FORMS


async def test_the_model_unreachable_for_every_step(ready_to_run: Path, preparing: FakeAgentProvider,
                                                    fake_filler: FillerSpy) -> None:
    preparing.json_replies[""] = RuntimeError("down")
    preparing.replies[""] = RuntimeError("down")
    prep = await run(ready_to_run)
    assert (prep.status, prep.message, prep.result) == ("failed", UNREACHABLE, None)
    assert [(s.step, s.outcome) for s in prep.steps] == [
        ("itemise", "error:RuntimeError"), ("read", "error:RuntimeError"),
        ("research", "error:ResearchFailed"), ("mandatory", "error:RuntimeError")]
    assert fake_filler.calls == []


async def test_no_provider_or_no_search(ready_to_run: Path, monkeypatch: pytest.MonkeyPatch,
                                        agent_provider: FakeAgentProvider) -> None:
    prep = await run(ready_to_run)                                   # conftest: no provider
    assert (prep.status, prep.message, prep.steps) == ("failed", NO_SEARCH, [])
    agent_provider.supports_search = False
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: agent_provider)
    write_pending(ready_to_run, "run-2")
    prep = await run(ready_to_run, "run-2")
    assert (prep.status, prep.message) == ("failed", NO_SEARCH)
    assert agent_provider.all_prompts() == []


async def test_more_items_than_the_limit(ready_to_run: Path, preparing: FakeAgentProvider,
                                         monkeypatch: pytest.MonkeyPatch, fake_filler: FillerSpy) -> None:
    monkeypatch.setattr(get_settings(), "PREPARATION_MAX_ITEMS", 2)
    preparing.json_replies[itemise.ITEMISE_TASK] = json.dumps(
        {"items": [{"description": f"Item {n}"} for n in range(3)]})
    prep = await run(ready_to_run)
    assert [i["description"] for i in prep.result["answers"]["items"]] == ["Item 0", "Item 1"]
    assert runner.TOO_MANY.format(named=3, kept=2) in notes(prep)


async def test_the_estimate_is_replaced(ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    estimate_store.mutate(ready_to_run, REF, lambda current: Estimate(
        intake_id=REF, lines=[EstimateLine(id="old", description="Old item")],
        created_at="2026-12-01T00:00:00+00:00", updated_at="2026-12-01T00:00:00+00:00"))
    answer_everything(preparing)
    await run(ready_to_run)
    estimate = estimate_store.load(ready_to_run, REF)
    assert [line.description for line in estimate.lines] == ["Thermal label printer"]
    assert estimate.created_at == "2026-12-01T00:00:00+00:00"
    # Mandatory-source prices are price sources only: the estimate holds the research's.
    assert sorted(source.unit_price for source in estimate.lines[0].sources) == [389.0, 412.5]


# ── what only a model sees ───────────────────────────────────────────────────

async def test_only_the_item_reaches_a_search(ready_to_run: Path, preparing: FakeAgentProvider,
                                              fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    await run(ready_to_run)
    assert preparing.prompts
    for prompt in preparing.all_prompts():
        for private in (REF, "pat.lee", "micropurchase"):
            assert private not in prompt
    for prompt in preparing.prompts:
        assert "The old one failed." not in prompt and "420" not in prompt
    # Every mandatory-source search was given the limit that ends it before the step gives up on it.
    limits = [given for prompt, given in zip(preparing.prompts, preparing.http_timeouts, strict=True)
              if mandatory.MANDATORY_TASK in prompt]
    assert limits and set(limits) == {mandatory.SEARCH_HTTP_TIMEOUT_SECONDS}


# ── vendor, rows and notes ───────────────────────────────────────────────────

TWO_ITEMS = json.dumps({"items": [{"description": "Label printer"}, {"description": "Label rolls", "quantity": 3}]})


async def test_no_source_priced_every_item(ready_to_run: Path, preparing: FakeAgentProvider,
                                           fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = TWO_ITEMS
    preparing.json_replies[reading.READ_TASK] = json.dumps(NOT_IT)
    mandatory_replies(preparing)
    preparing.replies["Label printer"] = grounded_reply(("CDW-G", "cdwg.com", 389.0))
    preparing.replies["Label rolls"] = grounded_reply(("Uline", "uline.com", 10.0))
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    assert answers["price_sources"] == [
        {"source": "CDW-G (cdwg.com): price for 1 of the 2 items only", "type": "Open market", "price": "389.00",
         "link": "https://cdwg.com/", "chosen": ""},
        {"source": "Uline (uline.com): price for 1 of the 2 items only", "type": "Open market", "price": "30.00",
         "link": "https://uline.com/", "chosen": ""},
    ]
    assert "vendor_website" not in answers and "third_party" not in answers
    assert "third_party" not in prep.result["reasons"]
    assert vendor.partial_note(*_rows(ready_to_run)) in notes(prep)
    assert runner.NO_VENDOR.format(every="every item") in notes(prep)
    assert answers["price_reasonable"].startswith(
        "No single source with a website priced every item, so no vendor is suggested. "
        "No price for the whole purchase was found.")
    assert outcomes(prep)["vendor"] == "no_answer"
    # Every item has a price, so the forms are made all the same.
    assert outcomes(prep)["forms"] == "ok"


async def test_a_described_item_priced_by_a_chosen_product_says_so_in_a_note_and_the_statement(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = json.dumps({"items": [{"description": "Hot tub hammock"}]})
    preparing.json_replies[reading.READ_TASK] = json.dumps(NOT_IT)
    mandatory_replies(preparing)
    sentence = "Cleartub lists the Zero Gravity Spa Hammock at $478.00 per unit."
    preparing.replies["Hot tub hammock"] = SearchResult(
        text=sentence, citations=[SearchCitation(domain="cleartub.com", uri=None)],
        supports=[SearchSupport(text=sentence, citation_indices=[0])])
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    assert answers["price_sources"] == [
        {"source": "Cleartub (cleartub.com)", "type": "Open market", "price": "478.00",
         "link": "https://cleartub.com/", "chosen": "Yes"}]
    assert estimate_store.load(ready_to_run, REF).lines[0].sources[0].priced_product == "Zero Gravity Spa Hammock"
    note = vendor.fitted_note(*_rows(ready_to_run))
    assert note is not None and 'Cleartub (cleartub.com): "Zero Gravity Spa Hammock"' in note
    assert note in notes(prep)
    assert ("The price at Cleartub (cleartub.com) is of a product the price research chose to fit the item's "
            "description, which gives no manufacturer or part number; check that it is the item wanted."
            ) in answers["price_reasonable"]


def _rows(output_dir: Path) -> tuple[list[vendor.PriceRow], list[EstimateLine]]:
    lines = estimate_store.load(output_dir, REF).lines
    return vendor.build_rows(lines, []), lines


async def test_a_research_price_on_a_mandatory_sources_site_is_reconciled_with_what_its_check_found(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    preparing.json_replies[reading.READ_TASK] = json.dumps(READ)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = grounded_reply(("UNICOR", "unicor.gov", 250.0))
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    # The research found a price on unicor.gov; the check of UNICOR found none. Both are in the file, so the
    # statement says which is which: the runner hands step 6 what the check came back for.
    assert answers["price_sources"] == [{"source": "UNICOR (unicor.gov)", "type": "Open market", "price": "250.00",
                                         "link": "https://unicor.gov/", "chosen": "Yes"}]
    assert answers["price_reasonable"] == (
        "One source with a website priced the item: UNICOR (unicor.gov), $250.00. "
        "UNICOR (unicor.gov) is suggested because it is the only source with a website that priced the item. "
        "The price research found a price on unicor.gov; the mandatory-source check of UNICOR did not find it, "
        "so unicor.gov is not treated as a mandatory source here. Check UNICOR directly. "
        f"{CSP_ON_ITS_PORTAL} {NO_PRICE_ON_ABILITYONE} {NO_PRICE_ON_UNICOR} {GSA_ADVANTAGE_DIRECT}")


async def test_unicor_found_with_a_price_is_a_mandatory_source_like_the_others(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    preparing.json_replies[reading.READ_TASK] = json.dumps(READ)
    mandatory_replies(preparing, unicor=grounded_reply(("UNICOR", "unicor.gov", 405.0)))
    preparing.replies["Thermal label printer"] = grounded_reply(("CDW-G", "cdwg.com", 412.5))
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    assert answers["price_sources"] == [
        {"source": "CDW-G (cdwg.com)", "type": "Open market", "price": "412.50",
         "link": "https://cdwg.com/", "chosen": ""},
        {"source": "UNICOR (unicor.gov)", "type": "Mandatory source", "price": "405.00",
         "link": "https://unicor.gov/", "chosen": "Yes"},
    ]
    assert answers["vendor_website"] == "https://unicor.gov/"
    assert answers["price_reasonable"] == (
        "2 sources with a website priced the item, from $405.00 to $412.50. "
        "UNICOR (unicor.gov) at $405.00 is suggested because it is a mandatory source. "
        f"{CSP_ON_ITS_PORTAL} {NO_PRICE_ON_ABILITYONE} "
        f"UNICOR lists the item with a price (checked by web search). {GSA_ADVANTAGE_DIRECT}")
    assert notes(prep) == [CSP_ON_ITS_PORTAL, NO_PRICE_ON_ABILITYONE, GSA_ADVANTAGE_DIRECT]
    assert {"title": "UNICOR (unicor.gov)", "url": "https://unicor.gov/"} in prep.result["sources"]


async def test_a_research_price_on_abilityone_s_site_is_not_its_check_finding_it(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    preparing.json_replies[reading.READ_TASK] = json.dumps(READ)
    # The check's reply for AbilityOne settled nothing; the research found a price on its site.
    mandatory_replies(preparing, abilityone=SearchResult(text="It may be sold there."))
    preparing.replies["Thermal label printer"] = grounded_reply(("AbilityOne", "abilityone.gov", 250.0))
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    assert answers["price_sources"] == [
        {"source": "AbilityOne (abilityone.gov)", "type": "Open market", "price": "250.00",
         "link": "https://abilityone.gov/", "chosen": "Yes"}]
    unclear = "AbilityOne could not be confirmed either way by web search; check AbilityOne directly."
    assert answers["price_reasonable"] == (
        "One source with a website priced the item: AbilityOne (abilityone.gov), $250.00. "
        "AbilityOne (abilityone.gov) is suggested because it is the only source with a website that "
        "priced the item. The price research found a price on abilityone.gov; the mandatory-source check of "
        "AbilityOne did not confirm it, so abilityone.gov is not treated as a mandatory source here. "
        f"Check AbilityOne directly. {CSP_ON_ITS_PORTAL} {unclear} {NO_PRICE_ON_UNICOR} "
        f"{GSA_ADVANTAGE_DIRECT}")
    assert "does not list" not in answers["price_reasonable"]
    assert "named AbilityOne" not in answers["price_reasonable"]


async def test_a_research_price_on_cspenterprises_com_is_a_price_on_a_website_like_any_other(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    """CSP Enterprises' prices are on its ordering portal; cspenterprises.com is not where it is checked.

    So nothing is said of a check of CSP Enterprises that found, did not
    find or did not confirm that price: there was no such check. The row is
    an open-market one, suggested or not as any other is, and the statement
    still sends the requestor to the portal and to CSP for the price.
    """
    preparing.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    preparing.json_replies[reading.READ_TASK] = json.dumps(READ)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = grounded_reply(
        ("CSP Enterprises", "cspenterprises.com", 350.0), ("CDW-G", "cdwg.com", 412.5))
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    assert answers["price_sources"] == [
        {"source": "CSP Enterprises (cspenterprises.com)", "type": "Open market", "price": "350.00",
         "link": "https://cspenterprises.com/", "chosen": "Yes"},
        {"source": "CDW-G (cdwg.com)", "type": "Open market", "price": "412.50",
         "link": "https://cdwg.com/", "chosen": ""}]
    assert answers["price_reasonable"] == (
        "2 sources with a website priced the item, from $350.00 to $412.50. "
        "CSP Enterprises (cspenterprises.com) at $350.00 is suggested because it is the lowest price among the "
        "sources with a website that priced the item. "
        f"{CSP_ON_ITS_PORTAL} {NO_PRICE_ON_ABILITYONE} {NO_PRICE_ON_UNICOR} {GSA_ADVANTAGE_DIRECT}")
    # The price on its website is suggested, and nothing after it says that CSP Enterprises was not searched for.
    assert "not searched" not in answers["price_reasonable"]
    assert "CSP Enterprises was not checked as a mandatory source: its prices for government buyers are on its " \
        "ordering portal" in answers["price_reasonable"]
    said = json.dumps(prep.result)
    # (What is said of its Section 889 representation in SAM.gov is said of it as of any vendor suggested, and
    # is no word about a check of CSP Enterprises as a mandatory source.)
    for wrong in ("mandatory-source check of CSP", "is not treated as a mandatory source", "named CSP Enterprises",
                  "CSP Enterprises lists", "CSP Enterprises could not be confirmed", "CSP Enterprises was not found",
                  "CSP Enterprises could not be checked", "it is a mandatory source"):
        assert wrong not in said, wrong
    assert notes(prep) == [CSP_ON_ITS_PORTAL, NO_PRICE_ON_ABILITYONE, NO_PRICE_ON_UNICOR, GSA_ADVANTAGE_DIRECT,
                           runner.SEC889_NOT_READ.format(name="CSP Enterprises", why=runner.SEC889_WHY["no_key"])]
    assert not any("CSP" in prompt for prompt in preparing.prompts if mandatory.MANDATORY_TASK in prompt)


async def test_nothing_is_said_of_csp_enterprises_for_a_purchase_that_is_not_it_hardware(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing, NOT_IT)
    prep = await run(ready_to_run)
    assert not any("CSP" in prompt for prompt in preparing.prompts)
    assert "CSP" not in json.dumps(prep.result) and "csporders" not in json.dumps(prep.result)


async def test_the_vendor_s_website_is_the_site_of_the_row_not_of_its_link(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = TWO_ITEMS
    preparing.json_replies[reading.READ_TASK] = json.dumps(NOT_IT)
    mandatory_replies(preparing)
    preparing.replies["Label printer"] = grounded_reply(("CDW", "shop.cdw.com", 389.0))
    preparing.replies["Label rolls"] = grounded_reply(("CDW", "cdw.com", 10.0))
    answers = (await run(ready_to_run)).result["answers"]
    [row] = answers["price_sources"]
    assert (row["link"], row["chosen"]) == ("https://shop.cdw.com/", "Yes")
    assert answers["vendor_website"] == "https://cdw.com/"


async def test_a_price_from_a_source_that_is_no_row_is_noted(ready_to_run: Path, preparing: FakeAgentProvider,
                                                              fake_filler: FillerSpy) -> None:
    preparing.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    preparing.json_replies[reading.READ_TASK] = json.dumps(NOT_IT)
    mandatory_replies(preparing)
    # A page the search cites by a bare address: a price for the estimate, but no site to show.
    preparing.replies["Thermal label printer"] = grounded_reply(("Some Shop", "192.0.2.7", 77.0))
    prep = await run(ready_to_run)
    answers = prep.result["answers"]
    assert answers["items"][0]["unit_price"] == "77.00"
    assert "price_sources" not in answers and "price_reasonable" not in answers and "vendor_website" not in answers
    assert notes(prep)[0] == runner.UNLISTED.format(item="Thermal label printer")
    assert runner.NO_STATEMENT in notes(prep)
    assert not [text for text in notes(prep) if text.startswith("No price was found")]
    assert (outcomes(prep)["vendor"], outcomes(prep)["reasonable"]) == ("skipped", "skipped")


def _hand_run(tmp_path: Path) -> runner._Run:
    return runner._Run(tmp_path, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())


def _line(line_id: str, *sites: tuple[str, float], quantity: int = 1) -> EstimateLine:
    return EstimateLine(id=line_id, description=f"Item {line_id}", quantity=quantity, sources=[
        PriceSource(id=f"{line_id}-{n}", found_by="agent", source_type="commercial_catalog", name=site,
                    reference=f"https://{site}/", unit_price=price, as_of_date="2026-12-01")
        for n, (site, price) in enumerate(sites)])


def test_no_more_rows_than_the_workflow_app_takes_and_the_chosen_one_among_them(tmp_path: Path) -> None:
    lines = [_line("a", *[(f"shop{n:02d}.example", 100.0 + n / 2) for n in range(59)], ("zz-cheapest.example", 99.0))]
    rows = vendor.build_rows(lines, [])
    chosen = vendor.choose(rows, lines)
    state = _hand_run(tmp_path)
    runner._apply_prices(state, lines, rows, chosen, mandatory.MandatoryResult([], [], [], "no_answer"))
    listed = state.answers["price_sources"]
    assert len(listed) == runner.MAX_ROWS == 50
    assert [row["source"] for row in listed if row["chosen"] == "Yes"] == ["zz-cheapest.example"]
    assert {"kind": "note", "text": runner.TOO_MANY_ROWS.format(found=60, kept=50)} in state.flags
    assert len(state.sources) == runner.MAX_SOURCES


def test_a_note_too_long_to_be_shown_whole_counts_instead_of_naming(tmp_path: Path) -> None:
    long = "a-very-long-name-of-a-shop-that-sells-labels-and-printers-and-more"
    lines = [_line("a", *[(f"{long}{n}.example", 5.0) for n in range(9)]), _line("b", ("other.example", 7.0))]
    rows = vendor.build_rows(lines, [])
    assert len(vendor.partial_note(rows, lines)) > runner.MAX_FLAG_TEXT
    state = _hand_run(tmp_path)
    runner._apply_prices(state, lines, rows, vendor.choose(rows, lines), mandatory.MandatoryResult([], [], [], "ok"))
    assert {"kind": "note", "text": runner.MANY_PARTIAL.format(count=10)} in state.flags
    assert all(len(flag["text"]) <= runner.MAX_FLAG_TEXT for flag in state.flags)


def test_every_sentence_of_the_runner_is_shown_whole_by_the_workflow_app() -> None:
    sentences = [value for name, value in vars(runner).items() if name.isupper() and isinstance(value, str)]
    assert len(sentences) > 20
    item = "x" * runner.MAX_ITEM_IN_NOTE
    for sentence in sentences:
        filled = sentence.format(item=item, named=99, kept=50, found=99, count=50, total=50, every="every item",
                                 settled="not an IT", read="not an IT", label="x" * runner.MAX_LABEL_IN_FLAG,
                                 name="Amazon Marketplace", names="GSA OS4, AbilityOne and UNICOR", were="were",
                                 # The Section 889 sentences are put together from several of these: what
                                 # they come to, with the longest names, is counted in test_sec889.
                                 legal="x" * vendor.MAX_NAME, uei="X" * 12, said="does not provide and does not use",
                                 until=", expiring 2027-03-01", what="provides", why="the agent ran out of time",
                                 site="x" * vendor.MAX_NAME, day="2027-03-01", unit="1000000000.00",
                                 source="x" * runner.MAX_ESTIMATE_SOURCE_LENGTH,
                                 # A quote as a note names it, at its longest (runner._quote_said).
                                 quote=runner._quote_said(Quote(items=(), vendor="x" * 200, number="9" * 200,
                                                                date="1" * 200)),
                                 searched=50, quoted=1_000_000, asked=1_000_000,
                                 numbers=runner._numbers(list(range(1, runner.MAX_ROWS + 1))))
        assert len(filled) <= runner.MAX_FLAG_TEXT, sentence


async def test_a_statement_that_does_not_fit_has_its_own_note(ready_to_run: Path, preparing: FakeAgentProvider,
                                                               fake_filler: FillerSpy,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)
    monkeypatch.setattr(reasonable, "MAX_STATEMENT", 40)
    prep = await run(ready_to_run)
    assert "price_reasonable" not in prep.result["answers"]
    assert runner.STATEMENT_TOO_LONG in notes(prep) and runner.NO_STATEMENT not in notes(prep)
    assert outcomes(prep)["reasonable"] == "no_answer"


# ── the time limit ───────────────────────────────────────────────────────────

async def test_slow_reading_steps_are_stopped_and_the_run_goes_on(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 3)
    monkeypatch.setattr(runner, "READ_BY", 0.1)
    preparing.delay = 30
    mandatory_replies(preparing)
    preparing.replies["label printer"] = grounded_reply(("CDW-G", "cdwg.com", 412.5))
    began = time.monotonic()
    prep = await run(ready_to_run)
    assert time.monotonic() - began < 3
    assert prep.status == "ready"
    assert [(s.step, s.outcome) for s in prep.steps][:3] == [
        ("itemise", "error:TimeoutError"), ("read", "error:TimeoutError"), ("research", "ok")]
    assert notes(prep)[:2] == [runner.ITEMS_GUESSED, runner.NOT_READ]
    assert prep.result["answers"]["items"][0]["description"] == WHAT


async def test_a_mandatory_check_out_of_time_keeps_what_it_found_and_says_what_it_did_not_check(
        ready_to_run: Path, slow_searches: SlowSearches, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 4)
    monkeypatch.setattr(runner, "SEARCH_BY", 0.15)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.3)
    slow_searches.slow = "Mandatory source to check: UNICOR"
    answer_everything(slow_searches)
    prep = await run(ready_to_run)
    assert prep.status == "ready"
    not_checked = "UNICOR was not checked: the check ran out of time."
    # What the check had found for AbilityOne is kept, and the findings and the sentences are of one result:
    # AbilityOne is the mandatory source its sentence says it is, and UNICOR is said not to have been checked.
    assert notes(prep) == [CSP_ON_ITS_PORTAL, GSA_ADVANTAGE_DIRECT, not_checked]
    answers = prep.result["answers"]
    assert [row["type"] for row in answers["price_sources"]] == ["GSA", "Open market", "Mandatory source"]
    assert answers["price_reasonable"] == (
        "3 sources with a website priced the item, from $389.00 to $412.50. "
        "AbilityOne (abilityone.gov) at $395.00 is suggested because it is a mandatory source. "
        f"{CSP_ON_ITS_PORTAL} AbilityOne lists the item with a price (checked by web search). "
        f"{GSA_ADVANTAGE_DIRECT} {not_checked}")
    assert "abilityone.gov" in json.dumps(prep.result["sources"])
    assert (outcomes(prep)["research"], outcomes(prep)["mandatory"]) == ("ok", "ok")
    assert outcomes(prep)["forms"] == "ok"


async def test_a_mandatory_check_that_outlasts_its_own_limit_is_stopped_and_said_not_checked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 4)
    monkeypatch.setattr(runner, "SEARCH_BY", 0.15)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.05)
    given: list[float | None] = []

    async def hangs(provider: object, found: object, lines: object, *, time_limit: float | None = None,
                    is_it: bool | None = None):
        given.append(time_limit)
        await asyncio.sleep(30)

    monkeypatch.setattr(mandatory, "check", hangs)
    answer_everything(preparing)
    began = time.monotonic()
    prep = await run(ready_to_run)
    assert time.monotonic() - began < 3
    # The check was given its share of the time limit to end in by itself.
    assert len(given) == 1 and 0 < given[0] <= 4 * 0.15
    assert prep.status == "ready"
    not_checked = "AbilityOne and UNICOR were not checked: the check ran out of time."
    # Whatever it had found went with it: no finding, no mandatory row, no such reason. CSP Enterprises was
    # never to be searched for: the time running out is not said of it, and its sentence is as ever.
    assert notes(prep) == [CSP_ON_ITS_PORTAL, GSA_ADVANTAGE_DIRECT, not_checked]
    answers = prep.result["answers"]
    assert [row["type"] for row in answers["price_sources"]] == ["GSA", "Open market"]
    assert answers["price_reasonable"] == (
        "2 sources with a website priced the item, from $389.00 to $412.50. "
        "GSA Advantage (gsaadvantage.gov) at $389.00 is suggested because it is a GSA source. "
        f"{CSP_ON_ITS_PORTAL} {GSA_ADVANTAGE_DIRECT} {not_checked}")
    assert "abilityone" not in json.dumps(prep.result["sources"])
    assert (outcomes(prep)["research"], outcomes(prep)["mandatory"]) == ("ok", "error:TimeoutError")


def test_the_check_is_stopped_from_outside_only_after_its_own_limit_and_before_the_forms() -> None:
    assert 0 < runner.SEARCH_GRACE and runner.SEARCH_BY + runner.SEARCH_GRACE < runner.FORMS_BY


async def test_research_stopped_for_time_keeps_what_it_found_and_says_what_it_did_not(
        ready_to_run: Path, slow_searches: SlowSearches, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 4)
    monkeypatch.setattr(runner, "SEARCH_BY", 0.15)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.3)
    slow_searches.slow = "Description: Label rolls"
    slow_searches.json_replies[itemise.ITEMISE_TASK] = TWO_ITEMS
    slow_searches.json_replies[reading.READ_TASK] = json.dumps(NOT_IT)
    slow_searches.replies["Label printer"] = grounded_reply(("CDW-G", "cdwg.com", 389.0))
    prep = await run(ready_to_run)
    assert prep.status == "ready"
    assert [item["unit_price"] for item in prep.result["answers"]["items"]] == ["389.00", ""]
    assert runner.NOT_PRICED.format(item="Label rolls") in notes(prep)
    assert not [text for text in notes(prep) if text.startswith("No price was found")]
    # The mandatory sources were searched for the first item (the reply, a price at CDW, settled nothing about
    # them) and not, in the time, for the second.
    assert [text for text in notes(prep) if "out of time" in text] == [
        f"Of the 2 items, {name} could not be confirmed either way by web search for 1 and 1 was not checked "
        f"because the check ran out of time: check {name} directly." for name in ("AbilityOne", "UNICOR")]
    assert outcomes(prep)["mandatory"] == "no_answer"
    # Nothing is left waiting on a search nobody is running.
    statuses = {line.description: (line.research_status, line.research_note)
                for line in estimate_store.load(ready_to_run, REF).lines}
    assert statuses == {"Label printer": ("done", None), "Label rolls": ("failed", "Research timed out")}
    assert runner.NO_PACKAGE in notes(prep) and fake_filler.calls == []
    assert (outcomes(prep)["research"], outcomes(prep)["forms"]) == ("ok", "skipped")


async def test_every_step_out_of_time_is_the_time_limit_failure(
        ready_to_run: Path, slow_searches: SlowSearches, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 2)
    monkeypatch.setattr(runner, "READ_BY", 0.1)
    monkeypatch.setattr(runner, "SEARCH_BY", 0.3)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.2)
    slow_searches.delay = 30
    began = time.monotonic()
    prep = await run(ready_to_run)
    assert time.monotonic() - began < 2
    assert (prep.status, prep.message, prep.result) == ("failed", TIMED_OUT, None)
    assert [(s.step, s.outcome) for s in prep.steps] == [
        ("itemise", "error:TimeoutError"), ("read", "error:TimeoutError"),
        ("research", "error:TimeoutError"), ("mandatory", "error:TimeoutError")]


async def test_the_limit_runs_from_when_the_preparation_was_asked_for(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    write_intake(temp_output_dir)
    asked = (datetime.now(UTC) - timedelta(seconds=10_000)).isoformat()
    write_pending(temp_output_dir, started_at=asked)
    answer_everything(preparing)
    prep = await run(temp_output_dir)
    assert (prep.status, prep.message) == ("failed", TIMED_OUT)
    assert not estimate_store.exists(temp_output_dir, REF)


async def test_forms_still_being_made_at_the_limit_are_not_waited_for(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    forms = HeldForms(monkeypatch, lambda: clock.jump(PAST_THE_FORMS), at_last_document=fake_filler)
    answer_everything(preparing)
    try:
        prep = await run(ready_to_run)
        assert prep.status == "ready" and outcomes(prep)["forms"] == "error:TimeoutError"
        # They had been taken up: "still being generated", and nothing about forms of anyone else's.
        assert notes(prep)[-1] == runner.FORMS_UNFINISHED and runner.FORMS_NO_TIME not in notes(prep)
        assert runner.OTHER_FORMS not in notes(prep) and runner.OLD_PACKAGE not in notes(prep)
        assert "create_package_summary" in fake_filler.calls and package(ready_to_run)["status"] == "generating"
    finally:
        forms.finish()
    # The generation was not stopped: it carried on by itself, and the run is still the preparation's own.
    assert package(ready_to_run)["status"] == "completed" and sorted(fake_filler.calls) == CARD_FORMS_IT


async def test_a_run_out_of_time_while_its_forms_are_made_says_so_of_the_step_and_its_forms_are_not_published(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    forms = HeldForms(monkeypatch, lambda: clock.jump(PAST_THE_RUN), at_last_document=fake_filler)
    answer_everything(preparing)
    try:
        prep = await run(ready_to_run)
        assert (prep.status, prep.message, prep.result) == ("failed", TIMED_OUT, None)
        # The step the run was in when its time ran out ran out of time: it did not stop unexpectedly.
        assert outcomes(prep)["forms"] == "error:TimeoutError"
        # (Nothing was asked of SAM.gov: the suggested source is a mandatory source.)
        ended = outcomes(prep)
        assert ended.pop("sec889") == "skipped"
        assert set(ended.values()) == {"ok", "error:TimeoutError"}
    finally:
        forms.finish()
    # The forms were finished by themselves, for a preparation that says it failed: they are not moved in.
    assert sorted(fake_filler.calls) == CARD_FORMS_IT
    record = package(ready_to_run)
    assert (record["status"], record["documents"]) == ("failed", [])
    assert record["error"] == packages_route.PREPARATION_FAILED and folder(ready_to_run) == ["package.json"]


async def test_a_run_that_stopped_unexpectedly_says_so_of_the_step_it_was_in(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    def breaks(*args: object) -> None:
        raise RuntimeError("a programming error")

    monkeypatch.setattr(vendor, "build_rows", breaks)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert (prep.status, prep.message) == ("failed", STOPPED)
    assert outcomes(prep)["vendor"] == "error:Stopped" and "error:TimeoutError" not in outcomes(prep).values()


async def test_no_time_left_for_the_forms(ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "FORMS_BY", 0.0)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and outcomes(prep)["forms"] == "skipped"
    assert notes(prep)[-1] == runner.FORMS_NO_TIME and fake_filler.calls == []


# ── forms that fail ──────────────────────────────────────────────────────────

def _template_missing() -> None:
    raise FileNotFoundError("template missing")


async def test_forms_that_fail_are_a_note_not_a_failed_run(ready_to_run: Path, preparing: FakeAgentProvider,
                                                           fake_filler: FillerSpy) -> None:
    fake_filler.before["fill_statement_of_need"] = _template_missing
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and outcomes(prep)["forms"] == "error:PackageFailed"
    assert notes(prep)[-1] == runner.FORMS_FAILED
    assert "price_sources" in prep.result["answers"]


async def test_forms_that_fail_over_an_earlier_package_point_it_out(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    await run(ready_to_run)
    assert package(ready_to_run)["status"] == "completed"
    fake_filler.before["fill_statement_of_need"] = _template_missing
    write_pending(ready_to_run, "run-2")
    prep = await run(ready_to_run, "run-2")
    # The earlier package is still marked completed: that is not taken for this run's.
    assert package(ready_to_run)["status"] == "completed"
    assert outcomes(prep)["forms"] == "error:PackageFailed"
    assert notes(prep)[-2:] == [runner.FORMS_FAILED, runner.OLD_PACKAGE]


async def test_a_package_that_lacks_a_document_is_said(ready_to_run: Path, preparing: FakeAgentProvider,
                                                       fake_filler: FillerSpy) -> None:
    fake_filler.skip.add("fill_section_508")
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert package(ready_to_run)["validation_issues"]
    assert outcomes(prep)["forms"] == "ok" and notes(prep)[-1] == runner.FORMS_INCOMPLETE


# ── forms that cannot be read back (B-R1) ────────────────────────────────────

def _record_unreadable_while(monkeypatch: pytest.MonkeyPatch, name: str, output_dir: Path,
                             times: int | None) -> faults.Fault:
    """The package's record cannot be read, that often or always, while that function of the runner runs."""
    record = output_dir / "packages" / f"pkg-{REF}" / "package.json"
    fault = faults.fail(monkeypatch, "open", lambda path: path == record, times=times, armed=False)
    real = getattr(runner, name)

    def runs(*args: object) -> object:
        fault.armed = True
        try:
            return real(*args)
        finally:
            fault.armed = False

    monkeypatch.setattr(runner, name, runs)
    monkeypatch.setattr(runner, "READ_AGAIN_AFTER", 0.0)
    return fault


async def test_one_read_error_after_the_forms_were_generated_does_not_throw_the_result_away(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The record is read again a moment later: the forms are this run's, and nothing is said."""
    fault = _record_unreadable_while(monkeypatch, "_made_by", ready_to_run, times=1)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert fault.calls == 2
    assert (prep.status, prep.message, outcomes(prep)["forms"]) == ("ready", None, "ok")
    assert "price_sources" in prep.result["answers"] and "price_reasonable" in prep.result["answers"]
    assert not [text for text in notes(prep) if "forms" in text.lower()]
    assert package(ready_to_run)["status"] == "completed"


async def test_forms_that_cannot_be_read_back_are_a_note_and_everything_found_is_kept(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    fault = _record_unreadable_while(monkeypatch, "_made_by", ready_to_run, times=None)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert fault.calls == 2                                 # read, and read again: no more
    assert (prep.status, prep.message) == ("ready", None)
    assert outcomes(prep)["forms"] == "error:PackageNotRead"
    assert notes(prep)[-1] == runner.FORMS_NOT_READ_BACK == (
        "The forms step ended, but its result could not be read back just now; check in PrincessFITARABot's wizard.")
    assert runner.FORMS_FAILED not in notes(prep) and runner.OLD_PACKAGE not in notes(prep)
    answers = prep.result["answers"]
    assert answers["items"] and answers["price_sources"] and answers["price_reasonable"]
    assert answers["vendor_website"] and prep.result["sources"]
    assert package(ready_to_run)["status"] == "completed"


async def test_forms_that_failed_and_cannot_be_read_back_are_not_said_to_have_been_generated(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The generation ends whether or not it worked; what it left cannot be read, so the note says neither."""
    def the_disk_fails() -> None:
        raise OSError(5, "Input/output error")

    class EveryForm(dict):
        def __contains__(self, name: object) -> bool:
            return True

        def __getitem__(self, name: str) -> Callable[[], None]:
            return the_disk_fails

    fake_filler.before = EveryForm()                        # no form is made
    fault = _record_unreadable_while(monkeypatch, "_made_by", ready_to_run, times=None)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert fault.calls == 2
    assert package(ready_to_run)["status"] == "failed" and package(ready_to_run)["documents"] == []
    assert outcomes(prep)["forms"] == "error:PackageNotRead"
    assert notes(prep)[-1] == runner.FORMS_NOT_READ_BACK
    assert not [text for text in notes(prep) if "were generated" in text]


@pytest.mark.parametrize(("times", "said"), [(1, runner.OLD_PACKAGE), (None, runner.FORMS_NOT_KNOWN)],
                         ids=["once", "every time"])
async def test_earlier_forms_that_cannot_be_read_are_not_passed_over_in_silence(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, times: int | None, said: str) -> None:
    """Read as "no earlier forms", a stored package that may not match these answers went unmentioned."""
    _write_package(ready_to_run, "completed")
    fault = _record_unreadable_while(monkeypatch, "_other_forms", ready_to_run, times=times)
    prep = await run(ready_to_run)                      # nothing answered: no price, so no forms of its own
    assert fault.calls == 2 and prep.status == "ready"
    assert notes(prep)[-2:] == [runner.NO_PACKAGE, said]
    assert (runner.OLD_PACKAGE in notes(prep)) == (said == runner.OLD_PACKAGE)


async def test_earlier_forms_that_cannot_be_looked_at_for_any_other_reason_are_said_so_and_logged_by_type(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Whatever went wrong, nothing was learned: that is not "no earlier forms are stored"."""
    _write_package(ready_to_run, "completed")

    def breaks(package_dir: Path) -> dict | None:
        raise RuntimeError("the record said: a secret")

    monkeypatch.setattr(packages_route, "current_record", breaks)
    with caplog.at_level("DEBUG"):
        prep = await run(ready_to_run)                  # nothing answered: no price, so no forms of its own
    assert prep.status == "ready" and notes(prep)[-2:] == [runner.NO_PACKAGE, runner.FORMS_NOT_KNOWN]
    assert "The package of a preparation could not be read: RuntimeError" in caplog.text
    assert "a secret" not in caplog.text


# ── a run that is no longer the preparation's ────────────────────────────────

async def test_a_superseded_run_does_nothing(ready_to_run: Path, preparing: FakeAgentProvider,
                                             fake_filler: FillerSpy) -> None:
    write_pending(ready_to_run, "newer")
    answer_everything(preparing)
    prep = await run(ready_to_run, "run-1")
    assert (prep.status, prep.run_id, prep.result, prep.steps) == ("pending", "newer", None, [])
    assert preparing.all_prompts() == []


async def test_a_run_with_no_stored_preparation_does_nothing(temp_output_dir: Path, preparing: FakeAgentProvider) -> None:
    write_intake(temp_output_dir)
    await runner.run(temp_output_dir, REF, "run-1", BRIEF)
    assert store.load(temp_output_dir, REF) is None and preparing.all_prompts() == []
    assert not estimate_store.exists(temp_output_dir, REF)


class ReplacedWhileReading(FakeAgentProvider):
    """While the first step is out, the intake is removed and its number given to another person's request."""
    output_dir: Path

    async def generate_json(self, prompt: str, max_tokens: int = 8000) -> str:
        if not self.json_prompts:
            store.delete(self.output_dir, REF)
            write_intake(self.output_dir, owner_email="someone.else@noaa.gov", is_it_purchase=False)
            write_pending(self.output_dir, "theirs")
        return await super().generate_json(prompt, max_tokens)


async def test_a_run_overtaken_midway_touches_nothing_of_the_new_owner_s(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch, fake_filler: FillerSpy) -> None:
    provider = ReplacedWhileReading()
    provider.output_dir = ready_to_run
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: provider)
    answer_everything(provider)
    prep = await run(ready_to_run, "run-1")
    assert (prep.status, prep.run_id, prep.steps) == ("pending", "theirs", [])
    intake = read_intake(ready_to_run)
    assert (intake["owner_email"], intake["is_it_purchase"]) == ("someone.else@noaa.gov", False)
    assert intake["requirement_kind_reason"] == "No service period or service terms found."
    assert not estimate_store.exists(ready_to_run, REF) and provider.prompts == [] and fake_filler.calls == []


class AskedAgainWhileSearching(FakeAgentProvider):
    """While the searches are out, the preparation is asked for again."""
    output_dir: Path

    async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
        if not self.prompts:
            write_pending(self.output_dir, "newer")
        return await super().search(prompt, http_timeout_seconds=http_timeout_seconds)


async def test_a_run_overtaken_while_searching_makes_no_forms_and_stores_nothing(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch, fake_filler: FillerSpy) -> None:
    provider = AskedAgainWhileSearching()
    provider.output_dir = ready_to_run
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: provider)
    answer_everything(provider)
    prep = await run(ready_to_run, "run-1")
    assert (prep.status, prep.run_id, prep.result, prep.steps) == ("pending", "newer", None, [])
    assert fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()


SIX_ITEMS = json.dumps({"items": [{"description": f"Item number {n}"} for n in range(6)]})


@pytest.mark.parametrize("change", ["asked for again", "removed"])
async def test_a_run_overtaken_while_searching_asks_the_search_for_nothing_more(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch, fake_filler: FillerSpy, change: str) -> None:
    """What an overtaken run would still ask is the old request's text, for an answer nobody will read."""
    class MovedOnAtTheFirstSearch(FakeAgentProvider):
        async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
            if not self.prompts:
                if change == "removed":
                    store.delete(ready_to_run, REF)
                else:
                    write_pending(ready_to_run, "newer")
            return await super().search(prompt, http_timeout_seconds=http_timeout_seconds)

    provider = MovedOnAtTheFirstSearch()
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: provider)
    provider.json_replies[itemise.ITEMISE_TASK] = SIX_ITEMS
    provider.json_replies[reading.READ_TASK] = json.dumps(READ)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    after = store.load(ready_to_run, REF)
    assert after is None if change == "removed" else (after.run_id, after.status, after.steps) == ("newer", "pending", [])
    # Six items, each to be researched and looked for on every mandatory source that applies. Only the
    # searches that were on their way when the preparation moved on reached the search: none after them.
    on_their_way = research_runner.MAX_CONCURRENT_LINES + mandatory.MAX_CONCURRENT_SEARCHES
    assert 0 < len(provider.prompts) <= on_their_way < 6 * 3
    assert fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()


class ReplacedBeforeItIsAsked(FakeAgentProvider):
    """A provider no call may reach: the preparation is the run's no longer."""

    async def generate_json(self, prompt: str, max_tokens: int = 8000) -> str:
        self.json_prompts.append(prompt)
        return ""

    async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
        self.prompts.append(prompt)
        return SearchResult(text=NOTHING)


async def test_no_model_and_no_search_is_asked_once_the_run_is_not_the_preparation_s(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = ReplacedBeforeItIsAsked()

    def started() -> FakeAgentProvider:
        # After the run found itself current as it began, and before its first call.
        write_pending(ready_to_run, "newer")
        return provider

    monkeypatch.setattr("app.preparation.runner.get_provider", started)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    after = store.load(ready_to_run, REF)
    assert (after.run_id, after.status, after.steps) == ("newer", "pending", [])
    assert provider.all_prompts() == []


# ── errors that are not a step's ─────────────────────────────────────────────

class SearchWithoutTheLimit(FakeAgentProvider):
    async def search(self, prompt: str) -> SearchResult:          # type: ignore[override]
        return SearchResult(text=NOTHING)


async def test_a_provider_that_cannot_take_the_http_limit_is_not_a_source_not_checked(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch, fake_filler: FillerSpy) -> None:
    provider = SearchWithoutTheLimit()
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: provider)
    provider.json_replies[itemise.ITEMISE_TASK] = ITEMS_REPLY
    provider.json_replies[reading.READ_TASK] = json.dumps(READ)
    prep = await run(ready_to_run)
    # A programming error: the run stops, and says nothing about any source.
    assert (prep.status, prep.message, prep.result) == ("failed", STOPPED, None)
    assert outcomes(prep)["mandatory"] == "error:Stopped"
    await asyncio.sleep(0)      # the research that was running beside it is stopped, not left behind
    assert not [task for task in asyncio.all_tasks() if task is not asyncio.current_task() and not task.done()]


async def test_a_run_that_cannot_store_its_result_does_not_raise(ready_to_run: Path, preparing: FakeAgentProvider,
                                                                 fake_filler: FillerSpy,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)

    def broken(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(runner, "_finish", broken)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    assert store.load(ready_to_run, REF).status == "pending"


# ── what the answers and their reasons say ───────────────────────────────────

async def test_an_unsettled_not_it_carries_the_reading_s_own_reason(ready_to_run: Path, preparing: FakeAgentProvider,
                                                                   fake_filler: FillerSpy) -> None:
    answer_everything(preparing, NOT_IT)
    prep = await run(ready_to_run)
    assert (prep.result["answers"]["is_it"], prep.result["answers"]["sec508"]) == ("No", "Not applicable")
    # Nothing was read as hardware: the reason is the reading's, not "it was read as computer hardware".
    assert prep.result["reasons"]["is_it"] == "A stapler is not IT."
    assert read_intake(ready_to_run)["is_it_purchase"] is False


HARDWARE_NOT_IT = {**READ, "is_it": False, "is_it_reason": "Not software."}


async def test_a_settled_not_it_beside_a_reading_of_hardware_is_a_note(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    # The reading said "not IT" and "hardware": hardware counts as IT, so the two answers differ.
    answer_everything(preparing, HARDWARE_NOT_IT)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=False))
    assert prep.result["answers"]["is_it"] == "No"
    assert runner.IT_DISAGREES.format(settled="not an IT", read="an IT") in notes(prep)


async def test_a_settled_it_beside_a_reading_of_hardware_raises_no_note(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing, HARDWARE_NOT_IT)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Why.", estimated_cost="420.00", is_it_purchase=True))
    assert not [text for text in notes(prep) if "A person answered" in text]


def _one_row(tmp_path: Path, link: str, site: str) -> runner._Run:
    lines = [_line("a", ("cdwg.com", 5.0))]
    row = vendor.PriceRow("site:" + site, site, "Open market", link, {"a": 5.0}, chosen=True, site=site)
    state = _hand_run(tmp_path)
    runner._apply_prices(state, lines, [row], row, mandatory.MandatoryResult([], [], [], "no_answer"))
    return state


def test_a_marketplace_is_told_by_the_site_of_the_row_and_by_the_page_of_its_link(tmp_path: Path) -> None:
    amazon = {"kind": "third_party", "text": runner.THIRD_PARTY.format(name="Amazon Marketplace")}
    by_site = _one_row(tmp_path, "", "amazon.com")
    assert by_site.answers["third_party"] == "Yes" and amazon in by_site.flags
    by_link = _one_row(tmp_path, "https://www.amazon.com/dp/B0", "seller.example")
    assert by_link.answers["third_party"] == "Yes" and amazon in by_link.flags
    neither = _one_row(tmp_path, "https://shop.seller.example/x", "seller.example")
    assert neither.answers["third_party"] == "No" and neither.reasons["third_party"] == runner.THIRD_PARTY_REASON


# ── what is cut to what the workflow app takes ───────────────────────────────

async def test_a_long_model_name_is_cut(ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    preparing.model_name = "m" * 500
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.result["model"] == "m" * runner.MAX_MODEL_NAME and runner.MAX_MODEL_NAME == 100


@pytest.mark.parametrize(("setting", "asked"), [(500, 50), (50, 50), (7, 7)])
async def test_no_more_items_are_asked_for_than_the_workflow_app_takes_rows(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        setting: int, asked: int) -> None:
    monkeypatch.setattr(get_settings(), "PREPARATION_MAX_ITEMS", setting)
    most: list[int] = []

    async def itemised(provider: object, what: str, limit: int) -> itemise.ItemiseResult:
        most.append(limit)
        return itemise.ItemiseResult(itemise.fallback(what), "ok", 1)

    monkeypatch.setattr(itemise, "itemise", itemised)
    await run(ready_to_run)
    assert most == [asked] and runner.MAX_ROWS == 50


async def test_a_long_label_in_a_flag_is_cut_so_that_the_flag_is_shown_whole(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    long = "Label " + "x" * 1500
    brief = Brief(what=WHAT, why="Why.", estimated_cost="420.00", prohibited_items=(long,),
                  extra_approvals=(("atypical", long),))
    answer_everything(preparing, {**READ, "prohibited": [1], "extra_approvals": ["atypical"]})
    prep = await run(ready_to_run, brief=brief)
    flags = {flag["kind"]: flag["text"] for flag in prep.result["flags"]}
    assert flags["prohibited"] == runner.PROHIBITED.format(label=long[:runner.MAX_LABEL_IN_FLAG])
    assert flags["extra_approval"] == runner.EXTRA_APPROVAL.format(label=long[:runner.MAX_LABEL_IN_FLAG])
    assert all(len(flag["text"]) <= runner.MAX_FLAG_TEXT for flag in prep.result["flags"])


# ── the result is stored only by the run the preparation belongs to ──────────

def test_a_result_is_not_stored_under_another_run_or_without_a_preparation(ready_to_run: Path) -> None:
    write_pending(ready_to_run, "newer")
    before = store.load(ready_to_run, REF)
    runner._finish(ready_to_run, REF, "run-1", [], {"schema": 1}, None)
    runner._finish(ready_to_run, REF, "run-1", [], None, STOPPED)
    assert store.load(ready_to_run, REF) == before
    store.delete(ready_to_run, REF)
    runner._finish(ready_to_run, REF, "run-1", [], {"schema": 1}, None)
    assert store.load(ready_to_run, REF) is None
    # ...and is stored under its own.
    write_pending(ready_to_run, "run-1")
    runner._finish(ready_to_run, REF, "run-1", [], {"schema": 1}, None)
    assert (store.load(ready_to_run, REF).status, store.load(ready_to_run, REF).result) == ("ready", {"schema": 1})


def test_a_result_that_comes_once_the_time_limit_has_passed_is_not_stored_as_ready(ready_to_run: Path) -> None:
    """A reader has been told since the limit passed that the run failed: it never reads failed and then ready."""
    limit = get_settings().PREPARATION_TIMEOUT_SECONDS
    write_pending(ready_to_run, started_at=(datetime.now(UTC) - timedelta(seconds=limit + 1)).isoformat())
    told = store.load(ready_to_run, REF).public_view(limit)
    assert told == {"status": "failed", "message": TIMED_OUT}
    steps = [StepRecord(step="itemise", started_at=now_iso(), finished_at=now_iso(), outcome="ok")]
    runner._finish(ready_to_run, REF, "run-1", steps, {"schema": 1}, None)
    kept = store.load(ready_to_run, REF)
    assert (kept.status, kept.message, kept.result) == ("failed", TIMED_OUT, None) and kept.finished_at
    assert kept.public_view(limit) == told and kept.steps == steps
    # Why a run failed is stored as the run gave it, late or not.
    write_pending(ready_to_run, started_at=(datetime.now(UTC) - timedelta(seconds=limit + 1)).isoformat())
    runner._finish(ready_to_run, REF, "run-1", [], None, STOPPED)
    assert (store.load(ready_to_run, REF).status, store.load(ready_to_run, REF).message) == ("failed", STOPPED)


# ── a check of the mandatory sources the run had to stop ─────────────────────

def test_a_check_the_run_stopped_still_says_that_the_purchase_was_not_read() -> None:
    stopped = runner._not_checked(None, "error:TimeoutError")
    assert stopped.sentences[0] == mandatory.not_read_sentence() and stopped.notes == stopped.sentences
    assert stopped.sentences[-1] == mandatory.out_of_time_sentence(
        [rule for rule in mandatory.applicable_rules(None) if rule.sites])
    assert (stopped.findings, stopped.outcome, stopped.cut) == ([], "error:TimeoutError", True)
    read = reading.Reading(kind="Supplies", kind_reason="r", is_it=True, is_it_reason="r", is_property=False,
                           is_property_reason="r", is_office_supplies=False, is_it_hardware=True,
                           prohibited=[], extra_approvals=[])
    # Settled as not IT by a person: the check that was stopped says no more of CSP Enterprises than one that ended.
    stopped = runner._not_checked(None, "error:TimeoutError", is_it=False)
    assert stopped.sentences[0] == "GSA OS4 was not checked: the purchase could not be read."
    assert not [said for said in stopped.sentences + stopped.notes if "CSP" in said]
    # And so when the purchase was read as IT hardware: the person's answer wins.
    stopped = runner._not_checked(read, "error:TimeoutError", is_it=False)
    assert stopped.sentences == [GSA_ADVANTAGE_DIRECT,
                                 "AbilityOne and UNICOR were not checked: the check ran out of time."]
    assert stopped.notes == stopped.sentences and stopped.answered == {"abilityone": 0, "unicor": 0}
    assert runner._not_checked(read, "error:TimeoutError", is_it=True).sentences[0] == CSP_ON_ITS_PORTAL
    stopped = runner._not_checked(read, "error:TimeoutError")
    assert mandatory.not_read_sentence() not in stopped.sentences
    # IT hardware: CSP Enterprises was never to be searched for, so it is not among what the time ran out on.
    assert stopped.sentences == [CSP_ON_ITS_PORTAL, GSA_ADVANTAGE_DIRECT,
                                 "AbilityOne and UNICOR were not checked: the check ran out of time."]
    assert stopped.notes == stopped.sentences and stopped.answered == {"abilityone": 0, "unicor": 0}


def test_a_check_the_run_stopped_says_of_a_rule_with_no_site_that_it_cannot_be_searched_not_that_time_ran_out(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A rule with neither a site nor a portal: none is shipped, and one added before its site is confirmed is still said truly."""
    no_site = mandatory.MandatoryRule("made_up", "Made-Up Source", "a source made up for the tests", (),
                                      lambda found: True)
    monkeypatch.setattr(mandatory, "RULES", (no_site, *mandatory.RULES))
    stopped = runner._not_checked(None, "error:TimeoutError")
    assert stopped.sentences == [
        mandatory.not_read_sentence(), "Made-Up Source could not be checked by web search; check it directly.",
        GSA_ADVANTAGE_DIRECT, "AbilityOne and UNICOR were not checked: the check ran out of time."]
    assert stopped.notes == stopped.sentences and stopped.answered == {"abilityone": 0, "unicor": 0}


@pytest.mark.parametrize("cut", [True, False], ids=["cut by its time limit", "ended by itself"])
async def test_the_run_takes_the_mandatory_step_for_cut_exactly_when_its_check_says_it_was(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: bool) -> None:
    """Why a failed run failed is said from this: "ran out of time" must be the check's word, not the run's."""
    hand = _hand_run(tmp_path)
    result = mandatory.MandatoryResult([], ["s"], ["s"], "error:TimeoutError", {"unicor": 0}, cut)

    async def check(*args: object, time_limit: float | None = None,
                    is_it: bool | None = None) -> mandatory.MandatoryResult:
        return result

    monkeypatch.setattr(mandatory, "check", check)
    record = hand.begin("mandatory")
    assert await runner._mandatory(hand, record, None, []) is result
    assert hand.cut == ({"mandatory"} if cut else set())
    assert record.outcome == "error:TimeoutError"


async def test_a_check_the_run_had_to_stop_is_cut_and_came_back_for_no_item_of_any_source(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The statement counts on both: a source that "came back for 0 items" was not checked, and none is left out."""
    hand = _hand_run(tmp_path)
    hand.limit = 2.0
    monkeypatch.setattr(runner, "SEARCH_BY", 0.05)
    monkeypatch.setattr(runner, "SEARCH_GRACE", 0.05)

    async def hangs(*args: object, time_limit: float | None = None,
                    is_it: bool | None = None) -> mandatory.MandatoryResult:
        await asyncio.sleep(30)
        raise AssertionError("never reached")

    monkeypatch.setattr(mandatory, "check", hangs)
    record = hand.begin("mandatory")
    stopped = await runner._mandatory(hand, record, None, [])
    searched = [rule.key for rule in mandatory.applicable_rules(None) if rule.sites]
    assert len(searched) >= 2
    assert stopped.cut is True and stopped.answered == dict.fromkeys(searched, 0)
    assert (stopped.findings, stopped.outcome, record.outcome) == ([], "error:TimeoutError", "error:TimeoutError")
    assert hand.cut == {"mandatory"}
    # ...and so it is whatever was read of the purchase.
    for found in (None, reading.Reading(
            kind="Supplies", kind_reason="r", is_it=True, is_it_reason="r", is_property=False, is_property_reason="r",
            is_office_supplies=True, is_it_hardware=True, prohibited=[], extra_approvals=[])):
        direct = runner._not_checked(found, "error:TimeoutError")
        keys = [rule.key for rule in mandatory.applicable_rules(found) if rule.sites]
        assert keys and direct.cut is True and direct.answered == dict.fromkeys(keys, 0)


# ── nothing is written between finding the run current and its being replaced ─

class Overtaker:
    """Replaces the preparation, or removes it, on a thread of its own, at a moment the test chooses.

    ``attempt`` is called from inside what the run is writing. It records
    whether the change had to wait: it must, for the run to be writing only
    while it is still the preparation's own.
    """

    def __init__(self, output_dir: Path, change: str = "replace") -> None:
        self.output_dir, self.change = output_dir, change
        self.waited: list[bool] = []
        self._threads: list[threading.Thread] = []

    def _change(self) -> None:
        if self.change == "replace":
            write_pending(self.output_dir, "newer")
        else:
            store.delete(self.output_dir, REF)

    def attempt(self) -> None:
        thread = threading.Thread(target=self._change, daemon=True)
        thread.start()
        thread.join(0.05)
        self.waited.append(thread.is_alive())
        self._threads.append(thread)

    def finish(self) -> Preparation | None:
        for thread in self._threads:
            thread.join(10)
            assert not thread.is_alive()
        return store.load(self.output_dir, REF)


@pytest.mark.parametrize("change", ["replace", "remove"])
async def test_the_intake_is_written_only_while_the_preparation_is_held_as_this_run_s(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        change: str) -> None:
    overtaker, save = Overtaker(ready_to_run, change), runner.save_intake

    def saving(*args: object) -> None:
        overtaker.attempt()
        save(*args)

    monkeypatch.setattr(runner, "save_intake", saving)
    answer_everything(preparing)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    after = overtaker.finish()
    # The newer request, or the removal, could not come between the check and the write: it waited.
    assert overtaker.waited == [True]
    # ...and once it had happened, nothing of this run was stored.
    if change == "replace":
        assert (after.run_id, after.status, after.steps, after.result) == ("newer", "pending", [], None)
    else:
        assert after is None


@pytest.mark.parametrize("change", ["replace", "remove"])
async def test_the_estimate_is_replaced_only_while_the_preparation_is_held_as_this_run_s(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        change: str) -> None:
    overtaker, mutate = Overtaker(ready_to_run, change), estimate_store.mutate

    def replacing(*args: object) -> Estimate:
        if not overtaker.waited:                  # the first write of the estimate is the run's replacing it
            overtaker.attempt()
        return mutate(*args)

    monkeypatch.setattr(estimate_store, "mutate", replacing)
    answer_everything(preparing)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    after = overtaker.finish()
    assert overtaker.waited == [True]
    if change == "replace":
        assert (after.run_id, after.status, after.steps, after.result) == ("newer", "pending", [], None)
    else:
        assert after is None


class ReplacedBeforeTheEstimate(FakeAgentProvider):
    """While the first step is out the preparation is asked for again; the intake stays the same person's."""
    output_dir: Path

    async def generate_json(self, prompt: str, max_tokens: int = 8000) -> str:
        if not self.json_prompts:
            write_pending(self.output_dir, "newer")
        return await super().generate_json(prompt, max_tokens)


async def test_a_run_overtaken_before_its_first_write_changes_neither_the_intake_nor_the_estimate(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch, fake_filler: FillerSpy) -> None:
    estimate_store.mutate(ready_to_run, REF, lambda current: Estimate(
        intake_id=REF, lines=[EstimateLine(id="theirs", description="The newer run's item")],
        created_at="2026-12-01T00:00:00+00:00", updated_at="2026-12-01T00:00:00+00:00"))
    provider = ReplacedBeforeTheEstimate()
    provider.output_dir = ready_to_run
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: provider)
    answer_everything(provider)
    before = (ready_to_run / "sessions" / f"intake-{REF}.json").read_bytes()
    prep = await run(ready_to_run, "run-1")
    assert (prep.run_id, prep.status, prep.steps) == ("newer", "pending", [])
    assert (ready_to_run / "sessions" / f"intake-{REF}.json").read_bytes() == before
    assert [line.id for line in estimate_store.load(ready_to_run, REF).lines] == ["theirs"]
    assert provider.prompts == [] and fake_filler.calls == []


# ── an intake or an estimate that cannot be read or written ──────────────────

async def test_an_intake_that_cannot_be_written_is_a_note_and_the_run_goes_on(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    def read_only(*args: object) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(runner, "save_intake", read_only)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and prep.result["answers"]["is_it"] == "Yes"
    # The forms were made from an intake that does not say IT: the requestor is told they may not match.
    assert read_intake(ready_to_run)["is_it_purchase"] is None and "fill_section_508" not in fake_filler.calls
    assert runner.INTAKE_NOT_UPDATED in notes(prep)


async def test_an_intake_that_cannot_be_read_is_a_note_and_the_run_goes_on(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    (ready_to_run / "sessions" / f"intake-{REF}.json").write_text("{not json")
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and "price_sources" in prep.result["answers"]
    assert runner.INTAKE_NOT_UPDATED in notes(prep) and runner.FORMS_FAILED in notes(prep)
    assert (ready_to_run / "sessions" / f"intake-{REF}.json").read_text() == "{not json"


@pytest.mark.parametrize("stored", ["[]", '"an intake"', "5", "null"])
async def test_an_intake_that_is_no_record_is_not_taken_to_hold_the_answers(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        stored: str) -> None:
    """Whatever reads the file gives back what it holds: something that is no record was not updated."""
    monkeypatch.setattr(runner, "load_intake", lambda *args: json.loads(stored))
    read = reading.ReadResult(None, "ok", "Supplies", "A product, not a service.")
    assert runner._update_intake(ready_to_run, REF, True, read) is False
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and runner.INTAKE_NOT_UPDATED in notes(prep)
    assert read_intake(ready_to_run)["is_it_purchase"] is None


@pytest.mark.parametrize("stored", ["{not json", "[]", '{"intake_id": 5}', "\xff\xfe"])
async def test_a_stored_estimate_that_cannot_be_read_is_replaced_like_any_other(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, stored: str) -> None:
    estimate_store.estimate_path(ready_to_run, REF).write_bytes(stored.encode("latin-1"))
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and outcomes(prep)["forms"] == "ok"
    assert [line.description for line in estimate_store.load(ready_to_run, REF).lines] == ["Thermal label printer"]


# ── forms that are ready after the run is no longer the preparation's ────────

def _move_on(output_dir: Path, change: str) -> None:
    if change == "removed":
        store.delete(output_dir, REF)
    else:
        write_pending(output_dir, "run-2")


@pytest.mark.parametrize("change", ["asked for again", "removed"])
async def test_forms_ready_after_the_preparation_moved_on_are_not_published(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        change: str) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    forms = HeldForms(monkeypatch, lambda: clock.jump(PAST_THE_FORMS), at_last_document=fake_filler)
    answer_everything(preparing)
    try:
        prep = await run(ready_to_run)
        # The run ended, ready, with its forms still being made...
        assert prep.status == "ready" and notes(prep)[-1] == runner.FORMS_UNFINISHED
        # ...and before they are ready the preparation is asked for again, or its intake is removed.
        _move_on(ready_to_run, change)
    finally:
        forms.finish()
    # The documents were made, beside the packages, and none was moved in: they were for answers that no
    # longer stand. The package says that its generation failed, and why.
    assert sorted(fake_filler.calls) == CARD_FORMS_IT
    record = package(ready_to_run)
    assert (record["status"], record["documents"]) == ("failed", [])
    assert record["error"] == packages_route.PREPARATION_MOVED_ON and folder(ready_to_run) == ["package.json"]
    building = ready_to_run / "packages" / ".building"
    assert not [path for path in building.iterdir() if path.is_dir()]


@pytest.mark.parametrize("change", ["asked for again", "removed"])
async def test_forms_not_yet_started_when_the_preparation_moved_on_are_never_started(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        change: str) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    forms = HeldForms(monkeypatch, lambda: clock.jump(PAST_THE_FORMS))       # held before the package is started
    answer_everything(preparing)
    try:
        prep = await run(ready_to_run)
        assert prep.status == "ready" and notes(prep)[-1] == runner.FORMS_UNFINISHED
        _move_on(ready_to_run, change)
    finally:
        forms.finish()
    assert fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()


def _the_preparation_is_asked_for_again(output_dir: Path) -> Callable[[], None]:
    def ask() -> None:
        if store.load(output_dir, REF).run_id == "run-1":
            write_pending(output_dir, "newer")
    return ask


async def test_a_run_overtaken_while_its_forms_are_made_publishes_and_stores_nothing(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    fake_filler.before["create_package_summary"] = _the_preparation_is_asked_for_again(ready_to_run)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert (prep.run_id, prep.status, prep.result, prep.steps) == ("newer", "pending", None, [])
    record = package(ready_to_run)
    assert (record["status"], record["error"]) == ("failed", packages_route.PREPARATION_MOVED_ON)
    assert folder(ready_to_run) == ["package.json"]


async def test_forms_are_not_started_for_a_run_that_is_no_longer_the_preparation_s(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    # Asked for again after the last look the run takes before its forms: only the start itself can refuse.
    load = estimate_store.load

    def loaded(*args: object) -> Estimate | None:
        if threading.current_thread().name.startswith(runner.THREAD_NAME) and "vendor" in seen_steps():
            _the_preparation_is_asked_for_again(ready_to_run)()
        return load(*args)

    def seen_steps() -> list[str]:
        return [record.step for record in states[0].steps] if states else []

    states: list[runner._Run] = []
    forms_step = runner._forms_step

    async def watched(state: runner._Run) -> None:
        states.append(state)
        await forms_step(state)

    monkeypatch.setattr(runner, "_forms_step", watched)
    monkeypatch.setattr(estimate_store, "load", loaded)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert states and (prep.run_id, prep.status, prep.steps) == ("newer", "pending", [])
    assert fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()
    # The run ends there, as overtaken: that is not forms that failed.
    assert "Forms for a preparation failed" not in caplog.text


# ── whose forms a completed package holds ────────────────────────────────────

async def test_a_package_another_generation_completed_meanwhile_is_not_taken_for_this_run_s_forms(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    asked: list[str] = []

    def a_person_asks_for_the_package_and_gets_it() -> None:
        if asked:
            return
        asked.append("asked")
        tasks = BackgroundTasks()
        packages_route.start_package(PackageGenerateRequest(intake_id=REF), tasks, get_settings())
        for task in tasks.tasks:
            task.func(*task.args, **task.kwargs)

    # While this run's last document is being made, the package is asked for in the wizard, and is ready first.
    fake_filler.before["create_package_summary"] = a_person_asks_for_the_package_and_gets_it
    answer_everything(preparing)
    prep = await run(ready_to_run)
    # A completed package is there, completed after this run's forms began: it is not this run's.
    assert asked and package(ready_to_run)["status"] == "completed"
    assert not package(ready_to_run).get("last_attempt_failed")
    assert prep.status == "ready" and outcomes(prep)["forms"] == "error:PackageFailed"
    assert notes(prep)[-2:] == [runner.FORMS_FAILED, runner.OLD_PACKAGE]


async def test_the_package_this_run_s_generation_completed_is_its_forms_whatever_came_before(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    await run(ready_to_run)
    first = package(ready_to_run)["generation"]
    write_pending(ready_to_run, "run-2")
    prep = await run(ready_to_run, "run-2")
    assert outcomes(prep)["forms"] == "ok" and package(ready_to_run)["generation"] != first
    assert runner.OLD_PACKAGE not in notes(prep) and runner.FORMS_FAILED not in notes(prep)


# ── forms this run did not ask for ───────────────────────────────────────────

def _write_package(output_dir: Path, status: str, *, waiting_for: dict | None = None) -> None:
    pkg = output_dir / "packages" / f"pkg-{REF}"
    pkg.mkdir(parents=True)
    now = now_iso()
    (pkg / "package.json").write_text(json.dumps(
        {"id": f"pkg-{REF}", "intake_id": REF, "status": status, "created_at": now, "documents": []}))
    if waiting_for is not None:
        (pkg / ".pending.json").write_text(json.dumps(
            {"generation": "0" * 32, "intake_id": REF, "started_at": now, **waiting_for}))


@pytest.mark.parametrize("waiting_for", [{}, {"preparation": "an-earlier-run"}],
                         ids=["asked for by a person", "asked for by an earlier preparation"])
async def test_forms_being_generated_that_this_run_did_not_ask_for_are_pointed_out(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, waiting_for: dict) -> None:
    _write_package(ready_to_run, "generating", waiting_for=waiting_for)
    prep = await run(ready_to_run)                      # nothing answered: no price, so no forms of its own
    assert notes(prep)[-2:] == [runner.NO_PACKAGE, runner.OTHER_FORMS]
    assert runner.OLD_PACKAGE not in notes(prep)


async def test_a_stored_package_being_generated_again_by_someone_else_is_both(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _write_package(ready_to_run, "completed", waiting_for={})
    prep = await run(ready_to_run)
    assert notes(prep)[-3:] == [runner.NO_PACKAGE, runner.OLD_PACKAGE, runner.OTHER_FORMS]


async def test_forms_this_run_asked_for_itself_are_not_someone_else_s(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _write_package(ready_to_run, "generating", waiting_for={"preparation": "run-1"})
    prep = await run(ready_to_run)
    assert notes(prep)[-1] == runner.NO_PACKAGE


async def test_a_generation_that_died_long_ago_is_not_forms_being_generated(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    long_ago = (datetime.now(UTC) - timedelta(seconds=packages_route.STALE_BUILD_SECONDS + 60)).isoformat()
    _write_package(ready_to_run, "generating", waiting_for={"started_at": long_ago})
    prep = await run(ready_to_run)
    assert notes(prep)[-1] == runner.NO_PACKAGE


# ── the run's own worker threads ─────────────────────────────────────────────

async def test_the_run_s_work_on_files_and_its_forms_are_on_threads_of_its_own(
        ready_to_run: Path, agent_provider: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    on: dict[str, str] = {}

    def watch(holder: object, name: str) -> None:
        real = getattr(holder, name)

        def watched(*args: object, **kwargs: object) -> object:
            on.setdefault(name, threading.current_thread().name)
            return real(*args, **kwargs)

        monkeypatch.setattr(holder, name, watched)

    def provider() -> FakeAgentProvider:
        on["get_provider"] = "main" if threading.current_thread() is threading.main_thread() else "a worker"
        return agent_provider

    watch(store, "load")
    for name in ("_update_intake", "_new_estimate", "_settle_research", "_made_by", "_finish", "_generate"):
        watch(runner, name)
    monkeypatch.setattr("app.preparation.runner.get_provider", provider)
    answer_everything(agent_provider)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    assert store.load(ready_to_run, REF).status == "ready"
    forms = on.pop("_generate")
    assert forms.startswith("preparation-forms") and runner.THREAD_NAME == "preparation"
    # The provider's client is started off the event loop; everything on the stores, on the run's own threads:
    # not on those of asyncio's default executor, which model and search calls can fill.
    assert on.pop("get_provider") == "a worker"
    assert set(on) == {"load", "_update_intake", "_new_estimate", "_settle_research", "_made_by", "_finish"}
    assert all(name.startswith("preparation-store") for name in on.values()), on


def _run_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name.startswith(runner.THREAD_NAME)]


async def test_the_run_s_threads_are_few_and_end_when_they_are_shut_down(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    for run_id in ("run-1", "run-2", "run-3"):
        write_pending(ready_to_run, run_id)
        assert (await run(ready_to_run, run_id)).status == "ready"
    threads = _run_threads()
    assert 0 < len([t for t in threads if "-store" in t.name]) <= runner.STORE_THREADS
    assert 0 < len([t for t in threads if "-forms" in t.name]) <= runner.FORMS_THREADS
    runner.shut_down()
    assert _run_threads() == []
    runner.shut_down()                                  # twice is once
    # Once the application has started again, a run has threads again, for its forms too.
    runner.start()
    write_pending(ready_to_run, "run-4")
    prep = await run(ready_to_run, "run-4")
    assert outcomes(prep)["forms"] == "ok" and [t for t in _run_threads() if "-forms" in t.name]


async def test_a_run_still_going_when_the_application_stops_begins_no_forms_and_stores_what_it_found(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    """Nothing would end threads begun after the application had ended them, nor wait for forms made on them."""
    answer_everything(preparing)
    runner.shut_down()
    prep = await run(ready_to_run)
    assert prep.status == "ready" and prep.result["answers"]["price_reasonable"]
    assert outcomes(prep)["forms"] == "error:ApplicationStopping" and runner.FORMS_FAILED in notes(prep)
    assert fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()
    assert [t for t in _run_threads() if "-forms" in t.name] == []


async def test_forms_handed_to_threads_that_were_ended_that_moment_are_said_not_to_have_been_generated(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The application began to stop between the run's asking for the threads and its handing them the forms."""
    answer_everything(preparing)
    pool = runner._pool

    def ended_that_moment(kind: str) -> object:
        threads = pool(kind)
        if kind == "forms":
            threads.shutdown()
        return threads

    monkeypatch.setattr(runner, "_pool", ended_that_moment)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and prep.result["answers"]["price_reasonable"]
    assert outcomes(prep)["forms"] == "error:ApplicationStopping" and runner.FORMS_FAILED in notes(prep)
    assert fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()


def test_the_application_lets_forms_be_begun_when_it_starts(temp_output_dir: Path) -> None:
    runner.shut_down()
    with pytest.raises(runner.ApplicationStopping):
        runner._pool("forms")
    with TestClient(app):
        assert runner._pool("forms").submit(lambda: "made").result(5) == "made"
    with pytest.raises(runner.ApplicationStopping):
        runner._pool("forms")


def _on_the_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_the_application_ends_the_run_s_threads_when_it_stops(temp_output_dir: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    ended: list[tuple[bool, str]] = []
    monkeypatch.setattr(runner, "shut_down", lambda: ended.append(
        (_on_the_event_loop(), threading.current_thread().name)))
    with TestClient(app):
        assert ended == []
    # Not on the event loop, which it would hold up while forms are finished; and on a thread of the run's
    # own, not one of those that model and search calls use.
    assert ended == [(False, "preparation-stop")]


async def test_stopping_does_not_wait_for_the_threads_that_model_and_search_calls_use() -> None:
    """Hung calls can fill them: ending the run's threads must not wait its turn behind those."""
    from concurrent.futures import ThreadPoolExecutor

    loop = asyncio.get_running_loop()
    busy, let_go = ThreadPoolExecutor(max_workers=1), threading.Event()
    loop.set_default_executor(busy)
    try:
        hung = loop.run_in_executor(None, let_go.wait, 20)
        done = runner._pool("store").submit(lambda: "done")
        await asyncio.wait_for(runner.stop(), 5)
        # The thread that ended them may itself be ending still: it is none of the run's workers.
        assert done.result(0) == "done" and [t for t in _run_threads() if not t.name.endswith("-stop")] == []
    finally:
        let_go.set()
        await hung


async def test_stopping_says_what_went_wrong_in_ending_the_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    shut_down, calls = runner.shut_down, []

    def fails() -> None:
        calls.append("called")
        if len(calls) == 1:
            raise RuntimeError("could not end them")
        shut_down()

    monkeypatch.setattr(runner, "shut_down", fails)
    with pytest.raises(RuntimeError, match="could not end them"):
        await asyncio.wait_for(runner.stop(), 5)


def test_shutting_down_finishes_the_work_on_the_stores_that_was_waiting_and_drops_the_forms_that_were(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A result waiting to be stored is stored; forms nobody had begun are not begun while the application stops."""
    monkeypatch.setattr(runner, "STORE_THREADS", 1)
    monkeypatch.setattr(runner, "FORMS_THREADS", 1)
    let_go, did = threading.Event(), []
    under_way = [runner._pool(kind).submit(let_go.wait, 20) for kind in ("store", "forms")]
    stored = runner._pool("store").submit(did.append, "stored")
    built = runner._pool("forms").submit(did.append, "built")
    stopping = threading.Thread(target=runner.shut_down, daemon=True)
    stopping.start()
    stopping.join(0.2)
    assert stopping.is_alive()                          # it waits for the work under way
    # Every kind of thread was told before any was waited for: the forms that were
    # waiting are dropped already, while the work on the stores is still under way.
    assert built.cancelled() and not stored.done()
    let_go.set()
    stopping.join(10)
    assert not stopping.is_alive() and all(job.result(0) for job in under_way)
    assert did == ["stored"] and stored.done() and built.cancelled()


@pytest.mark.parametrize(("jump", "ends"), [(PAST_THE_FORMS, "ready"), (PAST_THE_RUN, "failed")],
                         ids=["the time for the forms ran out", "the whole run ran out of time"])
async def test_forms_no_thread_had_taken_up_when_their_time_ran_out_are_withdrawn(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, jump: float, ends: str) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    monkeypatch.setattr(runner, "FORMS_THREADS", 1)
    let_go = threading.Event()
    pool = runner._pool
    pool("forms").submit(let_go.wait, 20)               # the one forms thread is busy with other forms
    begun: list[str] = []
    generate = runner._generate

    def generated(intake_id: str, run_id: str) -> str:
        begun.append(run_id)
        return generate(intake_id, run_id)

    def asked_for(kind: str) -> object:
        if kind == "forms":
            # Once the run is waiting for its forms, their time runs out.
            asyncio.get_running_loop().call_soon(clock.jump, jump)
        return pool(kind)

    monkeypatch.setattr(runner, "_generate", generated)
    monkeypatch.setattr(runner, "_pool", asked_for)
    answer_everything(preparing)
    try:
        prep = await run(ready_to_run)
    finally:
        # The forms thread is free again, and takes up whatever is still waiting for it: nothing is dropped
        # here by ending the threads. What follows the run's forms in the queue has been done by then.
        let_go.set()
        pool("forms").submit(lambda: None).result(10)
    assert prep.status == ends and outcomes(prep)["forms"] == "error:TimeoutError"
    # Nothing was generated and nothing will be: the run's forms were withdrawn, not left for a thread to
    # take up later.
    assert begun == [] and fake_filler.calls == [] and not (ready_to_run / "packages" / f"pkg-{REF}").exists()
    if ends == "ready":
        # ...and that is what is said: not "still being generated".
        assert notes(prep)[-1] == runner.FORMS_NO_TIME and runner.FORMS_UNFINISHED not in notes(prep)


@pytest.mark.parametrize(("jump", "ends"), [(PAST_THE_FORMS, "ready"), (PAST_THE_RUN, "failed")],
                         ids=["the forms were not waited for", "the whole run ran out of time"])
async def test_forms_that_fail_after_the_run_stopped_waiting_are_logged_by_the_type_of_the_error(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture, jump: float, ends: str) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    forms = HeldForms(monkeypatch, on_start=lambda: clock.jump(jump),
                      fails=RuntimeError("the template said: a secret"))
    answer_everything(preparing)
    with caplog.at_level("DEBUG"):
        try:
            prep = await run(ready_to_run)
            assert prep.status == ends
            assert "after it ended" not in caplog.text
        finally:
            forms.finish()
    assert "Forms for a preparation failed after it ended: RuntimeError" in caplog.text
    assert "a secret" not in caplog.text and "never retrieved" not in caplog.text


async def test_forms_that_fail_while_the_run_waits_are_logged_once_and_not_as_late(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    def fails(intake_id: str, run_id: str) -> str:
        raise RuntimeError("the template said: a secret")

    monkeypatch.setattr(runner, "_generate", fails)
    answer_everything(preparing)
    with caplog.at_level("DEBUG"):
        prep = await run(ready_to_run)
        runner.shut_down()
    assert outcomes(prep)["forms"] == "error:RuntimeError" and notes(prep)[-1] == runner.FORMS_FAILED
    assert caplog.text.count("Forms for a preparation failed") == 1 and "after it ended" not in caplog.text
    assert "a secret" not in caplog.text


# ── a run that should not begin ──────────────────────────────────────────────

@pytest.mark.parametrize("status", ["ready", "failed"])
async def test_a_run_whose_preparation_is_not_pending_does_nothing(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, status: str) -> None:
    def ended(current: Preparation | None) -> Preparation:
        current.status, current.message = status, "As it was left."
        return current

    before = store.mutate(ready_to_run, REF, ended)
    answer_everything(preparing)
    await runner.run(ready_to_run, REF, "run-1", BRIEF)
    assert store.load(ready_to_run, REF) == before and preparing.all_prompts() == []
    assert not estimate_store.exists(ready_to_run, REF) and read_intake(ready_to_run)["is_it_purchase"] is None


def _asked(seconds_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat()


@pytest.mark.parametrize("started_at", [_asked(LIMIT * 0.40), _asked(LIMIT * 0.99), "not a time", "2026-13-45"],
                         ids=["past the time for reading", "almost out of time", "unreadable", "no such day"])
async def test_a_run_that_starts_too_late_to_read_the_purchase_begins_nothing(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, started_at: str) -> None:
    limit(monkeypatch, LIMIT)
    write_intake(temp_output_dir)
    write_pending(temp_output_dir, started_at=started_at)
    answer_everything(preparing)
    started: list[str] = []
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: started.append("provider") or preparing)
    prep = await run(temp_output_dir)
    assert (prep.status, prep.message, prep.steps, prep.result) == ("failed", TIMED_OUT, [], None)
    # Not even the provider's client is started.
    assert started == [] and preparing.all_prompts() == [] and not estimate_store.exists(temp_output_dir, REF)
    assert read_intake(temp_output_dir)["is_it_purchase"] is None


async def test_a_run_that_starts_inside_the_time_for_reading_goes_on(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, LIMIT)
    write_intake(temp_output_dir)
    write_pending(temp_output_dir, started_at=_asked(LIMIT * 0.30))
    answer_everything(preparing)
    prep = await run(temp_output_dir)
    assert prep.status == "ready"
    # Every step ran; nothing was asked of SAM.gov, the suggested source being a mandatory source.
    assert outcomes(prep) == {"itemise": "ok", "read": "ok", "research": "ok", "mandatory": "ok", "vendor": "ok",
                              "sec889": "skipped", "reasonable": "ok", "forms": "ok"}


async def test_a_provider_that_does_not_start_in_the_time_for_reading_is_out_of_time(
        ready_to_run: Path, agent_provider: FakeAgentProvider, monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, LIMIT)
    clock = LoopClock(monkeypatch)
    let_go = threading.Event()

    def hangs() -> FakeAgentProvider:
        clock.jump(LIMIT * 0.5)
        let_go.wait(20)
        return agent_provider

    monkeypatch.setattr("app.preparation.runner.get_provider", hangs)
    try:
        prep = await run(ready_to_run)
    finally:
        let_go.set()
    assert (prep.status, prep.message, prep.steps) == ("failed", TIMED_OUT, [])
    assert agent_provider.all_prompts() == []


# ── the shares of the time limit ─────────────────────────────────────────────

async def test_the_mandatory_check_is_given_what_is_left_of_the_time_for_searching(
        temp_output_dir: Path, example_defaults: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, LIMIT)
    write_intake(temp_output_dir)
    write_pending(temp_output_dir, started_at=_asked(LIMIT * 0.10))
    given: list[float | None] = []
    check = mandatory.check

    async def checked(*args: object, time_limit: float | None = None,
                    is_it: bool | None = None) -> mandatory.MandatoryResult:
        given.append(time_limit)
        return await check(*args, time_limit=time_limit)

    monkeypatch.setattr(mandatory, "check", checked)
    answer_everything(preparing)
    assert (await run(temp_output_dir)).status == "ready"
    # A tenth of the limit had gone when the run began, and the searches end at eight tenths of it.
    assert len(given) == 1 and LIMIT * 0.69 < given[0] <= LIMIT * 0.70 and runner.SEARCH_BY == 0.80


@pytest.mark.parametrize(("gone", "forms"), [(0.90, "ok"), (0.96, "skipped")])
async def test_the_forms_are_begun_only_inside_their_share_of_the_time(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        gone: float, forms: str) -> None:
    limit(monkeypatch, LIMIT)
    ahead = [0.0]
    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=lambda: time.monotonic() + ahead[0]))
    choose = vendor.choose

    def chosen(*args: object) -> vendor.PriceRow | None:
        ahead[0] = LIMIT * gone                 # by the time a vendor is suggested, this much of the limit has gone
        return choose(*args)

    monkeypatch.setattr(vendor, "choose", chosen)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and outcomes(prep)["forms"] == forms
    assert (runner.FORMS_NO_TIME in notes(prep)) == (forms == "skipped")
    assert bool(fake_filler.calls) == (forms == "ok")


# ── why a run failed ─────────────────────────────────────────────────────────

async def test_steps_that_could_not_reach_the_agent_beside_one_out_of_time_are_said_as_both(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    async def out_of_time(*args: object, time_limit: float | None = None,
                    is_it: bool | None = None) -> mandatory.MandatoryResult:
        sentence = "AbilityOne and UNICOR were not checked: the check ran out of time."
        return mandatory.MandatoryResult([], [sentence], [sentence], "error:TimeoutError", {}, True)

    monkeypatch.setattr(mandatory, "check", out_of_time)
    preparing.json_replies[""] = RuntimeError("down")
    preparing.replies[""] = RuntimeError("down")
    prep = await run(ready_to_run)
    assert (prep.status, prep.message, prep.result) == ("failed", PARTLY_TIMED_OUT, None)
    assert PARTLY_TIMED_OUT not in (TIMED_OUT, UNREACHABLE) and len(PARTLY_TIMED_OUT) <= 500
    assert outcomes(prep) == {"itemise": "error:RuntimeError", "read": "error:RuntimeError",
                              "research": "error:ResearchFailed", "mandatory": "error:TimeoutError"}


# ── many items without a price ───────────────────────────────────────────────

def _unpriced(count: int, status: str = "done") -> list[EstimateLine]:
    return [EstimateLine(id=f"l{n}", description=f"Item {n}", research_status=status) for n in range(1, count + 1)]


def test_a_few_items_without_a_price_are_each_a_note(tmp_path: Path) -> None:
    state = _hand_run(tmp_path)
    runner._note_items(state, [*_unpriced(runner.MAX_ITEM_NOTES), _line("p", ("cdwg.com", 5.0))])
    assert [flag["text"] for flag in state.flags] == [
        runner.NO_PRICE.format(item=f"Item {n}") for n in range(1, runner.MAX_ITEM_NOTES + 1)]


def test_many_items_without_a_price_are_one_note_that_says_which(tmp_path: Path) -> None:
    lines = [_line("p", ("cdwg.com", 5.0)), *_unpriced(4), _line("q", ("cdwg.com", 5.0)), *_unpriced(1)]
    lines[-1].id = "last"
    state = _hand_run(tmp_path)
    runner._note_items(state, lines)
    assert [flag["text"] for flag in state.flags] == [
        ("No price was found for 5 of the 7 items: items 2, 3, 4, 5 and 7, counted from the top of the agent's "
        "item list. Add prices in the workflow app.")]


def test_many_items_are_counted_in_the_agent_s_item_list_not_the_requestor_s() -> None:
    """The workflow app keeps the items a requestor entered: the places are those of the list the agent made."""
    for many in (runner.MANY_NO_PRICE, runner.MANY_NOT_PRICED, runner.MANY_NOT_COMPLETED, runner.MANY_UNLISTED):
        said = many.format(count=4, total=5, numbers="1, 2, 3 and 4")
        assert "items 1, 2, 3 and 4, counted from the top of the agent's item list" in said, said


@pytest.mark.parametrize("status", ["idle", "running"])
def test_an_item_whose_research_is_not_stored_as_ended_is_said_only_to_be_not_completed(
        tmp_path: Path, status: str) -> None:
    """Its line was removed meanwhile, or never begun, or the estimate could not be read back.

    Nothing says that its search failed or ran out of time, nor that the
    request holds no price for it: only that this result has none.
    """
    state = _hand_run(tmp_path)
    runner._note_items(state, _unpriced(1, status))
    assert [flag["text"] for flag in state.flags] == [
        ('The price research for "Item 1" was not completed. The item has no price here; check it in the '
        "workflow app.")]
    state = _hand_run(tmp_path)
    runner._note_items(state, _unpriced(4, status))
    assert [flag["text"] for flag in state.flags] == [
        ("The price research was not completed for 4 of the 4 items, so they have no price here: items 1, 2, 3 "
        "and 4, counted from the top of the agent's item list. Check them in the workflow app.")]


def test_items_whose_research_failed_and_items_whose_research_is_not_stored_as_ended_are_counted_apart(
        tmp_path: Path) -> None:
    lines = [*_unpriced(1, "failed"), *_unpriced(1, "running"), *_unpriced(1, "idle"), *_unpriced(1)]
    for number, line in enumerate(lines, start=1):
        line.id, line.description = f"line-{number}", f"Item {number}"
    state = _hand_run(tmp_path)
    runner._note_items(state, lines)
    assert [flag["text"] for flag in state.flags] == [
        runner.NOT_PRICED.format(item="Item 1"), runner.NOT_COMPLETED.format(item="Item 2"),
        runner.NOT_COMPLETED.format(item="Item 3"), runner.NO_PRICE.format(item="Item 4")]


async def test_items_of_an_estimate_that_cannot_be_read_back_are_not_said_to_have_failed_or_to_have_no_price(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    def unreadable(*args: object) -> list[EstimateLine]:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(runner, "_settle_research", unreadable)
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and outcomes(prep)["research"] == "error:OSError"
    assert runner.NOT_COMPLETED.format(item="Thermal label printer") in notes(prep)
    assert runner.NOT_PRICED.format(item="Thermal label printer") not in notes(prep)


def test_an_item_whose_research_failed_is_said_to_have_failed_or_run_out_of_time(tmp_path: Path) -> None:
    """One sentence for a search that failed and one the time ran out on: true of each."""
    status = "failed"
    state = _hand_run(tmp_path)
    runner._note_items(state, _unpriced(1, status))
    assert [flag["text"] for flag in state.flags] == [
        ('The price research for "Item 1" was not completed: it failed, or the time ran out before it was done. '
        "The item has no price. Add one in the workflow app.")]
    state = _hand_run(tmp_path)
    runner._note_items(state, _unpriced(4, status))
    assert [flag["text"] for flag in state.flags] == [
        ("The price research was not completed for 4 of the 4 items (it failed, or the time ran out before it was "
        "done), so they have no price: items 1, 2, 3 and 4, counted from the top of the agent's item list. "
        "Add prices in the workflow app.")]


def test_each_kind_of_note_on_the_items_is_counted_by_itself_and_stands_where_its_first_would(tmp_path: Path) -> None:
    def unlisted(line_id: str) -> EstimateLine:
        return _line(line_id, ("192.0.2.7", 9.0))

    lines = [*_unpriced(2), *_unpriced(4, "failed"), unlisted("u1")]
    for number, line in enumerate(lines):
        line.id = f"line-{number}"
    state = _hand_run(tmp_path)
    runner._note_items(state, lines)
    assert [flag["text"] for flag in state.flags] == [
        runner.NO_PRICE.format(item="Item 1"), runner.NO_PRICE.format(item="Item 2"),
        runner.MANY_NOT_PRICED.format(count=4, total=7, numbers="3, 4, 5 and 6"),
        runner.UNLISTED.format(item="Item u1"),
    ]
    many = [unlisted(f"u{n}") for n in range(5)]
    state = _hand_run(tmp_path)
    runner._note_items(state, many)
    assert [flag["text"] for flag in state.flags] == [
        runner.MANY_UNLISTED.format(count=5, total=5, numbers="1, 2, 3, 4 and 5")]


def test_one_note_for_many_items_stands_where_the_first_of_them_would_not_the_last(tmp_path: Path) -> None:
    lines = [*_unpriced(1, "failed"), *_unpriced(1), *_unpriced(3, "failed")]
    for number, line in enumerate(lines, start=1):
        line.id, line.description = f"line-{number}", f"Item {number}"
    state = _hand_run(tmp_path)
    runner._note_items(state, lines)
    assert [flag["text"] for flag in state.flags] == [
        runner.MANY_NOT_PRICED.format(count=4, total=5, numbers="1, 3, 4 and 5"),
        runner.NO_PRICE.format(item="Item 2"),
    ]


def test_fifty_items_without_a_price_are_still_one_note_shown_whole(tmp_path: Path) -> None:
    state = _hand_run(tmp_path)
    runner._note_items(state, _unpriced(runner.MAX_ROWS, "failed"))
    [flag] = state.flags
    assert "items 1, 2, 3," in flag["text"] and "49 and 50," in flag["text"]
    assert len(flag["text"]) <= runner.MAX_FLAG_TEXT


# ── the statement is given what the check could not settle ──────────────────

async def test_the_statement_is_given_the_replies_of_the_check_that_settled_nothing(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Without it every reply that came back is taken to have settled something."""
    results: list[mandatory.MandatoryResult] = []
    given: list[tuple] = []
    check, evidence_from = mandatory.check, reasonable.evidence_from

    async def checks(*args: object, **kwargs: object) -> mandatory.MandatoryResult:
        result = await check(*args, **kwargs)
        result.unclear["marker"] = 7
        results.append(result)
        return result

    def evidence(*args: object, **kwargs: object) -> reasonable.Evidence:
        given.append((args, kwargs))
        return evidence_from(*args, **kwargs)

    monkeypatch.setattr(mandatory, "check", checks)
    monkeypatch.setattr(reasonable, "evidence_from", evidence)
    answer_everything(preparing)
    await run(ready_to_run)
    assert len(results) == 1 and len(given) == 1
    args, kwargs = given[0]
    assert (args[4] if len(args) > 4 else kwargs.get("unclear")) is results[0].unclear
    assert args[3] is results[0].answered


# ── a look at the preparation that failed says nothing about whose it is ────

class _LooksThatFail:
    """Makes the run's looks at its preparation fail, a given number of times, once ``armed``.

    Only the looks made with no lock held, on the run's threads for the
    stores (runner._still_mine): the reads under the lock are left alone.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, times: int, error: OSError, *, armed: bool = True) -> None:
        self.armed, self.left, self.failed = armed, times, 0
        load = store.load

        def looked(output_dir: Path, intake_id: str) -> Preparation | None:
            if self.armed and self.left > 0 and self._a_look():
                self.left -= 1
                self.failed += 1
                raise error
            return load(output_dir, intake_id)

        monkeypatch.setattr(store, "load", looked)

    @staticmethod
    def _a_look() -> bool:
        import inspect

        return any(frame.function == "_is_mine" for frame in inspect.stack(0))


def _arm_after_the_searches(monkeypatch: pytest.MonkeyPatch, looks: _LooksThatFail) -> None:
    research = runner._research

    async def researched(*args: object, **kwargs: object) -> list[EstimateLine]:
        try:
            return await research(*args, **kwargs)
        finally:
            await asyncio.sleep(0.2)        # the mandatory searches have ended too
            looks.armed = True

    monkeypatch.setattr(runner, "_research", researched)


@pytest.mark.parametrize("times", [1, 2], ids=["once", "and again a moment later"])
async def test_a_look_after_the_searches_that_failed_does_not_end_a_run_that_is_still_the_preparation_s(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, times: int) -> None:
    """An error of the disk or the share is not another run's id: everything the run found is kept."""
    answer_everything(preparing)
    looks = _LooksThatFail(monkeypatch, times, OSError(116, "Stale file handle"), armed=False)
    _arm_after_the_searches(monkeypatch, looks)
    with caplog.at_level("WARNING", logger="app.preparation.runner"):
        prep = await run(ready_to_run)
    assert looks.failed == times
    assert prep.status == "ready" and prep.result["answers"]["price_reasonable"]
    assert outcomes(prep)["forms"] == "ok"
    # Only a look that failed twice over is logged, by its type.
    said = [r.getMessage() for r in caplog.records if "could not be looked at" in r.getMessage()]
    assert len(said) == (1 if times == 2 else 0) and all("OSError" in text and "Stale" not in text for text in said)


async def test_a_look_before_a_model_call_that_failed_does_not_lose_the_step(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The model is asked all the same: the requestor is not told that the agent could not read the purchase."""
    answer_everything(preparing)
    # The looks of the two model calls of steps 1 and 2, each taken twice.
    looks = _LooksThatFail(monkeypatch, 4, OSError(5, "Input/output error"))
    prep = await run(ready_to_run)
    assert looks.failed == 4
    assert prep.status == "ready" and len(preparing.json_prompts) == 2
    assert (outcomes(prep)["itemise"], outcomes(prep)["read"]) == ("ok", "ok")
    assert runner.NOT_READ not in notes(prep) and runner.ITEMS_GUESSED not in notes(prep)


async def test_a_look_that_shows_no_preparation_still_ends_the_run(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    store.delete(ready_to_run, REF)
    with pytest.raises(runner._Superseded):
        await runner._still_mine(ready_to_run, REF, "run-1")


async def test_a_call_that_is_not_made_is_closed_not_left_never_awaited(
        ready_to_run: Path, agent_provider: FakeAgentProvider) -> None:
    """A coroutine nobody awaits is complained of when it is thrown away."""
    import inspect

    made: list[object] = []

    class Keeps(FakeAgentProvider):
        def generate_json(self, prompt: str, max_tokens: int = 8000) -> object:
            made.append(super().generate_json(prompt, max_tokens))
            return made[-1]

        def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> object:
            made.append(super().search(prompt, http_timeout_seconds=http_timeout_seconds))
            return made[-1]

    theirs = runner._WhileCurrent(Keeps(), ready_to_run, REF, "an-earlier-run")
    with pytest.raises(runner._Superseded):
        await theirs.generate_json("anything")
    with pytest.raises(runner._Superseded):
        await theirs.search("anything")
    assert [inspect.getcoroutinestate(call) for call in made] == [inspect.CORO_CLOSED] * 2


# ── the requestor's own price, and their estimate ────────────────────────────

GSA_CONTRACT = "GSA Advantage, contract 47QTCA19D00MM"
KNOWN = Brief(what=WHAT, why="Renewal.", estimated_cost="53535.00", estimate_source=GSA_CONTRACT)


def _licences(provider: FakeAgentProvider, *found: tuple[str, str, float], items: list[dict] | None = None) -> None:
    provider.json_replies[itemise.ITEMISE_TASK] = json.dumps({"items": items or [{**ITEM, "quantity": 450}]})
    provider.json_replies[reading.READ_TASK] = json.dumps(READ)
    mandatory_replies(provider)
    provider.replies["Thermal label printer"] = grounded_reply(*found) if found else NOTHING


async def test_the_requestors_price_is_the_items_price_and_what_was_found_stands_beside_it(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing, ("A pricing site", "pricing.example.com", 540.0))
    prep = await run(ready_to_run, brief=KNOWN)
    answers = prep.result["answers"]
    # $53,535.00 for 450 is $118.97 a unit to the cent. The page beside it is no page: its source has none.
    assert answers["items"] == [{"description": "Thermal label printer", "part_number": "ZD421", "quantity": "450",
                                 "unit_price": "118.97", "link": ""}]
    assert answers["price_sources"] == [
        {"source": "pricing.example.com", "type": "Open market", "price": "243000.00",
         "link": "https://pricing.example.com/", "chosen": ""},
        {"source": "GSA Advantage contract 47QTCA19D00MM (no website)", "type": "GSA", "price": "53536.50",
         "link": "", "chosen": ""}]
    said = notes(prep)
    assert runner.REQUESTOR_PRICE.format(total="53535.00", unit="118.97", source=GSA_CONTRACT) in said
    assert ("No vendor is suggested: the lowest price found on a website, $243000.00 at pricing.example.com, is far "
            "from the requestor's price of $53535.00, so it may not be for the same thing. Check it before choosing "
            "a vendor.") in said
    assert any(note.startswith("The requestor's estimate for the purchase is $53535.00. The price at one source is "
                               "far from it: pricing.example.com ($243000.00).") for note in said)
    assert "vendor_website" not in answers
    line = estimate_store.load(ready_to_run, REF).lines[0]
    assert (line.manual_unit_price, line.manual_note) == (118.97, f"The requestor's price, from {GSA_CONTRACT}.")
    assert [(s.found_by, s.name, s.reference, s.unit_price, s.source_type) for s in line.sources] == [
        ("agent", "A pricing site", "https://pricing.example.com/", 540.0, "commercial_catalog"),
        ("user", GSA_CONTRACT, GSA_CONTRACT, 118.97, "gsa_advantage")]
    assert line.sources[1].note == runner.REQUESTOR_SOURCE_NOTE


async def test_the_requestors_price_is_the_items_price_when_the_research_finds_nothing(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing)
    prep = await run(ready_to_run, brief=KNOWN)
    assert prep.status == "ready"
    assert prep.result["answers"]["items"][0]["unit_price"] == "118.97"
    # The item has a price, so nothing says that it has none.
    assert not any("No price was found" in note for note in notes(prep))


async def test_a_seller_near_the_requestors_price_is_suggested(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing, ("CDW-G", "cdwg.com", 125.0))
    prep = await run(ready_to_run, brief=KNOWN)
    assert [row["chosen"] for row in prep.result["answers"]["price_sources"]] == ["Yes", ""]
    assert not any(note.startswith(("No vendor is suggested", "The requestor's estimate")) for note in notes(prep))


async def test_a_web_address_given_as_the_source_is_a_source_with_a_website(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    page = "https://www.gsaadvantage.gov/advantage/ws/catalog/product_detail?gsin=1"
    _licences(preparing, ("A pricing site", "pricing.example.com", 540.0))
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="Renewal.", estimated_cost="53535.00",
                                               estimate_source=page))
    answers = prep.result["answers"]
    # A GSA listing is suggested for what it is, however far the other price is from it.
    assert answers["price_sources"][1] == {"source": "gsaadvantage.gov", "type": "GSA", "price": "53536.50",
                                           "link": page, "chosen": "Yes"}
    assert answers["items"][0]["link"] == page and answers["vendor_website"] == "https://gsaadvantage.gov/"


async def test_a_price_for_several_items_together_is_no_items_price(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing, ("CDW-G", "cdwg.com", 100.0), items=[ITEM, {**ITEM, "part_number": "ZD621"}])
    prep = await run(ready_to_run, brief=KNOWN)
    assert runner.REQUESTOR_PRICE_MANY.format(total="53535.00", source=GSA_CONTRACT, count=2) in notes(prep)
    assert [item["unit_price"] for item in prep.result["answers"]["items"]] == ["100.00", "100.00"]
    assert all(line.manual_unit_price is None and len(line.sources) == 1
               for line in estimate_store.load(ready_to_run, REF).lines)


@pytest.mark.parametrize("brief", [
    Brief(what=WHAT, why="x", estimated_cost="53535.00"),
    Brief(what=WHAT, why="x", estimated_cost="53535.00", estimate_source="   "),
    Brief(what=WHAT, why="x", estimated_cost="0.00", estimate_source=GSA_CONTRACT),
], ids=["no source", "a blank source", "no amount"])
async def test_without_a_price_and_its_source_nothing_is_entered(
        brief: Brief, ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing, ("CDW-G", "cdwg.com", 125.0))
    prep = await run(ready_to_run, brief=brief)
    line = estimate_store.load(ready_to_run, REF).lines[0]
    assert line.manual_unit_price is None and [s.found_by for s in line.sources] == ["agent"]
    assert not any(note.startswith("The requestor") and "price of" in note for note in notes(prep))


async def test_a_price_of_less_than_a_cent_a_unit_is_not_entered_and_that_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing, ("CDW-G", "cdwg.com", 125.0))
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="x", estimated_cost="1.00", estimate_source="A quote"))
    assert runner.REQUESTOR_PRICE_NOT_USED.format(source="A quote") in notes(prep)
    assert estimate_store.load(ready_to_run, REF).lines[0].manual_unit_price is None


async def test_a_rough_estimate_far_from_what_was_found_is_noted_and_stops_no_suggestion(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    answer_everything(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="x", estimated_cost="1000.00"))
    assert any(note.startswith("The requestor's estimate for the purchase is $1000.00. The prices at 3 sources are "
                               "far from it:") for note in notes(prep))
    assert "Yes" in [row["chosen"] for row in prep.result["answers"]["price_sources"]]


async def test_far_apart_sources_are_given_as_the_reason_no_vendor_is_suggested(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _licences(preparing, ("A", "a.example.com", 540.0), ("B", "b.example.com", 72.0))
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="x", estimated_cost="0.00"))
    assert any(note.startswith("No vendor is suggested: the sources with a website that priced the item are far "
                               "apart, from $32400.00 to $243000.00") for note in notes(prep))
    assert runner.NO_VENDOR.format(every="the item") not in notes(prep)
    assert "too far apart" in prep.result["answers"]["price_reasonable"]


# ── GSA Advantage, looked up by the requestor ────────────────────────────────

def _one_price(provider: FakeAgentProvider) -> None:
    provider.json_replies[itemise.ITEMISE_TASK] = json.dumps({"items": [{**ITEM, "quantity": 450}]})
    provider.json_replies[reading.READ_TASK] = json.dumps(READ)
    mandatory_replies(provider)
    provider.replies["Thermal label printer"] = grounded_reply(("CDW-G", "cdwg.com", 125.0))


@pytest.mark.parametrize("source", [None, "A catalog page at CDW-G", "https://www.cdwg.com/p/1"])
async def test_the_requestor_is_sent_to_gsa_advantage_unless_their_price_is_from_there(
        source: str | None, ready_to_run: Path, preparing: FakeAgentProvider,
        fake_filler: FillerSpy) -> None:
    _one_price(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="x", estimated_cost="53535.00", estimate_source=source))
    assert GSA_ADVANTAGE_DIRECT in notes(prep) and prep.result["answers"]["price_reasonable"].count(GSA_ADVANTAGE_DIRECT) == 1


@pytest.mark.parametrize("source", ["GSA Advantage, contract 47QTCA19D00MM",
                                    "https://www.gsaadvantage.gov/advantage/ws/catalog/product_detail?gsin=1"])
async def test_a_price_the_requestor_took_from_gsa_is_not_followed_by_being_sent_there(
        source: str, ready_to_run: Path, preparing: FakeAgentProvider,
        fake_filler: FillerSpy) -> None:
    _one_price(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="x", estimated_cost="53535.00", estimate_source=source))
    assert GSA_ADVANTAGE_DIRECT not in notes(prep) and "GSA Advantage was not checked" not in json.dumps(prep.result)
    assert "GSA" in [row["type"] for row in prep.result["answers"]["price_sources"]]


async def test_a_gsa_source_with_no_amount_is_no_price_and_the_requestor_is_still_sent_there(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    _one_price(preparing)
    prep = await run(ready_to_run, brief=Brief(what=WHAT, why="x", estimated_cost="0.00",
                                               estimate_source="GSA Advantage"))
    assert GSA_ADVANTAGE_DIRECT in notes(prep)
