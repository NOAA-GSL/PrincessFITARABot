"""The whole preparation: steps 1 to 7, the shared time limit, failures and notes."""
import asyncio
import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.config import get_settings
from app.estimates import store as estimate_store
from app.llm.base import SearchResult
from app.models.estimate import Estimate, EstimateLine, PriceSource
from app.preparation import itemise, mandatory, reading, reasonable, runner, store, vendor
from app.preparation.models import NO_SEARCH, STOPPED, TIMED_OUT, UNREACHABLE, Brief, Preparation, now_iso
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
CSP_NOT_SEARCHED = mandatory.not_searchable_sentence(CSP)


def searched_and_found_nothing(name: str) -> SearchResult:
    """As the search service reports a search for the source that gave no price."""
    return SearchResult(text=NOTHING, search_queries=[f"{name} price"])


def mandatory_replies(provider: FakeAgentProvider, **found: SearchResult | Exception) -> None:
    """Script the three searched mandatory sources: nothing found, unless ``found`` gives a reply.

    Set before any item's needle: a mandatory-source prompt holds the item
    too, and the first needle that matches a prompt answers it.
    """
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
        f"{CSP_NOT_SEARCHED} AbilityOne lists the item with a price (checked by web search). {unicor_sentence}"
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
    # CSP Enterprises is not searched for, and the search for UNICOR found no price: both are said.
    assert result["flags"] == [{"kind": "note", "text": CSP_NOT_SEARCHED}, {"kind": "note", "text": unicor_sentence}]
    assert [(s.step, s.outcome) for s in prep.steps] == [
        ("itemise", "ok"), ("read", "ok"), ("research", "ok"), ("mandatory", "ok"),
        ("vendor", "ok"), ("reasonable", "ok"), ("forms", "ok")]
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
    assert {"kind": "third_party", "text": runner.THIRD_PARTY.format(name="Amazon Marketplace")} in result["flags"]
    # Fields this build does not prepare are left for the requestor.
    for left_out in ("vendor_contact", "sec508_standards", "third_party_processor", "third_party_why",
                     "sec889", "green", "green_why"):
        assert left_out not in result["answers"]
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
        CSP_NOT_SEARCHED,
        "AbilityOne could not be confirmed either way by web search; check AbilityOne directly.",
        "UNICOR could not be confirmed either way by web search; check UNICOR directly.",
        runner.NO_STATEMENT, runner.NO_PACKAGE,
    ]
    assert not [text for text in notes(prep) if "does not list" in text]
    assert [(s.step, s.outcome) for s in prep.steps][2:] == [
        ("research", "no_answer"), ("mandatory", "no_answer"), ("vendor", "skipped"),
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
            f"priced the item, and it is a GSA source. {mandatory.not_read_sentence()} "
            f"{NO_PRICE_ON_ABILITYONE} {NO_PRICE_ON_UNICOR}"),
    }
    assert prep.result["reasons"] == {"purchase_kind": reading.NO_SERVICE_WORD_REASON,
                                      "third_party": runner.THIRD_PARTY_REASON}
    assert notes(prep) == [runner.ITEMS_GUESSED, runner.NOT_READ, mandatory.not_read_sentence(),
                           NO_PRICE_ON_ABILITYONE, NO_PRICE_ON_UNICOR]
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
        f"{CSP_NOT_SEARCHED} {NO_PRICE_ON_ABILITYONE} {NO_PRICE_ON_UNICOR}")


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
    lines = [_line("a", *[(f"shop{n:02d}.example", 100.0 + n) for n in range(59)], ("zz-cheapest.example", 1.0))]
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
        filled = sentence.format(item=item, named=99, kept=50, found=99, count=99, every="every item",
                                 settled="not an IT", read="not an IT", label="x" * runner.MAX_LABEL_IN_FLAG,
                                 name="Amazon Marketplace", names="GSA OS4, AbilityOne and UNICOR", were="were")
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
    assert notes(prep) == [CSP_NOT_SEARCHED, not_checked]
    answers = prep.result["answers"]
    assert [row["type"] for row in answers["price_sources"]] == ["GSA", "Open market", "Mandatory source"]
    assert answers["price_reasonable"] == (
        "3 sources with a website priced the item, from $389.00 to $412.50. "
        "AbilityOne (abilityone.gov) at $395.00 is suggested because it is a mandatory source. "
        f"{CSP_NOT_SEARCHED} AbilityOne lists the item with a price (checked by web search). {not_checked}")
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

    async def hangs(provider: object, found: object, lines: object, *, time_limit: float | None = None):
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
    # Whatever it had found went with it: no finding, no mandatory row, no such reason.
    assert notes(prep) == [CSP_NOT_SEARCHED, not_checked]
    answers = prep.result["answers"]
    assert [row["type"] for row in answers["price_sources"]] == ["GSA", "Open market"]
    assert answers["price_reasonable"] == (
        "2 sources with a website priced the item, from $389.00 to $412.50. "
        "GSA Advantage (gsaadvantage.gov) at $389.00 is suggested because it is a GSA source. "
        f"{CSP_NOT_SEARCHED} {not_checked}")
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
    limit(monkeypatch, 10)
    monkeypatch.setattr(runner, "FORMS_BY", 0.1)
    generate, release = runner._generate, threading.Event()

    def held_up(intake_id: str) -> None:
        release.wait(20)
        generate(intake_id)

    monkeypatch.setattr(runner, "_generate", held_up)
    answer_everything(preparing)
    try:
        prep = await run(ready_to_run)
        assert prep.status == "ready" and outcomes(prep)["forms"] == "error:TimeoutError"
        assert notes(prep)[-1] == runner.FORMS_UNFINISHED
        assert fake_filler.calls == []
    finally:
        release.set()
    # The generation was not stopped: it carries on by itself.
    for _ in range(200):
        if (ready_to_run / "packages" / f"pkg-{REF}" / "package.json").exists() \
                and package(ready_to_run)["status"] == "completed":
            break
        await asyncio.sleep(0.02)
    assert package(ready_to_run)["status"] == "completed" and sorted(fake_filler.calls) == CARD_FORMS_IT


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
    assert mandatory.not_read_sentence() not in runner._not_checked(read, "error:TimeoutError").sentences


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


@pytest.mark.parametrize("stored", ["{not json", "[]", '{"intake_id": 5}', "\xff\xfe"])
async def test_a_stored_estimate_that_cannot_be_read_is_replaced_like_any_other(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, stored: str) -> None:
    estimate_store.estimate_path(ready_to_run, REF).write_bytes(stored.encode("latin-1"))
    answer_everything(preparing)
    prep = await run(ready_to_run)
    assert prep.status == "ready" and outcomes(prep)["forms"] == "ok"
    assert [line.description for line in estimate_store.load(ready_to_run, REF).lines] == ["Thermal label printer"]
