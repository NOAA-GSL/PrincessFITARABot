"""Prepare a purchase in the background: steps 1 to 7 of the design, inside one time limit.

Between steps 5 and 6 the suggested vendor's Section 889 representation is
read from SAM.gov (see _sec889): the one thing the run asks of anything but
the model and the search, and the one place a vendor's name leaves the
application for a service that is not the model's.

What comes out goes into a purchase file after a person has checked it, so
the run never says more than it found. A step that fails, or that the run
had to stop for want of time, does not stop the others: what it would have
filled is left out, and a note says it was not checked, never that nothing
was there. Only when every step that needs the model ended in an error is
the whole run reported as failed.

The time limit is shared out (see READ_BY, SEARCH_BY, FORMS_BY), so that
the run ends inside it with whatever it has. It is counted from the moment
the preparation was asked for: past it, a reader is told the run is lost
(app.preparation.models.Preparation.is_stale). A run that starts too late
to read the purchase in its share of the time begins nothing.

The run writes its result once, at the end, and only while it is still the
preparation's current run: a newer request replaces it, as research runs are
replaced (see app.research.runner). It changes the intake and the estimate
only while it holds the preparation's lock and has found itself still the
current run (app.preparation.store.if_current): a newer request, or the
removal of the intake, comes wholly before such a change or wholly after,
so an intake removed meanwhile, or its number given to someone else, is
left alone. The forms are asked for under the run's id, and the package code
starts and publishes them only while the run is still the current one, with
the same lock held (app.api.routes.packages.start_package): forms that are
ready after a newer request are not published, nor are forms that are
ready after the run has ended as failed (it ran out of time, or stopped,
while they were being made), nor forms that are ready once the run's time
has run out, whether or not it has stored that yet: the package code takes
a run still pending past the time limit as failed, as a reader is told it
is. Nor does a run that is no
longer the current one ask a model or the search for anything more: every
call looks first (see _WhileCurrent), and the run ends at its next look.

What the run does with files, and the forms, runs on worker threads of the
run's own (see THREAD_NAME), not on those the model and search calls use.

Nothing a model wrote is logged here: errors by their type, the rest by
counts.
"""
import asyncio
import inspect
import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any, TypeVar
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException
from pydantic import ValidationError

from app.api.routes import packages as packages_route
from app.api.routes.intake import load_intake, save_intake
from app.config import get_settings
from app.estimates import store as estimate_store
from app.llm.base import LLMProvider
from app.llm.factory import LLMProviderError, get_cached_llm_provider
from app.models.estimate import Estimate, EstimateLine, EstimateResponse, PriceSource, SourceType
from app.models.package import PackageGenerateRequest, PackageStatus
from app.models.sourcing import SamRepresentation, SamRepresentationFinding
from app.preparation import itemise, mandatory, reading, reasonable, store, vendor
from app.preparation import quote as quote_reading
from app.preparation.common import NO_ANSWER, OK, SKIPPED, error_outcome, is_error
from app.preparation.models import (
    MAX_ESTIMATE_SOURCE_LENGTH,
    NO_SEARCH,
    PARTLY_TIMED_OUT,
    STOPPED,
    TIMED_OUT,
    UNREACHABLE,
    Brief,
    Preparation,
    Quote,
    QuoteItem,
    StepName,
    StepRecord,
    money,
    now_iso,
)
from app.research import runner as research_runner
from app.research.findings import ResearchContext
from app.sourcing import sam
from app.text_clean import clean

logger = logging.getLogger(__name__)
T = TypeVar("T")

SCHEMA = 1
# How the time limit is shared: the part of it by which each stage must have
# ended. Steps 1 and 2 run side by side, and so do steps 3 and 4, which get
# whatever the first two left. Step 7 cannot be interrupted once it has
# begun (it runs in a worker thread), so it gets its own share and the run
# does not wait for it beyond that. The rest is for storing the result.
# A run that starts after READ_BY has passed begins nothing (see run).
READ_BY = 0.35
SEARCH_BY = 0.80
FORMS_BY = 0.95
# Step 4 ends by itself at SEARCH_BY, with what it has (see
# app.preparation.mandatory.check). Should it not, the run stops it this much
# of the time limit later.
SEARCH_GRACE = 0.03
# The lookup in SAM.gov (between steps 5 and 6) must have ended by this part
# of the time limit, and is never waited for longer than SEC889_WAIT_SECONDS:
# when the searches ran to the end of their share it has what is left up to
# here, and the forms have the rest of theirs.
SEC889_BY = 0.88
SEC889_WAIT_SECONDS: float = 20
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
# More items than this without a price (or with one from a source that is no
# row) are said in one note, by their place in the item list: the workflow
# app shows a limited number of flags, and cuts the last ones.
MAX_ITEM_NOTES = 3

# Worker threads of the run's own. Model and search calls run on asyncio's
# default executor (app.llm.gemini), which has few threads on a small
# container: a handful of hung calls fill it. What the run does with files,
# and the forms, must not wait behind them, or a run that has its answers
# would be stored late or not at all. So both have threads of their own: a
# few for the short work on the stores, fewer for the forms, which take
# long. Forms asked for while every forms thread is busy wait their turn,
# and are given up, as having had no time, when it does not come (see _forms).
THREAD_NAME = "preparation"
STORE_THREADS = 4
FORMS_THREADS = 2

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
# Said of an item whose research is stored as failed: its search failed, or the time ran out on it.
NOT_PRICED = ('The price research for "{item}" was not completed: it failed, or the time ran out before it was '
              "done. The item has no price. Add one in the workflow app.")
# Said of an item whose research is stored neither as done nor as failed: its line was removed
# meanwhile, its search was never begun, or the estimate could not be read back. Nothing is
# known of why, nor of whether the request holds a price for it: only this result has none.
NOT_COMPLETED = ('The price research for "{item}" was not completed. The item has no price here; check it in '
                 "the workflow app.")
UNLISTED = ('A price for "{item}" came from a source whose web address could not be used. That source is '
            "not among the price sources, but the item's unit price counts its price: check the unit price.")
# The same three for many items at once. {numbers} counts from the top of the list of items the
# agent made, which is in the result: the workflow app keeps the items a requestor entered
# before, so the list on the request may be another.
MANY_NO_PRICE = ("No price was found for {count} of the {total} items: items {numbers}, counted from the top of "
                 "the agent's item list. Add prices in the workflow app.")
MANY_NOT_PRICED = ("The price research was not completed for {count} of the {total} items (it failed, or the time "
                   "ran out before it was done), so they have no price: items {numbers}, counted from the top of "
                   "the agent's item list. Add prices in the workflow app.")
MANY_NOT_COMPLETED = ("The price research was not completed for {count} of the {total} items, so they have no "
                      "price here: items {numbers}, counted from the top of the agent's item list. Check them in "
                      "the workflow app.")
MANY_UNLISTED = ("For {count} of the {total} items a price came from a source whose web address could not be "
                 "used: items {numbers}, counted from the top of the agent's item list. Those sources are not "
                 "among the price sources, but the unit prices count their prices: check the unit prices.")
MANY_PARTIAL = ("{count} sources priced only some of the items; each says so in the price sources, and "
                "none was compared with the others.")
TOO_MANY_ROWS = "{found} price sources were found; only {kept} are listed."
NO_VENDOR = ("No vendor is suggested: no source with a website priced {every}. "
             "Choose one in the workflow app.")
# Not that the site is a marketplace and nothing else: some of them (Walmart, Newegg) sell in their own name too.
THIRD_PARTY = ("The suggested vendor's site is {name}, where other sellers sell or payment is taken for them. "
               "Check who the seller is before buying.")
THIRD_PARTY_REASON = ("The suggested vendor's site is not on the list of marketplaces and payment "
                      "processors. How the vendor takes payment was not checked.")
# The requestor's own price and where it is from (Brief.estimate_source).
REQUESTOR_PRICE = ("The requestor's price of ${total} for the purchase (${unit} per unit), from {source}, is used "
                   "as the item's price. What the price research found is listed beside it as a check, not in "
                   "its place.")
REQUESTOR_PRICE_MANY = ("The requestor gave a price of ${total} for the purchase, from {source}. The request was "
                        "read as {count} items, so that price is not used for any one of them; compare it with "
                        "the prices found.")
REQUESTOR_PRICE_NOT_USED = ("The requestor's price, from {source}, could not be entered as the item's price. "
                            "Enter it in the workflow app.")
REQUESTOR_SOURCE_NOTE = "The requestor's price, given with the purchase request."
REQUESTOR_MANUAL_NOTE = "The requestor's price, from {source}."
# The requestor's quote: what is said of it, and how its prices are entered.
QUOTE_USED = ("The items, their quantities and their prices are taken from the quote the requestor uploaded "
              "({quote}): ${total} in all. Its vendor is listed in the price sources and is not suggested: "
              "choose the vendor yourself. What the agent's own research found is listed beside it as a check.")
QUOTE_PARTLY_RESEARCHED = ("The quote lists {count} items. The agent's own price research looked for the first "
                           "{searched} only: the others have the quote's price and nothing beside it.")
QUOTE_NOT_ENTERED = ("The items are those of the quote the requestor uploaded, but the quote's prices could not "
                     "be entered on them: the prices here are what the research found. Check them against the "
                     "quote.")
QUOTE_QUANTITY = ('The quote is for {quoted} of "{item}" and the request asks for {asked}: {asked} is used, at the '
                  "quote's unit price. A vendor's price can depend on the quantity, so confirm it. To set the "
                  "quantity yourself, change the quote's lines in the workflow app.")
QUOTE_QUANTITIES = ("For {count} of the quote's items the request asks for another quantity than the quote gives "
                    "(items {numbers}, from the top of the list): the request's quantity is used, at the quote's "
                    "unit price. A price can depend on the quantity, so confirm them.")
QUOTE_SOURCE_NOTE = "The price on the quote the requestor uploaded."
QUOTE_MANUAL_NOTE = "The price on the requestor's quote ({quote})."
QUOTE_UNNAMED = "The requestor's quote"
QUOTE_VENDOR_NOT_READ = "vendor not read"
# The most of a quote's vendor, number and date that a note or a source's name gives.
MAX_QUOTE_VENDOR = 80
MAX_QUOTE_NUMBER = 40
MAX_QUOTE_DATE = 20
_GSA_WORD = re.compile(r"\bGSA\b", re.IGNORECASE)
_GSA_SITES = ("gsaadvantage.gov", "gsa.gov")
_CENT = Decimal("0.01")
NO_STATEMENT = ("No price source could be listed, so there is no statement of why the price is fair and "
                "reasonable.")
STATEMENT_TOO_LONG = ("Prices were found, but the statement of why the price is fair and reasonable would "
                      "not fit its field. Write it from the price sources.")
NO_PACKAGE = ("No forms were generated because an item has no price. Add a price in the workflow app, "
              "or finish the package in PrincessFITARABot's wizard.")
OLD_PACKAGE = "Forms generated earlier are still stored; they may not match these answers."
OTHER_FORMS = ("Forms that this preparation did not ask for were being generated when it ended. If a package "
               "appears from them, it may not match these answers.")
FORMS_FAILED = "The forms could not be generated. Generate them in PrincessFITARABot's wizard."
FORMS_NO_TIME = ("There was no time left to generate the forms. Generate them in PrincessFITARABot's "
                 "wizard, or ask the agent to prepare the request again.")
FORMS_UNFINISHED = ("The forms were still being generated when the preparation ended; they may be ready "
                    "shortly. If they are not, generate them in PrincessFITARABot's wizard.")
FORMS_INCOMPLETE = ("The forms were generated, but a document is missing from the package. Check it in "
                    "PrincessFITARABot's wizard.")
# Said whether or not the forms were made: the generation ends either way, and what it left is what cannot be read.
FORMS_NOT_READ_BACK = ("The forms step ended, but its result could not be read back just now; check in "
                       "PrincessFITARABot's wizard.")
FORMS_NOT_KNOWN = ("Whether forms generated earlier are stored could not be read just now; check in "
                   "PrincessFITARABot's wizard.")
# The Section 889 representation, as the suggested vendor gave it in its SAM.gov registration
# (FAR 52.204-26). Every sentence says what SAM.gov holds, never that the vendor complies; and
# the registration is the one whose legal name is the vendor's name, which is not proof that
# it is the vendor's: each sentence about a registration says how it was matched. The tick is
# given only when the website SAM.gov holds for the registration is on the suggested source's
# site as well (SEC889_SAME_SITE, SEC889_PART_OF_SITE); every other sentence says that the match
# is by name only (SEC889_BY_NAME), or what of the website kept the tick back.
SEC889_HEAD = "SAM.gov: {legal} (UEI {uei})"
SEC889_REPRESENTS = (" represents that it {said} covered telecommunications equipment or services "
                     "(FAR 52.204-26)")
# Only of a registration read just now whose expiry date is today or later. A full stop and
# the match follow it with the tick; what of the website kept the tick back follows it without.
SEC889_ACTIVE = "; SAM.gov lists its registration as active, expiring {day}"
# Not that it is active, nor that it is not: what SAM.gov lists, and the answer is left to the person.
SEC889_DATE_PASSED = "; SAM.gov lists its registration with an expiry date of {day}, which has passed."
SEC889_NO_DATE = "; the expiry date of its registration could not be read from SAM.gov."
SEC889_ANSWER_NOT_READ = " Whether it {what} them could not be read."
SEC889_EXCLUSION_NOT_READ = " Whether it has an active exclusion could not be read."
SEC889_EXCLUDED = " is marked in SAM.gov as having an active exclusion."
SEC889_ATTENTION = " This needs the cardholder's attention before anything is bought from it."
SEC889_LEFT = " The Section 889 answer is left for you to give."
SEC889_BY_NAME = " It was matched to the suggested vendor by name only: check that it is the vendor."
# With the tick. {site} is the registration's website in SAM.gov as a site (vendor.typed_site): never the
# text SAM.gov holds. The second of each pair is for names and sites too long for a flag with the first.
SEC889_SAME_SITE = ((" It was matched to the suggested vendor by name, and its website in SAM.gov, {site}, is the "
                    "site of the suggested source."),
                    (" It was matched to the suggested vendor by name, and its website in SAM.gov is the site of "
                    "the suggested source."))
# The website is at a subdomain of the source's site: one source, as the price rows count sites.
SEC889_PART_OF_SITE = ((" It was matched to the suggested vendor by name, and its website in SAM.gov, {site}, is "
                       "part of the site of the suggested source ({source})."),
                       (" It was matched to the suggested vendor by name, and its website in SAM.gov is part of "
                       "the site of the suggested source."))
# Everything else is as for the tick, and the website does not bear the match out: no tick.
SEC889_CHECK = " The Section 889 answer is left for you to give: check that it is the vendor."
SEC889_OTHER_SITE = ("; SAM.gov lists its website as {site}, which is not the site of the suggested source "
                     "({source})." + SEC889_CHECK,
                     "; SAM.gov lists a website for it that is not the site of the suggested source." + SEC889_CHECK)
# No text for a website, or text that is no web address the agent could read a site from.
SEC889_NO_SITE = ("; SAM.gov lists no website for it that could be read, so the agent could not check that it is "
                  "the vendor." + SEC889_LEFT)
# Nothing that could be said of a registration. {name} is the name that was, or would have been, looked up.
SEC889_NOT_READ = ("The Section 889 representation of {name} could not be read from SAM.gov: {why}. "
                   "The cardholder must get it from the vendor.")
SEC889_WHY = {
    "no_key": "no SAM.gov API key is set up for the agent, so nothing was looked up",
    "stopping": "PrincessFITARABot was stopping, so nothing was looked up",
    "time": "the agent ran out of time",
    "refused": "SAM.gov refused the agent's API key",
    # SAM was seen to answer a key it does not accept with a 404, as a site answers an address it does not know.
    "address": ("SAM.gov answered the agent's request with HTTP 404 (not found), which can mean an address it does "
                "not know or an API key it does not accept, so nothing could be read"),
    "limit": "SAM.gov's limit of requests for the agent's API key was reached",
    "unreachable": "SAM.gov could not be reached, or what it answered could not be read",
    "failed": "the lookup failed",
    "not_found": "no active registration that could be read was found under that name",
    "ambiguous": ("SAM.gov returned one or more active registrations under that name or a similar one, and "
                  "none could be taken as the vendor's with certainty"),
    # Whether one registration is the only one of the name was not established: nothing is said of any.
    "more": ("SAM.gov counts more registrations under that name or a similar one than it sent the agent, so none "
             "could be taken as the vendor's with certainty"),
    "uncounted": ("SAM.gov gave no count that could be read of the registrations it holds under that name or a "
                  "similar one, so the agent cannot tell whether it was sent them all, and none could be taken as "
                  "the vendor's with certainty"),
    # A count was given and read, and it is below what came with it: not "no count".
    "miscounted": ("SAM.gov gave a count of the registrations it holds under that name or a similar one that is "
                   "smaller than the number of entries it sent the agent, so the agent cannot tell whether it was "
                   "sent them all, and none could be taken as the vendor's with certainty"),
    "unread": ("one or more of the entries SAM.gov sent for that name could not be read as registrations, so none "
               "could be taken as the vendor's with certainty"),
    # Each was read; they are of one identifier and differ.
    "conflicting": ("SAM.gov sent two or more entries with the same Unique Entity ID under that name that do not say "
                    "the same, so the agent cannot tell which of them is the registration, and none could be taken "
                    "as the vendor's with certainty"),
    "unreadable": "the one registration SAM.gov returned under that name could not be read",
    "no_answers": ("the one active registration under that name, {legal} (UEI {uei}), holds no answer to "
                   "FAR 52.204-26 that could be read"),
}
# The client's notes for a lookup that failed, as reasons here.
_SAM_ERRORS = {sam.KEY_REFUSED: "refused", sam.NO_SUCH_ADDRESS: "address", sam.LIMIT_REACHED: "limit",
               sam.UNREACHABLE: "unreachable"}
# No lookup was made, and none is said to have been.
SEC889_NO_NAME = ("The suggested vendor's Section 889 representation was not looked up in SAM.gov: the agent "
                  "has the vendor's website ({site}) but no company name for it that it relies on. The "
                  "cardholder must get it from the vendor.")
# The sites the third-party answer goes by (vendor.THIRD_PARTY_SITES): whoever sells there is not the
# company the site is named for, and that company's registration says nothing of the seller.
SEC889_ON_A_MARKETPLACE = ("The Section 889 representation was not looked up in SAM.gov: the suggested source is "
                           "on {site}, a site where sellers other than the company it is named for also sell, or "
                           "through which payment is taken, so the agent does not know who the seller is. The "
                           "cardholder must get the representation from the seller.")
# A subdomain of a platform where each subdomain is another party's (vendor.SHARED_SITES): the platform's
# name is not the seller's, whatever the source is called, and its registration says nothing of the seller.
SEC889_ON_A_SHARED_PLATFORM = ("The Section 889 representation was not looked up in SAM.gov: the suggested source "
                               "is a page on {site}, a platform that hosts other parties' sites, so the agent has "
                               "no seller's registered name to look up. The cardholder must get the "
                               "representation from the seller.")
# By the date a person wrote in SAM_API_KEY_EXPIRES; nothing of the key itself.
SAM_KEY_EXPIRING = ("The agent's SAM.gov API key is recorded as expiring on {day}. Tell the administrator of "
                    "PrincessFITARABot that it needs renewing.")
SAM_KEY_EXPIRED = ("The agent's SAM.gov API key is recorded as having expired on {day}. Tell the "
                   "administrator of PrincessFITARABot that it needs renewing.")
SAM_SOURCE_TITLE = "SAM.gov entity record"
SAM_SOURCE_URL = "https://sam.gov/entity/{uei}/coreData"
# A unique entity identifier as SAM.gov writes one: nothing else is put into a web address or a sentence.
_UEI = re.compile(r"[A-Z0-9]{12}")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# The forms step's outcome when the package its generation left could not be read.
NOT_READ_BACK = "error:PackageNotRead"
# How long a reading of the package waits before it is taken again after an error of the disk or the share.
READ_AGAIN_AFTER = 0.05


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
    # The steps the run stopped itself, for want of time.
    cut: set[StepName] = field(default_factory=set)
    # The requestor's own price for the whole purchase, once it is entered as the item's: the
    # price they gave with its source, or the total of the quote they uploaded.
    known_price: Decimal | None = None
    # The quote's lines whose quantity is the request's own, not the quote's: place in the
    # list (from 1) -> the quantity the quote was written for.
    requantified: dict[int, int] = field(default_factory=dict)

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


# ── Worker threads ───────────────────────────────────────────────────────────
_STORE, _FORMS = "store", "forms"
_pools: dict[str, ThreadPoolExecutor] = {}
_pools_lock = threading.Lock()
# Set once the application has begun to end the run's threads (see shut_down).
_stopping = False


class ApplicationStopping(Exception):
    """The application is stopping: no forms are begun."""


def start() -> None:
    """Forms may be begun: called when the application starts."""
    global _stopping
    with _pools_lock:
        _stopping = False


def _pool(kind: str) -> ThreadPoolExecutor:
    """The run's threads for work on the stores, or for the forms. Started when first needed.

    Raises ``ApplicationStopping`` for the forms once the application has
    begun to stop: nothing would end threads started after it ended them,
    and nothing would wait for forms being made on them.
    """
    with _pools_lock:
        if _stopping and kind == _FORMS:
            raise ApplicationStopping
        pool = _pools.get(kind)
        if pool is None:
            pool = _pools[kind] = ThreadPoolExecutor(
                max_workers=STORE_THREADS if kind == _STORE else FORMS_THREADS,
                thread_name_prefix=f"{THREAD_NAME}-{kind}")
        return pool


def shut_down() -> None:
    """End the run's worker threads. Blocks until work under way has ended.

    Called when the application stops (see ``stop``), so that forms being
    made are finished and published whole. Work on the stores that was still
    waiting is done first: it is short, and a run waiting for it would
    otherwise be stopped where it stands, its result never stored. Forms
    still waiting for a thread are dropped: they take long, and their run
    says that they could not be generated. A run that is still going
    afterwards starts new threads for its work on the stores, so that what
    it found is stored, but begins no forms (see ``_pool``) until the
    application has started again (``start``).
    """
    global _stopping
    with _pools_lock:
        _stopping = True
        pools = dict(_pools)
        _pools.clear()
    # Every pool is told before any is waited for: forms still waiting are
    # dropped now, not begun while the work on the stores is being finished.
    for kind, pool in pools.items():
        pool.shutdown(wait=False, cancel_futures=kind == _FORMS)
    for pool in pools.values():
        pool.shutdown(wait=True)


async def stop() -> None:
    """``shut_down`` for a caller on the event loop: waits for it without holding the loop up.

    On a thread of its own. Not on asyncio's default executor, where it
    would wait its turn behind the model and search calls: a handful of hung
    calls fill that, and the forms being made would never be waited for.
    Raises what ``shut_down`` raises.
    """
    loop = asyncio.get_running_loop()
    ended: asyncio.Future[None] = loop.create_future()

    def tell(error: BaseException | None) -> None:
        if ended.done():
            return
        if error is None:
            ended.set_result(None)
        else:
            ended.set_exception(error)

    def work() -> None:
        error: BaseException | None = None
        try:
            shut_down()
        except BaseException as e:
            error = e
        try:
            loop.call_soon_threadsafe(tell, error)
        except RuntimeError:
            pass            # the loop is gone, and nobody is waiting

    threading.Thread(target=work, name=f"{THREAD_NAME}-stop").start()
    await ended


async def _in_thread(fn: Callable[..., T], *args: object) -> T:
    """Call ``fn`` on one of the run's own threads for work on the stores."""
    return await asyncio.get_running_loop().run_in_executor(_pool(_STORE), partial(fn, *args))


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
        return await _in_thread(store.if_current, run.output_dir, run.intake_id, run.run_id, partial(fn, *args))
    except store.NotCurrentError:
        raise _Superseded from None


async def _still_mine(output_dir: Path, intake_id: str, run_id: str) -> None:
    """Raise ``_Superseded`` unless the preparation, as it is stored now, is still this run's.

    A look, with no lock held: for what the run only asks or works out. What
    it writes is checked under the preparation's lock (see ``_if_mine``).
    """
    if not await _in_thread(_is_mine, output_dir, intake_id, run_id):
        raise _Superseded


def _is_mine(output_dir: Path, intake_id: str, run_id: str) -> bool:
    """Whether the preparation, as it is stored now, is this run's. A look that failed says that it is.

    Only a look that succeeded shows another run's id, or no preparation.
    An error of the disk or the share shows neither: the look is taken again
    a moment later (as ``_read_again`` does), and when that fails too the
    run goes on as the preparation's own. What it writes is still checked
    under the lock, so a run that was in fact replaced writes nothing.
    """
    try:
        current = _read_again(partial(store.load, output_dir, intake_id))
    except OSError as e:
        logger.warning("The preparation of a run could not be looked at: %s", type(e).__name__)
        return True
    return current is not None and current.run_id == run_id


class _WhileCurrent:
    """The provider of a run, asked only while the run is still the preparation's own.

    A run that was replaced, or whose intake was removed, would go on asking
    a model and the search about the old request, for answers nobody will
    read. Each call looks first (``_still_mine``): once the preparation has
    moved on the call is not made, and ``_Superseded`` is raised in its
    place. The steps take that for a call that failed, as they take any
    error, and the run ends at its next look of its own. A call already on
    its way when the preparation moves on is not called back.

    Everything else is the provider's own. Calling ``search`` or
    ``generate_json`` here calls the provider's at once, so that a provider
    that cannot take an argument refuses it where the caller stands, as it
    does unwrapped (see app.preparation.mandatory._search); what it gives
    back is awaited only after the look.
    """

    def __init__(self, provider: LLMProvider, output_dir: Path, intake_id: str, run_id: str) -> None:
        self._provider = provider
        self._mine = (output_dir, intake_id, run_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    def search(self, *args: Any, **kwargs: Any) -> Any:
        return self._ask(self._provider.search(*args, **kwargs))

    def generate_json(self, *args: Any, **kwargs: Any) -> Any:
        return self._ask(self._provider.generate_json(*args, **kwargs))

    async def _ask(self, call: Any) -> Any:
        try:
            await _still_mine(*self._mine)
        except BaseException:
            # The call is not made: a coroutine never awaited is closed, not left to be complained of.
            if inspect.iscoroutine(call):
                call.close()
            raise
        return await call


# ── Steps 1 and 2 ────────────────────────────────────────────────────────────
def _most_searched() -> int:
    """How many items are searched for at most: the setting's limit, and no more than the workflow app takes rows."""
    return min(max(1, get_settings().PREPARATION_MAX_ITEMS), MAX_ROWS)


def _quote_items(quote: Quote) -> list[itemise.DraftItem]:
    """The quote's lines as the purchase's items, in the quote's order: no more than the workflow app takes rows.

    The text was read from a vendor's document by a model, and the
    workflow app has kept it since: cleaned again here, as step 1 cleans
    what it keeps.
    """
    return [
        itemise.DraftItem(
            description=clean(item.description, itemise.MAX_DESCRIPTION, normalise=False) or "Item",
            manufacturer=clean(item.manufacturer, itemise.MAX_IDENTIFIER, normalise=False) or None,
            part_number=clean(item.part_number, itemise.MAX_IDENTIFIER, normalise=False) or None,
            quantity=item.quantity,
        )
        for item in quote.items[:MAX_ROWS]
    ]


async def _asked_quantities(run: _Run, items: list[itemise.DraftItem]) -> list[itemise.DraftItem]:
    """The quote's items with the quantity the request's own words ask for, where they give one.

    A quote is often written for another quantity than is wanted. One call
    to the model, inside the reading steps' share of the time. When it
    cannot be told (no answer, a failure, no time), and when the requestor
    changed the quote's lines themselves, the items are the quote's as they
    are. Each quantity taken from the request is kept in ``run.requantified``.
    """
    if run.brief.quote.changed:
        return items
    try:
        asked = await asyncio.wait_for(
            quote_reading.asked_quantities(run.provider, run.brief.what,
                                           [(item.description, item.quantity) for item in items]),
            run.time_left(READ_BY))
    except TimeoutError:
        asked = None
    if asked is None:
        return items
    for number, (item, quantity) in enumerate(zip(items, asked, strict=True), start=1):
        if quantity is not None and quantity != item.quantity:
            run.requantified[number] = item.quantity
            items[number - 1] = replace(item, quantity=quantity)
    return items


async def _itemise(run: _Run) -> itemise.ItemiseResult:
    """Step 1. Never raises: stopped for want of time, it falls back to the text itself, as on any failure.

    With a quote from the requestor no model is asked: the quote's lines
    are the items.
    """
    record = run.begin("itemise")
    if run.brief.quote is not None:
        items = await _asked_quantities(run, _quote_items(run.brief.quote))
        run.end(record, OK)
        return itemise.ItemiseResult(items, OK, len(run.brief.quote.items))
    # No more items than the workflow app takes rows.
    most = _most_searched()
    try:
        found = await asyncio.wait_for(itemise.itemise(run.provider, run.brief.what, most), run.time_left(READ_BY))
    except TimeoutError as e:
        run.cut.add("itemise")
        found = itemise.ItemiseResult(itemise.fallback(run.brief.what), error_outcome(e), 1)
    run.end(record, found.outcome)
    return found


async def _read(run: _Run) -> reading.ReadResult:
    """Step 2. Never raises: stopped for want of time, only the classifier's kind is left, as on any failure."""
    record = run.begin("read")
    try:
        read = await asyncio.wait_for(reading.read_purchase(run.provider, run.brief), run.time_left(READ_BY))
    except TimeoutError as e:
        run.cut.add("read")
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


# Where an intake records the period of performance a preparation last wrote into it from the
# requestor's quote: [start, end]. Dates the intake still holds exactly as recorded follow the
# quote; any others were set by a person in the wizard, and stay.
PERIOD_FROM_QUOTE = "period_from_quote"


def _quote_period(data: dict[str, Any], period: tuple[str, str]) -> bool:
    """Write the quote's period of performance into the intake's data. Returns whether anything changed.

    Only where the intake has no dates of its own: none at all, or the ones
    an earlier preparation wrote from a quote. A person's "no period of
    performance" stays as well. An intake whose kind was suggested, not
    chosen, becomes a service: a supply has no period on the forms.
    """
    held = [data.get("base_year_start") or "", data.get("base_year_end") or ""]
    ours = data.get(PERIOD_FROM_QUOTE)
    if data.get("no_period_of_performance") or (any(held) and held != ours):
        return False
    changed = held != list(period) or ours != list(period)
    data["base_year_start"], data["base_year_end"] = period
    data[PERIOD_FROM_QUOTE] = list(period)
    if data.get("requirement_kind_reason") is not None:
        # The reason a kind suggested from a quote's period has always been given (app.classification).
        reason = f"The quote gives a service period {period[0]} to {period[1]}."
        if (data.get("requirement_kind"), data.get("requirement_kind_reason")) != ("service", reason):
            data["requirement_kind"], data["requirement_kind_reason"] = "service", reason
            changed = True
    return changed


def _update_intake(output_dir: Path, intake_id: str, is_it: bool | None, read: reading.ReadResult,
                   period: tuple[str, str] | None = None) -> bool:
    """Write the IT answer and the kind into the intake, so the package gets the right forms.

    And the period of performance of the requestor's quote, when it gives
    one (``period``, two days as YYYY-MM-DD): see ``_quote_period``.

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
    # After the kind as it was read: a quote that gives a period settles a suggested kind.
    if period is not None and _quote_period(data, period):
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
def _new_estimate(run: _Run, items: list[itemise.DraftItem], research_run_id: str,
                  most: int | None = None) -> tuple[list[EstimateLine], list[str]]:
    """Replace the intake's estimate with the items, marked for research. Returns the lines and those marked.

    Called holding the preparation's lock (see ``_if_mine``). A stored
    estimate that cannot be read is replaced like any other: nothing of it
    can be kept, and left in place it would stop this run and every later one.

    ``most``, when given, is how many of the items are marked, from the
    top: the items of a quote are all kept, since each has the quote's
    price, but no more of them are searched for than of items typed.
    """
    lines = [
        EstimateLine(id=uuid4().hex[:12], description=item.description, part_number=item.part_number,
                     manufacturer=item.manufacturer, quantity=item.quantity)
        for item in items
    ]
    started: list[str] = []

    def replace(current: Estimate | None) -> Estimate:
        now = now_iso()
        started[:] = research_runner.mark_running(
            lines, research_run_id, line_ids=None if most is None else [line.id for line in lines[:most]])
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

    # No lines only when the filesystem says there is no estimate. One that cannot be
    # looked at just now is read under its lock: that says what is there, or raises.
    if not estimate_store.may_exist(output_dir, intake_id):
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
    # The vendor of the requestor's quote is no independent source of a price for what it quoted.
    quoted_by = run.brief.quote.vendor if run.brief.quote is not None else ""
    try:
        await asyncio.wait_for(
            research_runner.run(run.output_dir, run.intake_id, started, research_run_id, run.provider,
                                ResearchContext(vendor_names=[quoted_by] if quoted_by else [])),
            run.time_left(SEARCH_BY),
        )
    except TimeoutError as e:
        run.cut.add("research")
        stopped = error_outcome(e)
    except Exception as e:
        # Type only: the text of an error can echo a prompt.
        logger.warning("Price research for a preparation failed: %s", type(e).__name__)
        stopped = error_outcome(e)
    try:
        stored = await _in_thread(_settle_research, run.output_dir, run.intake_id, research_run_id)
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
def _not_checked(found: reading.Reading | None, outcome: str, is_it: bool | None = None) -> mandatory.MandatoryResult:
    """What is said of the mandatory sources when the run had to stop their check itself.

    The check ends by itself when its time runs out and keeps what it
    found. This is for a check that did not: whatever it had found is lost
    with it, so nothing is said to have been found or not found. Every
    source it would have searched for was "not checked", in the check's own
    words for that. No findings, so that no source is called a mandatory
    one beside a sentence saying it was not checked. ``is_it`` is a person's
    own answer to whether the purchase is IT, as the check is given it.
    """
    rules = mandatory.applicable_rules(found, is_it)
    not_read = mandatory.not_read_sentence(is_it) if found is None else None
    sentences = [not_read] if not_read else []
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
            mandatory.check(run.provider, found, lines, time_limit=run.time_left(SEARCH_BY),
                            is_it=run.brief.is_it_purchase),
            run.time_left(SEARCH_BY + SEARCH_GRACE),
        )
    except TimeoutError as e:
        checked = _not_checked(found, error_outcome(e), run.brief.is_it_purchase)
    if checked.cut:
        run.cut.add("mandatory")
    run.end(record, checked.outcome)
    return checked


# ── Steps 5 and 6 ────────────────────────────────────────────────────────────
def _estimate(run: _Run) -> Decimal:
    """The requestor's estimate for the whole purchase; nothing when they gave none or it cannot be read."""
    try:
        amount = Decimal(run.brief.estimated_cost)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(0)
    return amount if amount.is_finite() and amount > 0 else Decimal(0)


def _estimate_source(run: _Run) -> str:
    """Where the requestor says their estimate is from, as it is stored and shown; "" when they did not say."""
    return clean(run.brief.estimate_source or "", MAX_ESTIMATE_SOURCE_LENGTH, normalise=False)


def _source_site(said: str) -> tuple[str, str | None]:
    """The page and the site of a source the requestor gave as a web address: ("", None) for any other text."""
    link = vendor.web_link(said)
    if not link and (site := vendor.typed_site(said)):
        link = vendor.website(f"https://{site}/") or ""
    return link, (vendor.typed_site(link) if link else None)


def _is_gsa(said: str) -> bool:
    """Whether the requestor's source is GSA's: an address on a GSA site, or text that names GSA as a word."""
    _, site = _source_site(said)
    if site:
        return any(site == gsa or site.endswith("." + gsa) for gsa in _GSA_SITES)
    return bool(_GSA_WORD.search(said))


def _looked_up_on_gsa(run: _Run, checked: mandatory.MandatoryResult) -> None:
    """Take out the sentence that sends the requestor to GSA Advantage, when their price is from there already.

    From the check's sentences and its notes alike: the statement and the
    flags then say nothing of a look-up that has been made.
    """
    if not (_estimate(run) and _is_gsa(_estimate_source(run))):
        return
    said = {mandatory.not_searchable_sentence(rule) for rule in mandatory.RULES if rule.direct}
    checked.sentences[:] = [sentence for sentence in checked.sentences if sentence not in said]
    checked.notes[:] = [note for note in checked.notes if note not in said]


def _requestor_source(run: _Run, line: EstimateLine) -> PriceSource | None:
    """The requestor's price for the one item as a source a person entered, or None when it is no price.

    The estimate is for the whole purchase, so the unit price is the
    estimate over the item's quantity, to the cent. A web address is kept
    as the source's page and the source is known by its site; anything
    else is kept as the requestor wrote it, a source without a website.
    """
    said = _estimate_source(run)
    link, site = _source_site(said)
    is_gsa = _is_gsa(said)
    try:
        unit = (_estimate(run) / line.quantity).quantize(_CENT, rounding=ROUND_HALF_UP)
        return PriceSource(
            id=uuid4().hex[:12], found_by="user",
            source_type=SourceType.GSA_ADVANTAGE if is_gsa else SourceType.OTHER,
            name=site or said, reference=link or said, unit_price=float(unit),
            as_of_date=datetime.now().astimezone().date().isoformat(), note=REQUESTOR_SOURCE_NOTE,
        )
    except (ArithmeticError, ValidationError):
        # Less than a cent a unit, or more than a price can be.
        return None


def _enter_requestor_price(run: _Run, line_id: str, source: PriceSource) -> EstimateLine | None:
    """Enter the requestor's price on the estimate's one line: a source beside the others, and the price used.

    Called holding the preparation's lock (see ``_if_mine``). The price
    stands as the line's own (``manual_unit_price``, with the note that a
    price set by a person needs); what the research found stays on the
    line as its sources. None, and nothing written, when the estimate is
    no longer that one line.
    """
    def apply(current: Estimate | None) -> Estimate:
        if current is None or [line.id for line in current.lines] != [line_id]:
            raise _NothingToSettle
        line = current.lines[0]
        line.sources.append(source)
        line.manual_unit_price = source.unit_price
        line.manual_note = REQUESTOR_MANUAL_NOTE.format(source=_estimate_source(run))
        return current

    try:
        return estimate_store.mutate(run.output_dir, run.intake_id, apply).lines[0]
    except _NothingToSettle:
        return None


async def _requestor_price(run: _Run, lines: list[EstimateLine]) -> list[EstimateLine]:
    """Enter the requestor's own price when they gave one with its source. Returns the lines as they then are.

    After the research, never before it: a line that already has a price
    from a person is not searched for, and the search is the check on the
    requestor's price. With more than one item the price is for all of
    them together and is no item's: it is said in a note and entered
    nowhere.
    """
    said, total = _estimate_source(run), _estimate(run)
    if not said or not total or not lines:
        return lines
    if len(lines) > 1:
        run.note(REQUESTOR_PRICE_MANY.format(total=money(total), source=said, count=len(lines)))
        return lines
    source = _requestor_source(run, lines[0])
    entered: EstimateLine | None = None
    if source is not None:
        try:
            entered = await _if_mine(run, _enter_requestor_price, run, lines[0].id, source)
        except _Superseded:
            raise
        except Exception as e:
            logger.warning("The requestor's price could not be entered on an estimate: %s", type(e).__name__)
    if source is None or entered is None:
        run.note(REQUESTOR_PRICE_NOT_USED.format(source=said))
        return lines
    run.note(REQUESTOR_PRICE.format(total=money(total), unit=money(source.unit_price), source=said))
    run.known_price = total
    return [entered]


def _quote_said(quote: Quote) -> str:
    """The quote as a note names it: its vendor, then its number and its date when it has them.

    Each as a name is written (``vendor.plain_name``) and cut: nothing of
    it can end the sentence it is put in.
    """
    said = [vendor.plain_name(quote.vendor)[:MAX_QUOTE_VENDOR].rstrip() or QUOTE_VENDOR_NOT_READ]
    number = vendor.plain_name(quote.number or "")[:MAX_QUOTE_NUMBER].rstrip()
    dated = vendor.plain_name(quote.date or "")[:MAX_QUOTE_DATE].rstrip()
    if number:
        said.append("number " + number)
    if dated:
        said.append("dated " + dated)
    return ", ".join(said)


def _quote_source(quote: Quote, item: QuoteItem) -> PriceSource | None:
    """The quote's price for one of its lines, as a source a person entered; None when it cannot be one.

    Every line's source has the same name and the same reference, so the
    quote is one row of the price sources. The reference is a document, not
    a web address: the row has no website, and a source without one is
    never suggested as the vendor.
    """
    name = vendor.plain_name(quote.vendor)[:MAX_QUOTE_VENDOR].rstrip()
    number = vendor.plain_name(quote.number or "")[:MAX_QUOTE_NUMBER].rstrip()
    shown = f"{name} quote" if name else QUOTE_UNNAMED
    if number:
        shown += " " + number
    try:
        return PriceSource(
            id=uuid4().hex[:12], found_by="user", source_type=SourceType.OTHER, name=shown,
            reference="Quote uploaded by the requestor: " + _quote_said(quote),
            unit_price=float(item.unit_price),
            as_of_date=datetime.now().astimezone().date().isoformat(), note=QUOTE_SOURCE_NOTE,
        )
    except (ArithmeticError, ValidationError):
        return None


def _enter_quote_prices(run: _Run, line_ids: list[str], sources: dict[str, PriceSource]) -> list[EstimateLine] | None:
    """Enter the quote's price on each of the estimate's lines: a source beside the others, and the price used.

    Called holding the preparation's lock (see ``_if_mine``). As the
    requestor's own price is entered (``_enter_requestor_price``): the
    quote's price stands as the line's own, and what the research found
    stays on the line as its sources. None, and nothing written, when the
    estimate's lines are no longer the ones this run made.
    """
    note = QUOTE_MANUAL_NOTE.format(quote=_quote_said(run.brief.quote))

    def apply(current: Estimate | None) -> Estimate:
        if current is None or [line.id for line in current.lines] != line_ids:
            raise _NothingToSettle
        for line in current.lines:
            source = sources.get(line.id)
            if source is None:
                continue
            line.sources.append(source)
            line.manual_unit_price = source.unit_price
            line.manual_note = note
        return current

    try:
        return list(estimate_store.mutate(run.output_dir, run.intake_id, apply).lines)
    except _NothingToSettle:
        return None


async def _quote_prices(run: _Run, lines: list[EstimateLine], searched: int) -> list[EstimateLine]:
    """Enter the prices of the requestor's quote on its items. Returns the lines as they then are.

    After the research, never before it: a line that already has a price
    from a person is not searched for, and the search is the check on the
    quote. The lines are the quote's own, in its order (``_quote_items``).
    """
    quote = run.brief.quote
    sources = {line.id: source for line, item in zip(lines, quote.items, strict=False)
               if (source := _quote_source(quote, item)) is not None}
    entered: list[EstimateLine] | None = None
    if len(sources) == len(lines):
        try:
            entered = await _if_mine(run, _enter_quote_prices, run, [line.id for line in lines], sources)
        except _Superseded:
            raise
        except Exception as e:
            logger.warning("A quote's prices could not be entered on an estimate: %s", type(e).__name__)
    if entered is None:
        run.note(QUOTE_NOT_ENTERED)
        return lines
    total = sum((Decimal(str(source.unit_price)) * line.quantity for line in entered
                 if (source := sources.get(line.id)) is not None), Decimal(0))
    run.known_price = total
    run.note(QUOTE_USED.format(quote=_quote_said(quote), total=money(total)))
    if 0 < len(run.requantified) <= MAX_ITEM_NOTES:
        for number, quoted in run.requantified.items():
            run.note(QUOTE_QUANTITY.format(quoted=quoted, item=_item(entered[number - 1]),
                                           asked=entered[number - 1].quantity))
    elif run.requantified:
        run.note(QUOTE_QUANTITIES.format(count=len(run.requantified), numbers=_numbers(list(run.requantified))))
    if len(lines) > searched:
        run.note(QUOTE_PARTLY_RESEARCHED.format(count=len(lines), searched=searched))
    return entered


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
    run.note(_fits(vendor.fitted_note(rows, lines), vendor.fitted_note(rows, lines, named=False)))
    disagree = vendor.disagreements(rows)
    run.note(_fits(vendor.disagreement_note(disagree), vendor.disagreement_note(disagree, named=False)))
    run.note(_fits(vendor.estimate_note(rows, lines, _estimate(run)),
                   vendor.estimate_note(rows, lines, _estimate(run), named=False)))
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
        run.note(vendor.apart_note(rows, lines) or vendor.known_note(rows, lines, run.known_price)
                 or NO_VENDOR.format(every="the item" if len(lines) == 1 else "every item"))
    run.sources = vendor.cited_sources(lines, checked.findings)[:MAX_SOURCES]


# ── Section 889: the suggested vendor's representation in SAM.gov ────────────
def _cite_sam(run: _Run, uei: str) -> None:
    """Add the registration's page on SAM.gov to the sources, once, in the place of the last when they are full."""
    source = {"title": SAM_SOURCE_TITLE, "url": SAM_SOURCE_URL.format(uei=uei)}
    if source not in run.sources:
        run.sources = [*run.sources[:MAX_SOURCES - 1], source]


def _not_read(run: _Run, name: str, why: str, **named: str) -> None:
    run.note(SEC889_NOT_READ.format(name=name, why=SEC889_WHY[why].format(**named)))


def _expires(entity: SamRepresentation) -> date | None:
    """The day the registration expires, when SAM gave it as a date (2027-03-01); else None."""
    written = entity.expiration_date
    if not isinstance(written, str) or not _DAY.fullmatch(written):
        return None
    try:
        return date.fromisoformat(written)
    except ValueError:
        return None


def _fitting(first: str, second: str) -> str:
    """``first`` when a flag holds it whole, else ``second``, which says the same without a site's name."""
    return first if len(first) <= MAX_FLAG_TEXT else second


def _sec889_found(run: _Run, name: str, finding: SamRepresentationFinding, source: str) -> str:
    """Say what the lookup of ``name`` found, and tick ``sec889`` on a clean single match. Returns the outcome.

    ``source`` is the site of the suggested source. The tick is given only
    when exactly one active registration has the name as its legal name and
    no other could equally be the vendor (the client's "registered", which
    it gives only when SAM.gov's own count says that all it holds under the
    name was sent, and all of it could be read), SAM.gov does not mark it
    as excluded, both answers to FAR 52.204-26 are "No", the registration's
    expiry date was read and is today (``sam.today``) or later, and the
    website SAM.gov holds for it is a web address that could be read
    (``vendor.typed_site``) whose site is the source's site or a subdomain
    of it (``vendor.on_site``). A "Yes" and an exclusion are each a warning
    (kind ``sec889``), whatever the website. In every other case the answer
    is left out, and a note says what was read and what was not. The
    registration's page is cited whenever something it holds is said.
    """
    if finding.match != "registered" or len(finding.candidates) != 1:
        # "registered" with any other number of candidates is no finding the client gives: as several.
        _not_read(run, name, "ambiguous" if finding.match == "registered" else finding.match)
        return NO_ANSWER
    entity = finding.candidates[0]
    # Whoever registered typed the legal name: it is shown as a name, with nothing that punctuates a sentence.
    legal, uei = vendor.plain_name(entity.legal_name), entity.uei
    status = entity.registration_status
    active = isinstance(status, str) and status.strip().casefold() == "active"
    # Active registrations are what the client asks for. One that SAM does not itself give as
    # active is not said to be, and nothing else is said of it either.
    if not legal or not isinstance(uei, str) or not _UEI.fullmatch(uei) or not active:
        _not_read(run, name, "unreadable")
        return NO_ANSWER
    head = SEC889_HEAD.format(legal=legal, uei=uei)
    provides, uses, excluded = entity.provides_covered_telecom, entity.uses_covered_telecom, entity.excluded
    if excluded is True:
        run.flags.append({"kind": "sec889", "text": head + SEC889_EXCLUDED + SEC889_ATTENTION + SEC889_BY_NAME})
        _cite_sam(run, uei)
    said = [words[answer] for answer, words in ((provides, {True: "provides", False: "does not provide"}),
                                                (uses, {True: "uses", False: "does not use"}))
            if answer is not None]
    if not said:
        _not_read(run, name, "no_answers", legal=legal, uei=uei)
        return OK if excluded is True else NO_ANSWER
    text = head + SEC889_REPRESENTS.format(said=" and ".join(said))
    _cite_sam(run, uei)
    if provides is False and uses is False and excluded is False:
        expires = _expires(entity)
        if expires is None or expires < sam.today():
            # SAM gives it as active, and its date does not bear that out today: no tick.
            text += SEC889_NO_DATE if expires is None else SEC889_DATE_PASSED.format(day=expires.isoformat())
            run.note(text + SEC889_LEFT + SEC889_BY_NAME)
            return OK
        text += SEC889_ACTIVE.format(day=expires.isoformat())
        # What whoever registered typed for a website, read as a site or not at all: only the site is shown.
        listed = vendor.typed_site(entity.website)
        if listed is None:
            run.note(text + SEC889_NO_SITE)
            return OK
        if not source or not vendor.on_site(listed, source):
            named, unnamed = SEC889_OTHER_SITE
            run.note(_fitting(text + named.format(site=listed, source=source), text + unnamed)
                     if source else text + unnamed)
            return OK
        named, unnamed = SEC889_SAME_SITE if listed == source else SEC889_PART_OF_SITE
        text = _fitting(text + "." + named.format(site=listed, source=source), text + "." + unnamed)
        run.note(text)
        # What the workflow app's tick takes as ticked.
        run.answers["sec889"] = "Yes"
        run.reasons["sec889"] = text
        return OK
    text += "."
    if provides is None or uses is None:
        text += SEC889_ANSWER_NOT_READ.format(what="provides" if provides is None else "uses")
    if excluded is None:
        text += SEC889_EXCLUSION_NOT_READ
    if provides is True or uses is True:
        run.flags.append({"kind": "sec889", "text": text + SEC889_ATTENTION + SEC889_BY_NAME})
    else:
        run.note(text + SEC889_LEFT + SEC889_BY_NAME)
    return OK


async def _sec889_lookup(run: _Run, chosen: vendor.PriceRow | None) -> str:
    """Look the suggested vendor up in SAM.gov and say what was found. Returns the step's outcome.

    Only the vendor's name is sent, and only a name the run shows beside
    the vendor's site (``name_shown``): never how the source is shown,
    never the name of a source on a mandatory source's own site, whether
    the check or the research gave it (that is skipped and says nothing:
    every other case in which nothing is looked up has a note), and never
    that of a source on a
    marketplace's or payment processor's site, where the seller is another
    than the company the site is named for, nor that of a source at a
    subdomain of a platform that hosts other parties' sites; and only for
    a source on the site the name is registered under (``vendor.own_site``),
    never at a subdomain of it, nor at a platform's own address. That the name
    is shown does not make the registration found under it the vendor's;
    see ``_sec889_found``. Nothing is sent by a run that is no longer the
    preparation's own (``_Superseded`` is raised), nor once the application
    has begun to stop. The lookup is waited for no longer than
    SEC889_WAIT_SECONDS and never beyond SEC889_BY of the time limit; cut
    short, it is ended, and is said to have run out of time.

    The client is asked on the event loop (it does not block), so no thread
    of the run's own is used and none is left behind.
    """
    # On every preparation of an agent that has a key, whatever is looked up: by the date a person
    # recorded for it, as the warning at startup. Of a key that is not set, nothing is said to expire.
    client = sam.get_client()
    expiring = sam.key_expiry() if client is not None else None
    if expiring:
        run.note((SAM_KEY_EXPIRED if expiring.past else SAM_KEY_EXPIRING).format(day=expiring.day.isoformat()))
    if chosen is None or not chosen.site:
        # No vendor, or (which vendor.choose never suggests) a source without a website: nothing to say.
        return SKIPPED
    site = chosen.site.removeprefix("www.")
    if chosen.rule_key is not None or any(mandatory.is_source_site(rule, site) for rule in mandatory.RULES):
        # "GSA Advantage", "AbilityOne", "UNICOR": what the source is called, by the check or by
        # the research, is not who sells there, and a company may be registered under that name.
        # Skipped without a word: nothing is looked up for a mandatory source's own site, and no
        # note says so.
        return SKIPPED
    # As the third-party answer reads it (_apply_prices): the page the row links to, then the site it stands for.
    for link in (chosen.link, f"https://{site}/" if site else None):
        if vendor.third_party(link):
            run.note(SEC889_ON_A_MARKETPLACE.format(site=mandatory.plain_site(link)))
            return SKIPPED
    # Read the same way: a shop at a platform's subdomain is never looked up under the platform's name.
    for link in (chosen.link, f"https://{site}/" if site else None):
        platform = vendor.shared_platform(link)
        if platform:
            run.note(SEC889_ON_A_SHARED_PLATFORM.format(site=platform))
            return SKIPPED
    # A name is the site's only on the site it is registered under: a subdomain is whoever's the holder of
    # the site says it is ("acme-labels.vercel.app", "sites.google.com"), and a platform's own address
    # ("web.app", "pages.dev") is made of a word that names nobody.
    named = vendor.own_site(site) and site not in vendor.SHARED_SITES
    name = chosen.name if named and chosen.name_shown else ""
    if not sam.normalise(name):
        run.note(SEC889_NO_NAME.format(site=site))
        return SKIPPED
    if client is None:
        _not_read(run, name, "no_key")
        return SKIPPED
    with _pools_lock:
        stopping = _stopping
    if stopping:
        _not_read(run, name, "stopping")
        return SKIPPED
    # An outside call, with the vendor's name: not for a request that has been replaced.
    await _still_mine(run.output_dir, run.intake_id, run.run_id)
    wait = min(SEC889_WAIT_SECONDS, run.time_left(SEC889_BY))
    try:
        if wait <= 0:
            raise TimeoutError
        finding = await asyncio.wait_for(client.lookup_representation(name), wait)
    except TimeoutError as e:
        _not_read(run, name, "time")
        return error_outcome(e)
    except sam.SamError as e:
        _not_read(run, name, _SAM_ERRORS.get(e.note, "failed"))
        return error_outcome(e)
    except Exception as e:
        # Type only: the text of an error can hold a web address, and so the key.
        logger.warning("The SAM.gov lookup for a preparation failed: %s", type(e).__name__)
        _not_read(run, name, "failed")
        return error_outcome(e)
    return _sec889_found(run, name, finding, site)


async def _sec889(run: _Run, chosen: vendor.PriceRow | None) -> None:
    record = run.begin("sec889")
    run.end(record, await _sec889_lookup(run, chosen))


def _numbers(numbers: list[int]) -> str:
    """ "2", "2 and 5", "2, 5 and 7". """
    said = [str(number) for number in numbers]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def _note_items(run: _Run, lines: list[EstimateLine]) -> None:
    """A note for each item left without a price, and for each whose price counts a source that is no row.

    In the order of the items. When more than MAX_ITEM_NOTES items would
    get the same note, one note says it for all of them, by their place in
    the agent's item list, where the first of them would have stood.
    """
    kinds = {NO_PRICE: MANY_NO_PRICE, NOT_PRICED: MANY_NOT_PRICED, NOT_COMPLETED: MANY_NOT_COMPLETED,
             UNLISTED: MANY_UNLISTED}
    without_a_price = {"done": NO_PRICE, "failed": NOT_PRICED}
    found: dict[str, list[int]] = {kind: [] for kind in kinds}
    for number, line in enumerate(lines, start=1):
        if not vendor.item_answer(line)["unit_price"]:
            found[without_a_price.get(line.research_status, NOT_COMPLETED)].append(number)
        if any(_is_unlisted(source) for source in line.sources):
            found[UNLISTED].append(number)
    for number, line in enumerate(lines, start=1):
        for kind, many in kinds.items():
            if number not in found[kind]:
                continue
            if len(found[kind]) <= MAX_ITEM_NOTES:
                run.note(kind.format(item=_item(line)))
            elif number == found[kind][0]:
                run.note(many.format(count=len(found[kind]), total=len(lines), numbers=_numbers(found[kind])))


def _why_failed(run: _Run) -> str:
    """The message when every step that needs the model ended in an error: by how each of them ended.

    A step the run stopped itself ran out of time; any other could not
    reach the agent. Some of each is said as that, not as either alone.
    """
    late = [step in run.cut for step in _MODEL_STEPS]
    if all(late):
        return TIMED_OUT
    return PARTLY_TIMED_OUT if any(late) else UNREACHABLE


# ── Step 7 ───────────────────────────────────────────────────────────────────
def _package_dir(output_dir: Path, intake_id: str) -> Path:
    return Path(output_dir) / "packages" / f"pkg-{intake_id}"


def _read_again(read: Callable[[], T]) -> T:
    """What ``read`` gives; after an error of the disk or the share, what it gives a moment later.

    One reading that went wrong says nothing about the package (see
    app.api.routes.packages.current_record). When the second goes wrong as
    well, its ``OSError`` is raised: what is stored is then not known.
    """
    try:
        return read()
    except OSError:
        time.sleep(READ_AGAIN_AFTER)
        return read()


def _other_forms(run: _Run) -> tuple[bool, bool]:
    """Whether a package that can be used is stored, and whether forms this run did not ask for are being generated.

    The second is said of a generation under way whose note names another
    preparation's run, or none (a person asked for it): not of this run's
    own, which it says itself was not waited for. The package code does not
    publish an earlier run's forms once this run is the current one, so
    nothing is said about whether such forms will appear.

    Raises the ``OSError`` when the package cannot be read just now, twice
    over, and whatever else goes wrong in looking: neither is "no forms are
    stored".
    """
    package_dir = _package_dir(run.output_dir, run.intake_id)

    def both() -> tuple[dict | None, dict | None]:
        # The note first, as the package code reads the two (see its current_record).
        return packages_route._pending_of(package_dir), packages_route.current_record(package_dir)

    waiting_for, record = _read_again(both)
    if record is None:
        return False, False
    stored = record.get("status") in packages_route.READY
    under_way = record.get("regenerating") is True or record.get("status") == PackageStatus.GENERATING.value
    mine = waiting_for is not None and waiting_for.get("preparation") == run.run_id
    return stored, under_way and not mine


def _generate(intake_id: str, run_id: str) -> str:
    """Start a package for the intake and make its documents, here and now. Blocks; raises what they raise.

    As the service API does it: nobody is signed in, and the package is the
    intake's owner's. ``start_package`` queues the documents as a background
    task of a request; there is no request here, so it is run at once.

    The package is asked for under this run's id: it is started only while
    the run is the preparation's current one (else NotCurrentError, and
    nothing was started), and published only while it still is. Returns the
    token of the generation it started, which a package it completed carries.
    """
    tasks = BackgroundTasks()
    packages_route.start_package(PackageGenerateRequest(intake_id=intake_id), tasks, get_settings(),
                                 preparation_run=run_id)
    [task] = tasks.tasks
    token = inspect.signature(task.func).bind(*task.args, **task.kwargs).arguments["generation"]
    task.func(*task.args, **task.kwargs)
    return token


def _made_by(output_dir: Path, intake_id: str, token: str) -> dict | None:
    """The package's record when it is the one this generation completed, else None.

    A generation that failed, or was overtaken, leaves an earlier package
    in place, still marked completed, and another generation may complete
    one meanwhile: only the record that carries this generation's token
    holds this run's forms.

    Raises the ``OSError`` when the record cannot be read just now, twice
    over: whether the forms are there is then not known.
    """
    record = _read_again(partial(packages_route.current_record, _package_dir(output_dir, intake_id)))
    if record is None or record.get("status") != PackageStatus.COMPLETED.value or record.get("generation") != token:
        return None
    return record


def _ended_late(left: threading.Event, build: "Future[str]") -> None:
    """Log how a build ended that the run had stopped waiting for. By type: an error's text is not logged."""
    if left.is_set() and not build.cancelled() and build.exception() is not None:
        logger.warning("Forms for a preparation failed after it ended: %s", type(build.exception()).__name__)


def _tell(loop: asyncio.AbstractEventLoop, ended: asyncio.Event, build: "Future[str]") -> None:
    try:
        loop.call_soon_threadsafe(ended.set)
    except RuntimeError:
        pass            # the loop is gone, and nobody is waiting


async def _forms(run: _Run) -> str:
    """Step 7: the package for the intake's path, as the generator makes it. Returns the step's outcome.

    ``output_dir`` must be the configured one: the generator reads the setting.
    """
    estimate = await _in_thread(estimate_store.load, run.output_dir, run.intake_id)
    if estimate is None or not EstimateResponse.from_estimate(estimate).ready:
        run.note(NO_PACKAGE)
        return SKIPPED
    wait = run.time_left(FORMS_BY)
    if wait <= 0:
        run.note(FORMS_NO_TIME)
        return SKIPPED
    # Generation blocks and cannot be interrupted, so it runs on a thread of
    # its own kind and is waited for only as long as the time limit allows.
    # It is not tied to this task: once begun it carries on by itself, the
    # package appears later, and how it ended is logged whoever is still
    # waiting (the callback is there from the start).
    ended, left = asyncio.Event(), threading.Event()
    try:
        build = _pool(_FORMS).submit(_generate, run.intake_id, run.run_id)
    except (ApplicationStopping, RuntimeError) as e:
        # The application is stopping (RuntimeError: its threads were ended just as the forms were
        # handed to them). Nothing was generated, and nothing will be.
        run.note(FORMS_FAILED)
        return error_outcome(ApplicationStopping() if isinstance(e, RuntimeError) else e)
    build.add_done_callback(partial(_ended_late, left))
    build.add_done_callback(partial(_tell, asyncio.get_running_loop(), ended))
    try:
        await asyncio.wait_for(ended.wait(), wait)
    except TimeoutError as e:
        if not build.done():
            left.set()
            # A build no thread had taken up yet is withdrawn: nothing was generated, and nothing will be.
            run.note(FORMS_NO_TIME if build.cancel() else FORMS_UNFINISHED)
            return error_outcome(e)
    except BaseException:
        # The run itself is being stopped: a build not begun is withdrawn, one under way is left to end.
        left.set()
        build.cancel()
        raise
    try:
        token = build.result()
    except store.NotCurrentError:
        raise _Superseded from None
    except Exception as e:
        logger.warning("Forms for a preparation failed: %s", type(e).__name__)
        run.note(FORMS_FAILED)
        return error_outcome(e)
    try:
        record = await _in_thread(_made_by, run.output_dir, run.intake_id, token)
    except OSError as e:
        # The generation has ended; what it left could not be read. Everything
        # the run found stands, and the forms are for a person to look at.
        logger.warning("Forms for a preparation could not be read back: %s", type(e).__name__)
        run.note(FORMS_NOT_READ_BACK)
        return NOT_READ_BACK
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
    if outcome not in (OK, NOT_READ_BACK):
        # Whatever stopped this run's forms, an earlier package may still be
        # there, and forms asked for elsewhere may be on their way.
        try:
            stored, others = await _in_thread(_other_forms, run)
        except Exception as e:
            # An error of the disk, or any other: what is stored is not known, and that is
            # what is said. By type: the text of an error can hold what a file held.
            logger.warning("The package of a preparation could not be read: %s", type(e).__name__)
            run.note(FORMS_NOT_KNOWN)
            return
        if stored:
            run.note(OLD_PACKAGE)
        if others:
            run.note(OTHER_FORMS)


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
    quote = run.brief.quote
    period = (quote.period_start, quote.period_end) if quote and quote.period_start and quote.period_end else None
    if not await _if_mine(run, _update_intake, run.output_dir, run.intake_id, is_it, read, period):
        run.note(INTAKE_NOT_UPDATED)

    # 3 and 4, side by side: price research (existing) and the mandatory
    # sources. Both search for the same items, the lines of a fresh estimate.
    research_record = run.begin("research")
    research_run_id = uuid4().hex[:12]
    # The items of a quote are all kept, each with the quote's price; no more of them are
    # searched for than of items typed.
    quoted = run.brief.quote is not None
    most = _most_searched() if quoted else None
    lines, started = await _if_mine(run, _new_estimate, run, items.items, research_run_id, most)
    mandatory_record = run.begin("mandatory")
    searches = (
        asyncio.ensure_future(_research(run, research_record, lines, started, research_run_id)),
        asyncio.ensure_future(_mandatory(run, mandatory_record, read.reading, lines[:most])),
    )
    try:
        lines, checked = await asyncio.gather(*searches)
    finally:
        for search in searches:
            search.cancel()
    # A run that was overtaken while it searched ends here: its searches were
    # refused (see _WhileCurrent), and what is left of it is nobody's.
    await _still_mine(run.output_dir, run.intake_id, run.run_id)
    # A quote's prices are its items' prices; without one, the requestor's own price for the purchase.
    lines = await (_quote_prices(run, lines, most) if most is not None else _requestor_price(run, lines))
    _looked_up_on_gsa(run, checked)
    _note_items(run, lines)
    for text in checked.notes:
        run.note(text)

    if all(is_error(run.outcome(step)) for step in _MODEL_STEPS):
        raise _Failed(_why_failed(run))

    # 5. Suggest a vendor (no model). The rows are built from the findings of
    # the same check whose sentences step 6 is given.
    record = run.begin("vendor")
    rows = vendor.build_rows(lines, checked.findings)
    chosen = vendor.choose(rows, lines, run.known_price)
    run.end(record, OK if chosen else (NO_ANSWER if rows else SKIPPED))
    _apply_prices(run, lines, rows, chosen, checked)

    # The suggested vendor's Section 889 representation, from SAM.gov (no
    # model): after the suggestion, before the statement and the forms.
    await _sec889(run, chosen)

    # 6. Why the price is fair and reasonable (no model): written from the rows and step 4's sentences.
    record = run.begin("reasonable")
    # The sentences and what the check came back for are those of the same check as the findings.
    evidence = reasonable.evidence_from(rows, lines, checked.sentences, checked.answered, checked.unclear)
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
    """Store the outcome, unless the preparation is gone, belongs to a newer run or is no longer pending.

    A result is stored as ready only while the preparation is inside its
    time limit as a reader counts it (``Preparation.is_stale``, by the
    clock; the run counts its own time otherwise, and writing takes a
    moment). Past it a reader has been told that the run ran out of time,
    and may have stopped asking: that is what is stored, so that nobody
    reads failed and then ready. The forms of such a run are not
    published either (app.api.routes.packages).
    """
    if store.load(output_dir, intake_id) is None:
        return

    def apply(current: Preparation | None) -> Preparation:
        if current is None or current.run_id != run_id or current.status != "pending":
            # Not the run's own any more, or stored already as stopped (``give_up``): that stands.
            raise _Superseded
        current.steps = steps
        current.finished_at = now_iso()
        if result is not None and current.is_stale(get_settings().PREPARATION_TIMEOUT_SECONDS):
            current.status, current.result, current.message = "failed", None, TIMED_OUT
        elif result is not None:
            current.status, current.result, current.message = "ready", result, None
        else:
            current.status, current.result, current.message = "failed", None, message
        return current

    try:
        store.mutate(output_dir, intake_id, apply)
    except _Superseded:
        pass


def give_up(output_dir: Path, intake_id: str, run_id: str) -> None:
    """Store that the run gave no result: it stopped. Only for a run that will not go on.

    One that was never begun (the request that asked for it failed), or one
    that is about to be stopped (the application is stopping). Nothing is
    written unless the preparation is still that run's and still pending:
    a run that ended by itself has stored how, and a newer request is left
    alone. Never for a run that is to go on: stored as failed, the forms it
    asked for are not published (app.api.routes.packages), and it stores
    no result over this (``_finish``).

    Blocks, waiting for the preparation's lock. Raises the ``OSError`` when
    the preparation cannot be read or written.
    """
    def apply(current: Preparation | None) -> Preparation:
        if current is None or current.run_id != run_id or current.status != "pending":
            raise _Superseded
        current.finished_at = now_iso()
        current.status, current.result, current.message = "failed", None, STOPPED
        return current

    if store.load(output_dir, intake_id) is None:
        return
    try:
        store.mutate(output_dir, intake_id, apply)
    except _Superseded:
        pass


async def abandon(output_dir: Path, intake_id: str, run_id: str) -> None:
    """``give_up`` for a caller on the event loop, on the run's own threads for work on the stores."""
    await _in_thread(give_up, Path(output_dir), intake_id, run_id)


def _age(preparation: Preparation, limit: float) -> float:
    """How long ago the preparation was asked for, in seconds: from nothing to the whole time limit.

    A time that cannot be read is the whole limit ago: nothing says the run
    has any time left, and a reader is told the same (Preparation.is_stale).
    """
    try:
        asked = datetime.fromisoformat(preparation.started_at)
    except ValueError:
        return max(limit, 0.0)
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo=UTC)
    return min(max((datetime.now(UTC) - asked).total_seconds(), 0.0), max(limit, 0.0))


async def run(output_dir: Path, intake_id: str, run_id: str, brief: Brief) -> None:
    """Prepare the purchase and store the outcome. Never raises: it runs as a background task.

    The preparation must be stored already, pending, under ``run_id``: a
    run that does not find it so does nothing. One that starts when its
    share of the time for reading the purchase has already passed begins
    nothing, and says that it ran out of time.
    """
    output_dir = Path(output_dir)
    try:
        limit = float(get_settings().PREPARATION_TIMEOUT_SECONDS)
        current = await _in_thread(store.load, output_dir, intake_id)
        if current is None or current.run_id != run_id or current.status != "pending":
            return
        began = time.monotonic() - _age(current, limit)
        message: str | None = None
        provider: LLMProvider | None = None
        left = began + limit * READ_BY - time.monotonic()
        if left <= 0:
            message = TIMED_OUT
        else:
            try:
                # Starting the provider's client reads files and may call out: off the event
                # loop, on the threads the model calls use, and not waited for beyond the time
                # for reading.
                provider = await asyncio.wait_for(asyncio.to_thread(get_provider), left)
            except TimeoutError:
                message = TIMED_OUT
            else:
                if provider is None or not provider.supports_search:
                    message = NO_SEARCH
        if message is not None or provider is None:
            await _in_thread(_finish, output_dir, intake_id, run_id, [], None, message)
            return
    except Exception as e:
        logger.error("Preparation for %s could not start: %s", intake_id, type(e).__name__)
        return
    state = _Run(output_dir, intake_id, run_id, brief, _WhileCurrent(provider, output_dir, intake_id, run_id),
                 limit, began)
    result: dict[str, Any] | None = None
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
        await _in_thread(_finish, output_dir, intake_id, run_id, state.steps, result, message)
    except Exception as e:
        logger.error("Could not store the preparation for %s: %s", intake_id, type(e).__name__)
