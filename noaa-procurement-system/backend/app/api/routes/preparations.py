"""Prepare this purchase: the workflow app's two calls, part of the private service API.

POST asks for an unattended preparation of a purchase request and answers
at once; GET reports it. Both exist only when SERVICE_API_TOKEN is set, and
both act only on an intake the workflow app made (app.api.routes.service).

The run itself (app.preparation.runner.run) is a task on the event loop
that this module keeps hold of until it has ended: not a task of the
request, which would be waited for before the connection is free again.
When the application stops, the runs still going are first stored as
stopped and then stopped, before the runner's threads are ended (``stop``).

A preparation is under way while it is stored as pending and its time limit
has not passed. One that is still pending past the limit will never be
finished (its process died, or it was stopped): a reader is told that it
failed, and it may be asked for again.

Nothing here logs the token, a request body or an owner's address: a
reference, and errors by their type.
"""
import asyncio
import logging
import math
import re
from contextlib import ExitStack, suppress
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, StrictBool, StrictInt, StringConstraints, field_validator

from app.api.routes.service import (
    CANNOT_LOOK,
    NOT_FOUND,
    REF,
    ServiceIntake,
    _own_intake,
    a_pr_number,
    a_reference,
    a_return_link,
    an_owner,
    check_return_url,
    put_intake,
    read_body,
    reference_is_an_intake,
    require_service,
)
from app.config import Settings, get_settings
from app.models.estimate import MAX_QUANTITY, MAX_UNIT_PRICE
from app.models.text import TextBody, pasted
from app.preparation import quote as quote_reading
from app.preparation import runner, store
from app.preparation.models import (
    MAX_ESTIMATE_SOURCE_LENGTH,
    MAX_TEXT_LENGTH,
    UNREACHABLE,
    Brief,
    Preparation,
    Quote,
    QuoteItem,
    money,
    now_iso,
)

logger = logging.getLogger(__name__)

# Not in the published schema: the API is private, and is absent altogether when switched off.
router = APIRouter(prefix="/service", dependencies=[Depends(require_service)], include_in_schema=False)

UNDER_WAY = "A preparation is already under way."
# The two lists come from the workflow app's own configuration, which holds any
# text that is not empty: only their size is held to something, well above
# what that configuration has.
MAX_LIST_ENTRIES = 100
MAX_LABEL_LENGTH = 1000
MAX_KEY_LENGTH = 200
NOT_AN_AMOUNT = "An amount in US dollars that is not negative, for example 420 or 420.50."
NOT_A_PRICE = "A price in US dollars of at least a cent, for example 420 or 420.50."
# What is said of a quote's file that is not read (POST /service/quotes/read). A requestor reads these.
NOT_A_QUOTE_FILE = "Only a PDF, a Word document (.docx) or an Excel workbook (.xlsx) can be read."
QUOTE_TOO_LARGE = f"The file is larger than {quote_reading.MAX_FILE_BYTES // (1024 * 1024)} MB."
NOTHING_READ = ("No priced items could be read from the file. A scanned page is a picture, and its text "
                "cannot be read.")
# An amount as the workflow app takes one typed: an optional "$", digits (thousands may
# be marked with commas) and an optional decimal part. ".50" and "3200." are amounts too.
AMOUNT = re.compile(r"\s*(?:\$\s*)?(?:([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]*))?|\.([0-9]+))\s*")

Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_LABEL_LENGTH)]


class ExtraApproval(TextBody):
    """A kind of purchase that needs an extra approval. Whatever else an entry holds is not kept."""
    # Kept exactly as sent: the workflow app matches a key it gets back whole.
    key: str = Field(..., min_length=1, max_length=MAX_KEY_LENGTH)
    label: Label


def an_amount(value: object) -> Decimal:
    """The amount in dollars that was sent, as a number or as typed. Raises InvalidOperation for what is none.

    None: a negative amount, one that is not finite, and text that is not
    an amount written out ("$1,234.50", "420", ".5").
    """
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise InvalidOperation
    if isinstance(value, str):
        typed = AMOUNT.fullmatch(value)
        if typed is None:
            raise InvalidOperation
        whole, decimals, bare = typed.groups()
        return Decimal((whole or "0").replace(",", "") + "." + ((decimals if whole else bare) or "0"))
    if not math.isfinite(value) or value < 0:
        raise InvalidOperation
    return Decimal(str(value))


def _one_line(value: str | None, limit: int) -> str | None:
    """Text of a quote as it is kept: one line of at most ``limit`` characters, or None for one that is blank."""
    if value is None:
        return None
    value = " ".join(pasted(value).split())
    if len(value) > limit:
        raise ValueError(f"At most {limit} characters.")
    return value or None


class QuoteItemBody(TextBody):
    """One line of the requestor's quote."""
    description: str
    part_number: str | None = None
    manufacturer: str | None = None
    quantity: StrictInt = Field(default=1, ge=1, le=MAX_QUANTITY)
    unit_price: str

    @field_validator("description")
    @classmethod
    def _described(cls, value: str) -> str:
        value = _one_line(value, quote_reading.MAX_DESCRIPTION)
        if not value:
            raise ValueError("Required.")
        return value

    @field_validator("part_number", "manufacturer")
    @classmethod
    def _identified(cls, value: str | None) -> str | None:
        return _one_line(value, quote_reading.MAX_IDENTIFIER)

    @field_validator("unit_price", mode="before")
    @classmethod
    def _priced(cls, value: object) -> str:
        """The price of one unit in dollars and cents: at least a cent, and no more than a price can be."""
        try:
            price = money(an_amount(value))
            if not Decimal("0.01") <= Decimal(price) <= MAX_UNIT_PRICE:
                raise InvalidOperation
            return price
        except (InvalidOperation, ValueError, OverflowError):
            raise ValueError(NOT_A_PRICE) from None


class QuoteBody(TextBody):
    """The requestor's quote as the workflow app read it from the file it keeps (``POST /service/quotes/read``)."""
    vendor: str | None = None
    number: str | None = None
    date: str | None = None
    items: list[QuoteItemBody] = Field(..., min_length=1, max_length=quote_reading.MAX_ITEMS)
    # True when the requestor changed the lines after the file was read: they are then taken as sent.
    changed: StrictBool = False
    # The period of performance the quote gives, as YYYY-MM-DD. Kept only as a whole:
    # two days, the second not before the first.
    period_start: str | None = None
    period_end: str | None = None

    @field_validator("period_start", "period_end")
    @classmethod
    def _a_day(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        day = quote_reading.a_day(value.strip())
        if day is None:
            raise ValueError("Not a date written as YYYY-MM-DD.")
        return day

    @field_validator("vendor")
    @classmethod
    def _sold_by(cls, value: str | None) -> str | None:
        return _one_line(value, quote_reading.MAX_VENDOR)

    @field_validator("number")
    @classmethod
    def _numbered(cls, value: str | None) -> str | None:
        return _one_line(value, quote_reading.MAX_NUMBER)

    @field_validator("date")
    @classmethod
    def _dated(cls, value: str | None) -> str | None:
        return _one_line(value, quote_reading.MAX_DATE)

    def quote(self) -> Quote:
        period = quote_reading.a_period(self.period_start, self.period_end) or (None, None)
        return Quote(
            items=tuple(QuoteItem(description=item.description, unit_price=Decimal(item.unit_price),
                                  quantity=item.quantity, part_number=item.part_number,
                                  manufacturer=item.manufacturer) for item in self.items),
            vendor=self.vendor or "", number=self.number, date=self.date, changed=self.changed,
            **dict(zip(("period_start", "period_end"), period, strict=True)),
        )


class PreparationRequest(TextBody):
    """What the workflow app sends (its app/bot_client.py, ``prepare``)."""
    external_ref: str
    owner_email: str
    what: str
    why: str
    # Dollars and cents once read, e.g. "420.00". Sent as a number, or as text; may be nothing.
    estimated_cost: str
    purchase_path: Literal["micropurchase", "over_micropurchase"]
    return_url: str | None = None
    prohibited_items: list[Label] = Field(default_factory=list, max_length=MAX_LIST_ENTRIES)
    extra_approvals: list[ExtraApproval] = Field(default_factory=list, max_length=MAX_LIST_ENTRIES)
    # True or False when a person has settled whether this is IT; null or absent when nobody has.
    is_it_purchase: StrictBool | None = None
    # Where the estimated cost comes from, when the requestor knows the price: a web address
    # or a line of text. Null, absent or blank when they gave none.
    estimate_source: str | None = None
    # What was read from the quote the requestor uploaded, when they uploaded one: null or absent otherwise.
    quote: QuoteBody | None = None
    # The PR number the requestor already has, when they have one. For the forms: no model is given it.
    pr_number: str | None = None

    # The reference, the owner and the return link are held to the rules of an intake.
    _ref = field_validator("external_ref")(a_reference)
    _owner = field_validator("owner_email")(an_owner)
    _url = field_validator("return_url")(a_return_link)
    _pr = field_validator("pr_number")(a_pr_number)

    @field_validator("what", "why")
    @classmethod
    def _typed(cls, value: str) -> str:
        """The title or the reason as it is kept: stored, given to the agent, and compared when asked again.

        Text pasted from a document can hold a control character that
        nobody typed (a vertical tab, a form feed, U+0085): each is taken
        as one space (``pasted``, as in an intake's name), before the text
        is trimmed and counted, so that text of nothing else is still
        refused as empty.
        """
        value = pasted(value).strip()
        if not value:
            raise ValueError("Required.")
        if len(value) > MAX_TEXT_LENGTH:
            raise ValueError(f"At most {MAX_TEXT_LENGTH} characters.")
        return value

    @field_validator("estimate_source")
    @classmethod
    def _sourced(cls, value: str | None) -> str | None:
        """The source of the estimate as it is kept: one line, or None for one that is blank."""
        if value is None:
            return None
        value = " ".join(pasted(value).split())
        if len(value) > MAX_ESTIMATE_SOURCE_LENGTH:
            raise ValueError(f"At most {MAX_ESTIMATE_SOURCE_LENGTH} characters.")
        return value or None

    @field_validator("estimated_cost", mode="before")
    @classmethod
    def _amount(cls, value: object) -> str:
        """The amount in dollars and cents. Only a negative amount, or what is no amount, is refused.

        No amount: also a number too large to be given in cents. Nothing is
        nothing whatever its sign ("-0.0" is a number JSON can carry).
        """
        try:
            amount = an_amount(value)
            return money(amount if amount else Decimal(0))
        except (InvalidOperation, ValueError, OverflowError):
            # OverflowError: a whole number past the largest float, as ``math.isfinite`` refuses it.
            raise ValueError(NOT_AN_AMOUNT) from None

    @field_validator("prohibited_items")
    @classmethod
    def _named(cls, value: list[str]) -> list[str]:
        # A blank entry names nothing to look for.
        return [label for label in value if label]

    def brief(self) -> Brief:
        """What the agent may know. No owner, no reference, no return link and no purchase path."""
        return Brief(
            what=self.what, why=self.why, estimated_cost=self.estimated_cost,
            prohibited_items=tuple(self.prohibited_items),
            extra_approvals=tuple((entry.key, entry.label) for entry in self.extra_approvals),
            is_it_purchase=self.is_it_purchase,
            estimate_source=self.estimate_source,
            quote=self.quote.quote() if self.quote else None,
        )

    def intake(self) -> ServiceIntake:
        """The intake this request is for, as ``POST /service/intakes`` takes one."""
        return ServiceIntake(
            external_ref=self.external_ref, owner_email=self.owner_email,
            procurement_name=_as_a_name(self.what),
            is_it_purchase=self.is_it_purchase, purchase_path=self.purchase_path,
            # No figure yet is no estimated value, not one of nothing.
            estimated_value=self.estimated_cost if Decimal(self.estimated_cost) else None,
            return_url=self.return_url, pr_number=self.pr_number,
        )


def _as_a_name(what: str) -> str:
    """What is to be bought, as an intake's name: a name is one line."""
    return " ".join(what.split())


async def _body(request: Request) -> PreparationRequest:
    return await read_body(request, PreparationRequest)


class _UnderWay(Exception):
    pass


def _cannot_look(intake_id: str, error: OSError) -> HTTPException:
    """The answer when the preparation, or its intake, cannot be read or written just now.

    By type: an error's text is not logged.
    """
    logger.warning("service: what is stored for %s could not be read or written (%s)", intake_id, type(error).__name__)
    return HTTPException(status_code=503, detail=CANNOT_LOOK)


def _refused(error: HTTPException) -> HTTPException:
    """A reference that is not this owner's to use, as this call refuses it: 403, where an intake's call says 409.

    The workflow app shows every 409 of this call as a preparation already
    under way. Any other answer is passed on as it is.
    """
    return HTTPException(status_code=403, detail=error.detail) if error.status_code == 409 else error


def _is_under_way(preparation: Preparation | None, settings: Settings) -> bool:
    """Pending, and inside its time limit. Pending past it, nothing will finish it: it may be asked for again."""
    return (preparation is not None and preparation.status == "pending"
            and not preparation.is_stale(settings.PREPARATION_TIMEOUT_SECONDS))


def _store_pending(body: PreparationRequest, settings: Settings) -> str:
    """Store the request as a pending preparation under a new run, and give that run's id.

    Whatever was stored is replaced: from here on an earlier run is no
    longer the preparation's own, and writes and publishes nothing more.
    Refused (``_UnderWay``) while one is under way.
    """
    run_id = uuid4().hex[:12]

    def ask(current: Preparation | None) -> Preparation:
        if _is_under_way(current, settings):
            raise _UnderWay
        return Preparation(intake_id=body.external_ref, run_id=run_id, status="pending", started_at=now_iso(),
                           request=body.model_dump(mode="json"))

    store.mutate(Path(settings.OUTPUT_DIR), body.external_ref, ask)
    return run_id


def _put_intake(body: PreparationRequest, settings: Settings) -> None:
    """Make the request's intake, or bring it up to date. One that cannot be written just now is a 503.

    As is whatever else of the reference cannot be removed or written on
    the way: an error of the disk or the share, to be asked again.
    """
    try:
        put_intake(body.intake(), settings, purpose=body.why)
    except OSError as e:
        raise _cannot_look(body.external_ref, e) from None


def _accept(body: PreparationRequest, settings: Settings) -> str:
    """Take the request: the intake made or brought up to date, and the preparation stored as pending.

    Returns the id of the run to begin. Blocking (it waits for the
    reference to be free of another request, and for the preparation's
    lock, which a publish holds while files move): never called on the
    event loop.

    One request for a reference is taken at a time, from its first look to
    its last write (``store.asking``): of two that arrive together the
    second finds the first one's preparation under way, and is refused.

    For an intake that is there, the new run is stored before anything of
    the intake changes: an earlier run that is still going (one past its
    time limit, or one that ended ready with its forms still being made)
    then works on nothing that this request changed. For a reference with
    no intake, the intake is made first: making it removes whatever
    preparation was left under the reference, which is why one that is
    under way is looked for before.

    The intake's name and its purpose become this request's title and
    reason, each when the intake still holds exactly what the service
    itself last wrote there (``put_intake``, which records it in the
    intake): one changed by hand since stays. What became of the request
    before this one does not matter to that.
    """
    check_return_url(body.return_url, settings)
    with ExitStack() as held:
        try:
            held.enter_context(store.asking(Path(settings.OUTPUT_DIR), body.external_ref))
        except OSError as e:
            raise _cannot_look(body.external_ref, e) from None
        return _accept_alone(body, settings)


def _accept_alone(body: PreparationRequest, settings: Settings) -> str:
    """``_accept``, as the only request for the reference that is being taken."""
    output_dir, intake_id = Path(settings.OUTPUT_DIR), body.external_ref
    try:
        exists = reference_is_an_intake(intake_id, body.owner_email, settings)
        # Before anything is written. Asked again as the preparation is stored, with its own lock held.
        try:
            under_way = _is_under_way(store.load(output_dir, intake_id), settings)
        except OSError as e:
            raise _cannot_look(intake_id, e) from None
        if under_way:
            raise _UnderWay
        if not exists:
            _put_intake(body, settings)
        try:
            run_id = _store_pending(body, settings)
        except OSError as e:
            raise _cannot_look(intake_id, e) from None
    except _UnderWay:
        raise HTTPException(status_code=409, detail=UNDER_WAY) from None
    except HTTPException as refused:
        raise _refused(refused) from None
    if exists:
        try:
            _put_intake(body, settings)
        except BaseException as e:
            # No run was begun under the new id, and none will be: said at once, so that the
            # request is not left waiting for it and may be asked again.
            _give_up(output_dir, intake_id, run_id)
            if isinstance(e, HTTPException):
                raise _refused(e) from None
            raise
    logger.info("service: preparation of %s asked for", intake_id)
    return run_id


def _give_up(output_dir: Path, intake_id: str, run_id: str) -> None:
    """Store that a run which is not going (never begun, or stopped) gave no result. Never raises."""
    try:
        runner.give_up(output_dir, intake_id, run_id)
    except Exception as e:
        # Still pending, then, until its time limit has passed: a reader is told that it failed from there on.
        logger.warning("service: the preparation of %s could not be stored as stopped (%s)", intake_id,
                       type(e).__name__)


# The runs that are going, each with what names it: the output directory, the intake and the run's id.
_runs: dict[asyncio.Task, tuple[Path, str, str]] = {}
# Requests being taken: see start_preparation.
_taking: set[asyncio.Task] = set()


def _ended(task: asyncio.Task) -> None:
    _runs.pop(task, None)
    if not task.cancelled() and task.exception() is not None:
        # The run stores its own failures; this is a fault in the program. By type only.
        logger.error("service: a preparation's run raised %s", type(task.exception()).__name__)


def _taken(task: asyncio.Task) -> None:
    _taking.discard(task)
    if not task.cancelled():
        task.exception()            # read here, so that one nobody waited for is not complained of


async def _take(body: PreparationRequest, settings: Settings) -> None:
    """Take the request off the event loop, then begin its run on it."""
    run_id = await run_in_threadpool(_accept, body, settings)
    output_dir = Path(settings.OUTPUT_DIR)
    task = asyncio.get_running_loop().create_task(runner.run(output_dir, body.external_ref, run_id, body.brief()))
    _runs[task] = (output_dir, body.external_ref, run_id)
    task.add_done_callback(_ended)


@router.post("/preparations", status_code=202)
async def start_preparation(body: PreparationRequest = Depends(_body),
                            settings: Settings = Depends(get_settings)) -> dict:
    """Ask for a purchase to be prepared. Answers at once; the preparation is read with the GET below."""
    # Taking the request and beginning its run are one step that a caller who goes away
    # cannot part: a preparation stored as pending always has its run.
    taking = asyncio.ensure_future(_take(body, settings))
    _taking.add(taking)
    taking.add_done_callback(_taken)
    await asyncio.shield(taking)
    return {"id": body.external_ref, "status": "pending"}


@router.get("/preparations/{external_ref}")
def read_preparation(external_ref: str, settings: Settings = Depends(get_settings)) -> dict:
    """The preparation as it stands: pending, failed with a sentence for the requestor, or ready with its result.

    404 when none was asked for under the reference (the workflow app then
    lets it be asked for again), so never for one that is there and cannot
    be read just now: that is a 503. The preparation is one file, written
    whole, and is read without its lock: this never waits.
    """
    if not REF.fullmatch(external_ref):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if _own_intake(external_ref, settings) is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        preparation = store.load(Path(settings.OUTPUT_DIR), external_ref)
    except OSError as e:
        raise _cannot_look(external_ref, e) from None
    if preparation is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return preparation.public_view(settings.PREPARATION_TIMEOUT_SECONDS)


async def _file(request: Request) -> bytes:
    """The body as the file it is, read only after the token was accepted and the file's name looked at.

    No more than the largest file that is read: a larger length is refused
    as declared, and the read stops at the limit whatever was declared.
    """
    too_large = HTTPException(status_code=413, detail=QUOTE_TOO_LARGE)
    declared = request.headers.get("content-length")
    if declared and declared.isascii() and declared.isdigit() and (
            len(declared) > 12 or int(declared) > quote_reading.MAX_FILE_BYTES):
        raise too_large
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > quote_reading.MAX_FILE_BYTES:
            raise too_large
    return bytes(received)


@router.post("/quotes/read")
async def read_quote(request: Request, filename: str = "") -> dict:
    """Read the quote in the body (a PDF, a Word document or an Excel workbook, named by ``filename``).

    Answers with what was read; nothing of the file or of the reading is
    stored here. The workflow app keeps the file, and sends the reading
    with the preparation it asks for (``PreparationRequest.quote``).

    415 for a type that is not read, or a file that is not what its name
    says; 413 for one too large; 422 when no priced line could be read
    from it; 503 when the agent cannot be asked just now. Each with a
    sentence the requestor can be shown.
    """
    if quote_reading.kind_of(filename) is None:
        raise HTTPException(status_code=415, detail=NOT_A_QUOTE_FILE)
    data = await _file(request)
    provider = runner.get_provider()
    if provider is None:
        raise HTTPException(status_code=503, detail=UNREACHABLE)
    try:
        lines = await run_in_threadpool(quote_reading.lines_of, filename, data)
        reading = await quote_reading.read(provider, lines)
    except quote_reading.NotAQuoteFile:
        raise HTTPException(status_code=415, detail=NOT_A_QUOTE_FILE) from None
    except quote_reading.NothingRead:
        raise HTTPException(status_code=422, detail=NOTHING_READ) from None
    except Exception as e:
        # Type only: a provider's error can repeat the prompt, which holds the quote.
        logger.warning("service: a quote could not be read (%s)", type(e).__name__)
        raise HTTPException(status_code=503, detail=UNREACHABLE) from None
    logger.info("service: a quote was read (%d items)", len(reading.items))
    return {"quote": reading.answer()}


async def stop() -> None:
    """Store each run that is still going as stopped, and stop it. For the application as it stops.

    Before the runner's threads are ended (``runner.stop``): a run still
    going then would begin work on threads that nothing ends.

    A run is stored as stopped before it is told to stop, with its
    preparation's lock held (``runner.give_up``). A reader is told at once,
    and the request may be asked again at once. Forms the run had begun
    are finished, and from that write on they are not published (the
    package code publishes none for a preparation that failed, and looks
    with the same lock held); nor does the run store a result over it
    (``runner._finish``). Forms and a result that were stored before that
    write stay as they are: the result is then the run's own, and it is
    not said to have stopped.

    A request being taken is waited for, with no limit, however long it
    waits for a lock: it is on a thread that cannot be called back, and
    the process would not end before that thread has, whether or not this
    waited. The runs are not stopped until it has been taken.

    Cancelled itself while it waits, it still does all of this before it
    says so: what it waits for is not cancelled with it. A request being
    taken would otherwise be stored as pending and never have a run, and a
    run would be left going with the threads about to be ended.
    """
    stopping = asyncio.ensure_future(_stop())
    try:
        await asyncio.shield(stopping)
    except asyncio.CancelledError:
        while not stopping.done():
            # However often it is told: asyncio.wait leaves what it waits for as it is.
            with suppress(asyncio.CancelledError):
                await asyncio.wait({stopping})
        if not stopping.cancelled() and stopping.exception() is not None:
            # Read here, so that it is not complained of as never retrieved. By type only.
            logger.error("service: stopping the preparations raised %s", type(stopping.exception()).__name__)
        raise


async def _stop() -> None:
    """What ``stop`` does, as a task of its own that a cancelled ``stop`` leaves going."""
    loop = asyncio.get_running_loop()
    for taking in [task for task in _taking if task.get_loop() is loop]:
        # A request being taken is let finish: it begins its run, which is then stopped with the others.
        await asyncio.gather(taking, return_exceptions=True)
    going = {task: run for task, run in _runs.items() if task.get_loop() is loop and not task.done()}
    # Stored before the runs are told: see ``stop``.
    stored = await asyncio.gather(*(runner.abandon(*run) for run in going.values()), return_exceptions=True)
    for (_, intake_id, _), error in zip(going.values(), stored, strict=True):
        if isinstance(error, BaseException):
            # Still pending, then, until its time limit has passed: forms that end before that are published.
            logger.warning("service: the preparation of %s could not be stored as stopped (%s)", intake_id,
                           type(error).__name__)
    for task in going:
        task.cancel()
    await asyncio.gather(*going, return_exceptions=True)
