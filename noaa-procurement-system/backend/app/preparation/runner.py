"""Prepare a purchase in the background: steps 1 to 7 of the design, inside one time limit.

What comes out goes into a purchase file after a person has checked it, so
the run never says more than it found. A step that fails, or that the run
had to stop for want of time, does not stop the others: what it would have
filled is left out, and a note says it was not checked, never that nothing
was there. Only when every step that needs the model ended in an error is
the whole run reported as failed.

The time limit is shared out (see READ_BY, SEARCH_BY, FORMS_BY), so that
the run ends inside it with whatever it has. It is counted from the moment
the preparation was asked for: past it, a reader is told the run is lost
(app.preparation.models.Preparation.is_stale).

The run writes its result once, at the end, and only while it is still the
preparation's current run: a newer request replaces it, as research runs are
replaced (see app.research.runner). It changes the intake and the estimate
only while it holds the preparation's lock and has found itself still the
current run (app.preparation.store.if_current): a newer request, or the
removal of the intake, comes wholly before such a change or wholly after,
so an intake removed meanwhile, or its number given to someone else, is
left alone.

Nothing a model wrote is logged here: errors by their type, the rest by
counts.
"""
import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, TypeVar
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException

from app.api.routes import packages as packages_route
from app.api.routes.intake import load_intake, save_intake
from app.config import get_settings
from app.estimates import store as estimate_store
from app.llm.base import LLMProvider
from app.llm.factory import LLMProviderError, get_cached_llm_provider
from app.models.estimate import Estimate, EstimateLine, EstimateResponse, PriceSource
from app.models.package import PackageGenerateRequest, PackageStatus
from app.preparation import itemise, mandatory, reading, reasonable, store, vendor
from app.preparation.common import NO_ANSWER, OK, SKIPPED, error_outcome, is_error
from app.preparation.models import (
    NO_SEARCH,
    STOPPED,
    TIMED_OUT,
    UNREACHABLE,
    Brief,
    Preparation,
    StepName,
    StepRecord,
    now_iso,
)
from app.research import runner as research_runner
from app.research.findings import ResearchContext
from app.text_clean import clean

logger = logging.getLogger(__name__)
T = TypeVar("T")

SCHEMA = 1
# How the time limit is shared: the part of it by which each stage must have
# ended. Steps 1 and 2 run side by side, and so do steps 3 and 4, which get
# whatever the first two left. Step 7 cannot be interrupted once it has
# begun (it runs in a worker thread), so it gets its own share and the run
# does not wait for it beyond that. The rest is for storing the result.
READ_BY = 0.35
SEARCH_BY = 0.80
FORMS_BY = 0.95
# Step 4 ends by itself at SEARCH_BY, with what it has (see
# app.preparation.mandatory.check). Should it not, the run stops it this much
# of the time limit later.
SEARCH_GRACE = 0.03
# Steps that need the model. When all of them fail, the agent could not be reached.
_MODEL_STEPS: tuple[StepName, ...] = ("itemise", "read", "research", "mandatory")
# The intake has no construction kind; construction has a period of performance, like a service.
_KIND_FOR_INTAKE = {"Supplies": "supply", "Services": "service", "Construction": "service"}
# The workflow app's limits: rows in one list, entries among the sources,
# characters in one flag (it cuts a longer one, wherever that falls).
MAX_ROWS = 50
MAX_SOURCES = 50
MAX_FLAG_TEXT = 500
MAX_ITEM_IN_NOTE = 80
MAX_LABEL_IN_FLAG = 300
MAX_MODEL_NAME = 100

# Note flags: sentences a requestor reads in the workflow app.
ITEMS_GUESSED = ("The items could not be read from the request; the whole request is listed as one "
                 "item. Check the item list.")
TOO_MANY = ("The request names {named} items; only the first {kept} were researched. "
            "Add the others in the workflow app.")
# With no reading (step 2 gave none): what was not done, and what is left to the requestor.
NOT_READ = ("The agent could not read the purchase. It was not screened against the prohibited items or "
            "the kinds of purchase that need an extra approval: check both yourself. The kind of purchase "
            "was guessed from its wording. Whether it is an IT purchase and whether it will be accountable "
            "property are left for you to answer.")
NOT_READ_IT_SETTLED = ("The agent could not read the purchase. It was not screened against the prohibited "
                       "items or the kinds of purchase that need an extra approval: check both yourself. The "
                       "kind of purchase was guessed from its wording. Whether it will be accountable "
                       "property is left for you to answer.")
INTAKE_NOT_UPDATED = ("The request could not be read or updated in PrincessFITARABot, so forms generated from it "
                      "may not carry the IT answer and the kind of purchase given here. Check the forms.")
IT_SETTLED_REASON = "A person answered this in the workflow app."
IT_HARDWARE_REASON = "It was read as computer hardware or a computer peripheral."
IT_DISAGREES = ("A person answered that this is {settled} purchase, and that answer is kept. The agent's own "
                "reading was that it is {read} purchase. Check the answer.")
PROHIBITED = "This may include a prohibited item: {label}."
EXTRA_APPROVAL = "This may need an extra approval: {label}."
NO_PRICE = 'No price was found for "{item}". Add one in the workflow app.'
NOT_PRICED = ('The price research for "{item}" failed or did not finish, so it has no price. '
              "Add one in the workflow app.")
UNLISTED = ('A price for "{item}" came from a source whose web address could not be used. That source is '
            "not among the price sources, but the item's unit price counts its price: check the unit price.")
MANY_PARTIAL = ("{count} sources priced only some of the items; each says so in the price sources, and "
                "none was compared with the others.")
TOO_MANY_ROWS = "{found} price sources were found; only {kept} are listed."
NO_VENDOR = ("No vendor is suggested: no source with a website priced {every}. "
             "Choose one in the workflow app.")
THIRD_PARTY = ("The suggested vendor's site is {name}, a marketplace or payment processor. "
               "Check who the seller is before buying.")
THIRD_PARTY_REASON = ("The suggested vendor's site is not on the list of marketplaces and payment "
                      "processors. How the vendor takes payment was not checked.")
NO_STATEMENT = ("No price source could be listed, so there is no statement of why the price is fair and "
                "reasonable.")
STATEMENT_TOO_LONG = ("Prices were found, but the statement of why the price is fair and reasonable would "
                      "not fit its field. Write it from the price sources.")
NO_PACKAGE = ("No forms were generated because an item has no price. Add a price in the workflow app, "
              "or finish the package in PrincessFITARABot's wizard.")
OLD_PACKAGE = "Forms generated earlier are still stored; they may not match these answers."
FORMS_FAILED = "The forms could not be generated. Generate them in PrincessFITARABot's wizard."
FORMS_NO_TIME = ("There was no time left to generate the forms. Generate them in PrincessFITARABot's "
                 "wizard, or ask the agent to prepare the request again.")
FORMS_UNFINISHED = ("The forms were still being generated when the preparation ended; they may be ready "
                    "shortly. If they are not, generate them in PrincessFITARABot's wizard.")
FORMS_INCOMPLETE = ("The forms were generated, but a document is missing from the package. Check it in "
                    "PrincessFITARABot's wizard.")


def get_provider() -> LLMProvider | None:
    """The configured LLM provider, or None when it cannot start."""
    try:
        return get_cached_llm_provider()
    except LLMProviderError as e:
        logger.warning("LLM provider unavailable for preparations: %s", type(e).__name__)
        return None


class _Failed(Exception):
    """The run cannot give an answer; ``message`` is for the requestor."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class _Superseded(Exception):
    """The preparation now belongs to a newer run, or is gone."""


@dataclass
class _Run:
    output_dir: Path
    intake_id: str
    run_id: str
    brief: Brief
    provider: LLMProvider
    # The time limit, and when it began to run (time.monotonic).
    limit: float
    began: float
    steps: list[StepRecord] = field(default_factory=list)
    answers: dict[str, Any] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    sources: list[dict[str, str]] = field(default_factory=list)
    flags: list[dict[str, str]] = field(default_factory=list)
    # Whether the run stopped a step itself, for want of time.
    cut: bool = False

    def time_left(self, by: float = 1.0) -> float:
        """Seconds until the share ``by`` of the time limit has passed; never less than nothing."""
        return max(0.0, self.began + self.limit * by - time.monotonic())

    def begin(self, step: StepName) -> StepRecord:
        record = StepRecord(step=step, started_at=now_iso())
        self.steps.append(record)
        return record

    @staticmethod
    def end(record: StepRecord, outcome: str) -> None:
        record.finished_at = now_iso()
        record.outcome = outcome

    def outcome(self, step: StepName) -> str | None:
        return next((record.outcome for record in self.steps if record.step == step), None)

    def note(self, text: str | None) -> None:
        if text:
            self.flags.append({"kind": "note", "text": text})


def _yes_no(value: bool) -> str:
    return "Yes" if value else "No"


def _item(line: EstimateLine) -> str:
    """An item as a note names it. The text is a model's or a person's: whatever shows it escapes it."""
    return clean(line.description, MAX_ITEM_IN_NOTE, normalise=False)


def _mine(run: _Run) -> bool:
    current = store.load(run.output_dir, run.intake_id)
    return current is not None and current.run_id == run.run_id


async def _still_mine(run: _Run) -> None:
    """Raise unless this run is still the preparation's own.

    Asked before the run changes anything that is not its own record: the
    intake, the estimate, the package. Removing an intake removes its
    preparation, and a new request gives it another run.
    """
    if not await asyncio.to_thread(_mine, run):
        raise _Superseded


async def _if_mine(run: _Run, fn: Callable[..., T], *args: object) -> T:
    """Call ``fn`` in a worker thread, only if this run is still the preparation's own, and while it stays so.

    For whatever the run changes that is not its own record: the intake and
    the estimate. The check and the change are one step, made holding the
    preparation's lock (app.preparation.store.if_current): removing an
    intake removes its preparation, a new request gives it another run, and
    either waits until ``fn`` has ended or has happened before it is called.
    Raises ``_Superseded`` without calling ``fn`` when the run is not current.
    """
    try:
        return await asyncio.to_thread(store.if_current, run.output_dir, run.intake_id, run.run_id, partial(fn, *args))
    except store.NotCurrentError:
        raise _Superseded from None


# ── Steps 1 and 2 ────────────────────────────────────────────────────────────
async def _itemise(run: _Run) -> itemise.ItemiseResult:
    """Step 1. Never raises: stopped for want of time, it falls back to the text itself, as on any failure."""
    record = run.begin("itemise")
    # No more items than the workflow app takes rows.
    most = min(max(1, get_settings().PREPARATION_MAX_ITEMS), MAX_ROWS)
    try:
        found = await asyncio.wait_for(itemise.itemise(run.provider, run.brief.what, most), run.time_left(READ_BY))
    except TimeoutError as e:
        run.cut = True
        found = itemise.ItemiseResult(itemise.fallback(run.brief.what), error_outcome(e), 1)
    run.end(record, found.outcome)
    return found


async def _read(run: _Run) -> reading.ReadResult:
    """Step 2. Never raises: stopped for want of time, only the classifier's kind is left, as on any failure."""
    record = run.begin("read")
    try:
        read = await asyncio.wait_for(reading.read_purchase(run.provider, run.brief), run.time_left(READ_BY))
    except TimeoutError as e:
        run.cut = True
        read = reading.ReadResult(None, error_outcome(e), *reading.classifier_kind(run.brief.what))
    run.end(record, read.outcome)
    return read


def _apply_items(run: _Run, items: itemise.ItemiseResult) -> None:
    if items.outcome != OK:
        run.note(ITEMS_GUESSED)
    if items.named > len(items.items):
        run.note(TOO_MANY.format(named=items.named, kept=len(items.items)))


def _a_purchase(is_it: bool) -> str:
    return "an IT" if is_it else "not an IT"


def _apply_reading(run: _Run, read: reading.ReadResult) -> bool | None:
    """Put step 2's answers and flags into the result. Returns the IT answer for the intake, or None.

    A person's settled answer to "is this IT" (Brief.is_it_purchase) is the
    answer; the model's own reading is then kept only as a note when it
    differs. With nobody's answer, the reading is: hardware counts as IT
    even where the model said "not IT" beside it. With neither, the answer
    is left out.
    """
    run.answers["purchase_kind"] = read.kind
    run.reasons["purchase_kind"] = read.kind_reason
    found = read.reading
    settled = run.brief.is_it_purchase
    read_it = None if found is None else (found.is_it or found.is_it_hardware)
    is_it = settled if settled is not None else read_it
    if is_it is not None:
        run.answers["is_it"] = _yes_no(is_it)
        run.answers["sec508"] = "Yes" if is_it else "Not applicable"
        if settled is not None:
            run.reasons["is_it"] = IT_SETTLED_REASON
        else:
            # The reading's own reason for its answer; the hardware reason only where "not IT" was
            # overridden because the purchase was read as hardware.
            overridden = found.is_it_hardware and not found.is_it
            run.reasons["is_it"] = IT_HARDWARE_REASON if overridden else found.is_it_reason
    if found is None:
        run.note(NOT_READ if settled is None else NOT_READ_IT_SETTLED)
        return is_it
    if settled is not None and read_it != settled:
        run.note(IT_DISAGREES.format(settled=_a_purchase(settled), read=_a_purchase(read_it)))
    run.answers["is_property"] = _yes_no(found.is_property)
    run.reasons["is_property"] = found.is_property_reason
    # The keys exactly as the workflow app sent them: it takes no other.
    run.answers["extra_approvals"] = list(found.extra_approvals)
    for label in found.prohibited:
        run.flags.append({"kind": "prohibited",
                          "text": PROHIBITED.format(label=clean(label, MAX_LABEL_IN_FLAG))})
    labels = dict(run.brief.extra_approvals)
    for key in found.extra_approvals:
        run.flags.append({"kind": "extra_approval", "key": key,
                          "text": EXTRA_APPROVAL.format(label=clean(labels.get(key, key), MAX_LABEL_IN_FLAG))})
    return is_it


def _update_intake(output_dir: Path, intake_id: str, is_it: bool | None, read: reading.ReadResult) -> bool:
    """Write the IT answer and the kind into the intake, so the package gets the right forms.

    The IT answer, a person's or the reading, is written whatever the intake
    held: the workflow app sends "not IT" while the question is unanswered.
    With neither, the intake keeps what it had. The kind is written only
    where the intake's own was suggested, not chosen by a person.

    Returns whether the intake now holds them. False when it could not be
    read or written: forms made from it may then not match the answers, and
    the run says so. Called holding the preparation's lock (see ``_if_mine``),
    so no other run of the preparation writes the intake in between; the
    intake has no lock of its own against its other writers.
    """
    sessions_dir = Path(output_dir) / "sessions"
    try:
        data = load_intake(intake_id, sessions_dir)
    except (HTTPException, OSError, ValueError) as e:
        # Removed meanwhile, or not to be read.
        logger.warning("The intake of a preparation could not be read: %s", type(e).__name__)
        return False
    if not isinstance(data, dict):
        return False
    changed = False
    if is_it is not None and data.get("is_it_purchase") is not is_it:
        data["is_it_purchase"] = is_it
        changed = True
    # A kind with a reason was suggested; one without was chosen by a person.
    if data.get("requirement_kind_reason") is not None:
        kind = _KIND_FOR_INTAKE[read.kind]
        if (data.get("requirement_kind"), data.get("requirement_kind_reason")) != (kind, read.kind_reason):
            data["requirement_kind"], data["requirement_kind_reason"] = kind, read.kind_reason
            changed = True
    if changed:
        data["updated_at"] = now_iso()
        try:
            save_intake(intake_id, data, sessions_dir)
        except OSError as e:
            logger.warning("The intake of a preparation could not be written: %s", type(e).__name__)
            return False
    return True


# ── Step 3 ───────────────────────────────────────────────────────────────────
def _new_estimate(run: _Run, items: list[itemise.DraftItem], research_run_id: str) -> tuple[list[EstimateLine], list[str]]:
    """Replace the intake's estimate with the items, marked for research. Returns the lines and those marked.

    Called holding the preparation's lock (see ``_if_mine``). A stored
    estimate that cannot be read is replaced like any other: nothing of it
    can be kept, and left in place it would stop this run and every later one.
    """
    lines = [
        EstimateLine(id=uuid4().hex[:12], description=item.description, part_number=item.part_number,
                     manufacturer=item.manufacturer, quantity=item.quantity)
        for item in items
    ]
    started: list[str] = []

    def replace(current: Estimate | None) -> Estimate:
        now = now_iso()
        started[:] = research_runner.mark_running(lines, research_run_id)
        return Estimate(intake_id=run.intake_id, lines=lines,
                        created_at=current.created_at if current else now, updated_at=now)

    try:
        estimate_store.load(run.output_dir, run.intake_id)
    except ValueError as e:                 # not JSON, or not an estimate
        logger.warning("The unreadable estimate of a preparation is replaced: %s", type(e).__name__)
        estimate_store.delete(run.output_dir, run.intake_id)
    estimate_store.mutate(run.output_dir, run.intake_id, replace)
    return lines, started


class _NothingToSettle(Exception):
    pass


def _settle_research(output_dir: Path, intake_id: str, research_run_id: str) -> list[EstimateLine]:
    """The estimate's lines as they are stored now, with none left ``running`` by this run's research.

    Research that was stopped leaves its unfinished lines marked as running;
    here they are marked failed, as a search that ran out of time is, so
    that nothing waits on them. A line another run has taken is not touched.
    """
    def unfinished(line: EstimateLine) -> bool:
        return line.research_status == "running" and line.research_run_id == research_run_id

    def apply(current: Estimate | None) -> Estimate:
        if current is None or not any(unfinished(line) for line in current.lines):
            raise _NothingToSettle
        for line in current.lines:
            if unfinished(line):
                line.research_status = "failed"
                line.research_note = research_runner.TIMED_OUT
        return current

    if not estimate_store.exists(output_dir, intake_id):
        return []
    try:
        return list(estimate_store.mutate(output_dir, intake_id, apply).lines)
    except _NothingToSettle:
        estimate = estimate_store.load(output_dir, intake_id)
        return list(estimate.lines) if estimate else []


def _research_outcome(lines: list[EstimateLine], stopped: str | None) -> str:
    if any(line.sources for line in lines):
        # Some of it may be missing all the same: a note names each item left without a price.
        return OK
    if stopped:
        return stopped
    if lines and all(line.research_status == "failed" for line in lines):
        return "error:ResearchFailed"
    return NO_ANSWER


async def _research(run: _Run, record: StepRecord, lines: list[EstimateLine], started: list[str],
                    research_run_id: str) -> list[EstimateLine]:
    """Step 3: the existing research on the new estimate. Returns the lines with what it found.

    Never raises. Each line's result is stored as it lands, so research
    stopped for want of time keeps the prices it had found.
    """
    stopped: str | None = None
    try:
        # No quote is involved, so no vendor is excluded.
        await asyncio.wait_for(
            research_runner.run(run.output_dir, run.intake_id, started, research_run_id, run.provider,
                                ResearchContext()),
            run.time_left(SEARCH_BY),
        )
    except TimeoutError as e:
        run.cut = True
        stopped = error_outcome(e)
    except Exception as e:
        # Type only: the text of an error can echo a prompt.
        logger.warning("Price research for a preparation failed: %s", type(e).__name__)
        stopped = error_outcome(e)
    try:
        stored = await asyncio.to_thread(_settle_research, run.output_dir, run.intake_id, research_run_id)
    except Exception as e:
        logger.warning("The estimate of a preparation could not be read: %s", type(e).__name__)
        stored, stopped = [], stopped or error_outcome(e)
    # The items this run made, each as it is stored now: a line removed
    # meanwhile is kept as it was made, without a price.
    by_id = {line.id: line for line in stored}
    found = [by_id.get(line.id, line) for line in lines]
    run.end(record, _research_outcome(found, stopped))
    return found


# ── Step 4 ───────────────────────────────────────────────────────────────────
def _not_checked(found: reading.Reading | None, outcome: str) -> mandatory.MandatoryResult:
    """What is said of the mandatory sources when the run had to stop their check itself.

    The check ends by itself when its time runs out and keeps what it
    found. This is for a check that did not: whatever it had found is lost
    with it, so nothing is said to have been found or not found. Every
    source it would have searched for was "not checked", in the check's own
    words for that. No findings, so that no source is called a mandatory
    one beside a sentence saying it was not checked.
    """
    rules = mandatory.applicable_rules(found)
    sentences = [mandatory.not_read_sentence()] if found is None else []
    sentences += [mandatory.not_searchable_sentence(rule) for rule in rules if not rule.sites]
    searched = [rule for rule in rules if rule.sites]
    if searched:
        sentences.append(mandatory.out_of_time_sentence(searched))
    return mandatory.MandatoryResult([], sentences, list(sentences), outcome,
                                     {rule.key: 0 for rule in searched}, True)


async def _mandatory(run: _Run, record: StepRecord, found: reading.Reading | None,
                     lines: list[EstimateLine]) -> mandatory.MandatoryResult:
    """Step 4, inside its share of the time limit.

    The check is given what is left of that share and ends by itself when
    it runs out, with what it has: the findings and the sentences for what
    finished, and "not checked" for what did not. The run stops it from
    outside only if it has not ended a little later.

    A provider whose ``search`` cannot take the HTTP limit makes the check
    raise TypeError: a programming error, which is not caught here as a step
    that failed, so that it is never reported as a source "not checked".
    """
    try:
        checked = await asyncio.wait_for(
            mandatory.check(run.provider, found, lines, time_limit=run.time_left(SEARCH_BY)),
            run.time_left(SEARCH_BY + SEARCH_GRACE),
        )
    except TimeoutError as e:
        checked = _not_checked(found, error_outcome(e))
    if checked.cut:
        run.cut = True
    run.end(record, checked.outcome)
    return checked


# ── Steps 5 and 6 ────────────────────────────────────────────────────────────
def _is_unlisted(source: PriceSource) -> bool:
    """Whether a source with a price is no row of the price sources (see app.preparation.vendor.build_rows).

    A web address that cannot be used (its host is no plain name), or what
    a search found with a reference that is no web address. What a person
    entered with a reference that is no web address at all is a row.
    """
    if vendor.web_link(source.reference):
        return False
    reference = source.reference if isinstance(source.reference, str) else ""
    return source.found_by != "user" or reference.lstrip().lower().startswith(("http:", "https:"))


def _fits(text: str | None, instead: str | None) -> str | None:
    """``text`` when the workflow app shows a flag of that length whole, else ``instead``."""
    return text if text is None or len(text) <= MAX_FLAG_TEXT else instead


def _apply_prices(run: _Run, lines: list[EstimateLine], rows: list[vendor.PriceRow],
                  chosen: vendor.PriceRow | None, checked: mandatory.MandatoryResult) -> None:
    """The items, the price sources, the suggested vendor and the notes on them. Call after vendor.choose."""
    run.answers["items"] = [vendor.item_answer(line) for line in lines]
    partial = sum(1 for row in rows if row.partial(lines))
    run.note(_fits(vendor.partial_note(rows, lines), MANY_PARTIAL.format(count=partial)))
    disagree = vendor.disagreements(rows)
    run.note(_fits(vendor.disagreement_note(disagree), vendor.disagreement_note(disagree, named=False)))
    shown = rows[:MAX_ROWS]
    if len(rows) > MAX_ROWS:
        if chosen is not None and not any(row is chosen for row in shown):
            shown[-1] = chosen
        run.note(TOO_MANY_ROWS.format(found=len(rows), kept=len(shown)))
    if shown:
        run.answers["price_sources"] = [vendor.answer_row(row, lines) for row in shown]
    if chosen is not None and chosen.site:
        # The site the row stands for, not the page its link is on.
        front = vendor.website(f"https://{chosen.site}/")
        if front:
            run.answers["vendor_website"] = front
        marketplace = vendor.third_party(chosen.link) or vendor.third_party(front)
        run.answers["third_party"] = _yes_no(marketplace is not None)
        if marketplace:
            run.flags.append({"kind": "third_party", "text": THIRD_PARTY.format(name=marketplace)})
        else:
            run.reasons["third_party"] = THIRD_PARTY_REASON
    elif rows:
        # None priced every item, or the only one that did has no website.
        run.note(NO_VENDOR.format(every="the item" if len(lines) == 1 else "every item"))
    run.sources = vendor.cited_sources(lines, checked.findings)[:MAX_SOURCES]


# ── Step 7 ───────────────────────────────────────────────────────────────────
def _package_dir(output_dir: Path, intake_id: str) -> Path:
    return Path(output_dir) / "packages" / f"pkg-{intake_id}"


def _earlier_forms(output_dir: Path, intake_id: str) -> bool:
    """Whether a package that can be used is stored for the intake."""
    try:
        record = packages_route.current_record(_package_dir(output_dir, intake_id))
    except Exception:
        return False
    return record is not None and record.get("status") in packages_route.READY


def _generate(intake_id: str) -> None:
    """Start a package for the intake and make its documents, here and now. Blocks; raises what they raise.

    As the service API does it: nobody is signed in, and the package is the
    intake's owner's. ``start_package`` queues the documents as a background
    task of a request; there is no request here, so it is run at once.
    """
    tasks = BackgroundTasks()
    packages_route.start_package(PackageGenerateRequest(intake_id=intake_id), tasks, get_settings())
    for task in tasks.tasks:
        task.func(*task.args, **task.kwargs)


def _generated_since(output_dir: Path, intake_id: str, began: datetime) -> dict | None:
    """The package's record when it was completed after ``began``, else None.

    A generation that failed, or was overtaken, leaves an earlier package
    in place, still marked completed: only one completed since this step
    began holds this run's forms.
    """
    record = packages_route.current_record(_package_dir(output_dir, intake_id))
    if record is None or record.get("status") != PackageStatus.COMPLETED.value:
        return None
    try:
        completed = datetime.fromisoformat(record.get("completed_at"))
    except (TypeError, ValueError):
        return None
    return record if completed >= began else None


def _ended_late(generation: "asyncio.Future[None]") -> None:
    """Log how a generation ended that the run had stopped waiting for. By type: an error's text is not logged."""
    if not generation.cancelled() and generation.exception() is not None:
        logger.warning("Forms for a preparation failed after it ended: %s", type(generation.exception()).__name__)


async def _forms(run: _Run) -> str:
    """Step 7: the package for the intake's path, as the generator makes it. Returns the step's outcome.

    ``output_dir`` must be the configured one: the generator reads the setting.
    """
    estimate = await asyncio.to_thread(estimate_store.load, run.output_dir, run.intake_id)
    if estimate is None or not EstimateResponse.from_estimate(estimate).ready:
        run.note(NO_PACKAGE)
        return SKIPPED
    wait = run.time_left(FORMS_BY)
    if wait <= 0:
        run.note(FORMS_NO_TIME)
        return SKIPPED
    await _still_mine(run)
    began = datetime.now(UTC)
    # Generation blocks and cannot be interrupted, so it runs in a worker
    # thread and is waited for only as long as the time limit allows:
    # shielded, it then carries on by itself and the package appears later.
    generation = asyncio.get_running_loop().run_in_executor(None, _generate, run.intake_id)
    try:
        await asyncio.wait_for(asyncio.shield(generation), wait)
    except TimeoutError as e:
        run.cut = True
        generation.add_done_callback(_ended_late)
        run.note(FORMS_UNFINISHED)
        return error_outcome(e)
    except Exception as e:
        logger.warning("Forms for a preparation failed: %s", type(e).__name__)
        run.note(FORMS_FAILED)
        return error_outcome(e)
    record = await asyncio.to_thread(_generated_since, run.output_dir, run.intake_id, began)
    if record is None:
        run.note(FORMS_FAILED)
        return "error:PackageFailed"
    if record.get("validation_issues"):
        run.note(FORMS_INCOMPLETE)
    return OK


async def _forms_step(run: _Run) -> None:
    record = run.begin("forms")
    outcome = await _forms(run)
    run.end(record, outcome)
    # Whatever stopped this run's forms, an earlier package may still be there.
    if outcome != OK and await asyncio.to_thread(_earlier_forms, run.output_dir, run.intake_id):
        run.note(OLD_PACKAGE)


def _result(run: _Run) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "answers": run.answers,
        "reasons": run.reasons,
        "sources": run.sources,
        "flags": run.flags,
        "model": str(run.provider.model_name)[:MAX_MODEL_NAME],
        "prepared_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        "sample": False,
    }


async def _prepare(run: _Run) -> dict[str, Any]:
    # 1 and 2, side by side: itemise, and read the purchase. Neither needs the other.
    items, read = await asyncio.gather(_itemise(run), _read(run))
    _apply_items(run, items)
    is_it = _apply_reading(run, read)
    # The intake carries the IT answer and the kind to the forms.
    if not await _if_mine(run, _update_intake, run.output_dir, run.intake_id, is_it, read):
        run.note(INTAKE_NOT_UPDATED)

    # 3 and 4, side by side: price research (existing) and the mandatory
    # sources. Both search for the same items, the lines of a fresh estimate.
    research_record = run.begin("research")
    research_run_id = uuid4().hex[:12]
    lines, started = await _if_mine(run, _new_estimate, run, items.items, research_run_id)
    mandatory_record = run.begin("mandatory")
    searches = (
        asyncio.ensure_future(_research(run, research_record, lines, started, research_run_id)),
        asyncio.ensure_future(_mandatory(run, mandatory_record, read.reading, lines)),
    )
    try:
        lines, checked = await asyncio.gather(*searches)
    finally:
        for search in searches:
            search.cancel()
    for line in lines:
        if not vendor.item_answer(line)["unit_price"]:
            searched = line.research_status == "done"
            run.note((NO_PRICE if searched else NOT_PRICED).format(item=_item(line)))
        if any(_is_unlisted(source) for source in line.sources):
            run.note(UNLISTED.format(item=_item(line)))
    for text in checked.notes:
        run.note(text)

    if all(is_error(run.outcome(step)) for step in _MODEL_STEPS):
        raise _Failed(TIMED_OUT if run.cut else UNREACHABLE)

    # 5. Suggest a vendor (no model). The rows are built from the findings of
    # the same check whose sentences step 6 is given.
    record = run.begin("vendor")
    rows = vendor.build_rows(lines, checked.findings)
    chosen = vendor.choose(rows, lines)
    run.end(record, OK if chosen else (NO_ANSWER if rows else SKIPPED))
    _apply_prices(run, lines, rows, chosen, checked)

    # A step that looks the suggested vendor up elsewhere goes here: after
    # the suggestion, before the statement and the forms. ``chosen`` is None
    # when no vendor is suggested; ``run.time_left(SEARCH_BY)`` is what the
    # searches left of their share.

    # 6. Why the price is fair and reasonable (no model): written from the rows and step 4's sentences.
    record = run.begin("reasonable")
    # The sentences and what the check came back for are those of the same check as the findings.
    evidence = reasonable.evidence_from(rows, lines, checked.sentences, checked.answered)
    text, outcome = await reasonable.statement(run.provider, evidence)
    run.end(record, outcome)
    if text:
        run.answers["price_reasonable"] = text
    else:
        run.note(NO_STATEMENT if outcome == SKIPPED else STATEMENT_TOO_LONG)

    # 7. Forms.
    await _forms_step(run)
    return _result(run)


def _finish(output_dir: Path, intake_id: str, run_id: str, steps: list[StepRecord],
            result: dict[str, Any] | None, message: str | None) -> None:
    """Store the outcome, unless the preparation is gone or belongs to a newer run."""
    if store.load(output_dir, intake_id) is None:
        return

    def apply(current: Preparation | None) -> Preparation:
        if current is None or current.run_id != run_id:
            raise _Superseded
        current.steps = steps
        current.finished_at = now_iso()
        if result is not None:
            current.status, current.result, current.message = "ready", result, None
        else:
            current.status, current.result, current.message = "failed", None, message
        return current

    try:
        store.mutate(output_dir, intake_id, apply)
    except _Superseded:
        pass


def _age(preparation: Preparation, limit: float) -> float:
    """How long ago the preparation was asked for, in seconds: from nothing to the whole time limit."""
    try:
        asked = datetime.fromisoformat(preparation.started_at)
    except ValueError:
        return 0.0
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo=UTC)
    return min(max((datetime.now(UTC) - asked).total_seconds(), 0.0), max(limit, 0.0))


async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
    """Prepare the purchase and store the outcome. Never raises: it runs as a background task.

    The preparation must be stored already, pending, under ``run_id``: a
    run that does not find it so does nothing.
    """
    output_dir = Path(output_dir)
    try:
        limit = float(get_settings().PREPARATION_TIMEOUT_SECONDS)
        current = await asyncio.to_thread(store.load, output_dir, intake_id)
        if current is None or current.run_id != run_id:
            return
        began = time.monotonic() - _age(current, limit)
        provider = get_provider()
        if provider is None or not provider.supports_search:
            await asyncio.to_thread(_finish, output_dir, intake_id, run_id, [], None, NO_SEARCH)
            return
    except Exception as e:
        logger.error("Preparation for %s could not start: %s", intake_id, type(e).__name__)
        return
    state = _Run(output_dir, intake_id, run_id, brief, provider, limit, began)
    result: dict[str, Any] | None = None
    message: str | None = None
    try:
        result = await asyncio.wait_for(_prepare(state), state.time_left())
    except TimeoutError:
        message = TIMED_OUT
    except _Superseded:
        return
    except _Failed as e:
        message = e.message
    except Exception as e:
        # Type only: the text of an error can echo a prompt.
        logger.error("Preparation for %s stopped: %s", intake_id, type(e).__name__)
        message = STOPPED
    for record in state.steps:
        if record.outcome is None:
            record.finished_at = now_iso()
            record.outcome = "error:TimeoutError" if message == TIMED_OUT else "error:Stopped"
    try:
        await asyncio.to_thread(_finish, output_dir, intake_id, run_id, state.steps, result, message)
    except Exception as e:
        logger.error("Could not store the preparation for %s: %s", intake_id, type(e).__name__)
