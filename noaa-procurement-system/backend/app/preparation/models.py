"""What a preparation stores, and the brief the agent works from.

A preparation is one unattended run of "Prepare this purchase" for one intake.
It is stored by app.preparation.store and read by the workflow app through
app.api.routes.preparations.
"""
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, Field

PreparationStatus = Literal["pending", "ready", "failed"]
StepName = Literal["itemise", "read", "research", "mandatory", "vendor", "sec889", "reasonable", "forms"]

# What the workflow app may send as free text, per field.
MAX_TEXT_LENGTH = 2000
# The most the source of the requestor's estimate is given in.
MAX_ESTIMATE_SOURCE_LENGTH = 200

# Messages a requestor reads. Never a stack trace, a prompt or a key.
NO_SEARCH = "No web search is configured for the agent."
UNREACHABLE = "The agent could not be reached. Try again."
TIMED_OUT = "The agent ran out of time. Try again."
PARTLY_TIMED_OUT = "The agent could not be reached for some steps and ran out of time on the others. Try again."
STOPPED = "The agent stopped unexpectedly. Try again."

_CENT = Decimal("0.01")


def money(value: float | Decimal | str) -> str:
    """An amount as the workflow app shows it: dollars and cents, no symbol, no commas.

    Raises ValueError for anything that is not a finite amount.
    """
    try:
        amount = Decimal(str(value))
        if not amount.is_finite():
            raise InvalidOperation
        return str(amount.quantize(_CENT, rounding=ROUND_HALF_UP))
    except InvalidOperation:
        # Not a number, not finite, or too large to be given in cents.
        raise ValueError("Not an amount.") from None


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class QuoteItem:
    """One line of the requestor's quote, as the workflow app sent it."""
    description: str
    # Dollars and cents, at least a cent.
    unit_price: Decimal
    quantity: int = 1
    part_number: str | None = None
    manufacturer: str | None = None


@dataclass(frozen=True)
class Quote:
    """A quote from the requestor's own market research, as it was read from the file they uploaded.

    The workflow app keeps the file and sends what was read from it. The
    text is a model's, written from a document a vendor wrote: cleaned and
    cut to length, but untrusted, like an item of step 1.
    """
    items: tuple[QuoteItem, ...]
    # "" when the vendor's name was not read.
    vendor: str = ""
    number: str | None = None
    date: str | None = None
    # The requestor changed the lines in the workflow app after the file was read: they are
    # taken exactly as sent, and no quantity is read from the request's own text instead.
    changed: bool = False
    # The period of performance the quote gives, as YYYY-MM-DD: both, or neither. Never put
    # into a prompt: it is written into the intake, for the forms.
    period_start: str | None = None
    period_end: str | None = None

    def total(self) -> Decimal:
        """The quote's lines added up, to the cent."""
        return sum((item.unit_price * item.quantity for item in self.items), Decimal(0)).quantize(_CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Brief:
    """Everything the agent may know about the purchase.

    Deliberately holds no owner, no reference, no return address and no
    purchase path: what is not here cannot reach a prompt.
    """
    what: str
    why: str
    # Dollars and cents, e.g. "420.00". May be "0.00": the requestor has no figure yet.
    estimated_cost: str
    prohibited_items: tuple[str, ...] = ()
    # (key, label) pairs, as the workflow app sends them.
    extra_approvals: tuple[tuple[str, str], ...] = ()
    # True or False when a person has settled whether this is IT; None when nobody has.
    is_it_purchase: bool | None = None
    # Where the requestor's estimate comes from, when they said: a web address, or a line of
    # text ("GSA Advantage, contract 47QTCA19D00MM"). Never put into a prompt: it is used
    # only after the searches, to enter the requestor's price beside what they found.
    estimate_source: str | None = None
    # The requestor's quote, when they uploaded one. Its items are the purchase's items, with
    # the quote's prices: each is given to the price research as an item typed in step 1 is.
    # The vendor, the number and the date are never put into a prompt as text to read: the
    # vendor's name is given to the research only as a seller whose own prices do not count.
    quote: Quote | None = None


class StepRecord(BaseModel):
    """What one step did. ``outcome`` is ok, no_answer, skipped or error:<exception type>."""
    step: StepName
    started_at: str
    finished_at: str | None = None
    outcome: str | None = None


class Preparation(BaseModel):
    """One intake's preparation: the latest request, its status and its result."""
    intake_id: str
    # The run that may write the result. A newer request replaces it.
    run_id: str
    status: PreparationStatus
    started_at: str
    finished_at: str | None = None
    # The request as received. The service token is a header and never part of it.
    request: dict[str, Any] = Field(default_factory=dict)
    steps: list[StepRecord] = Field(default_factory=list)
    # On failure: a sentence a requestor can read.
    message: str | None = None
    # When ready: the body of GET /service/preparations/{ref} after "status".
    result: dict[str, Any] | None = None
    # Counts writes; set by the store.
    revision: int = 0

    def is_stale(self, timeout_seconds: float, now: datetime | None = None) -> bool:
        """A pending run older than the time limit: its process died and nothing will finish it."""
        if self.status != "pending":
            return False
        try:
            started = datetime.fromisoformat(self.started_at)
        except ValueError:
            # Nothing can be learned from it, so nothing says the run is alive.
            return True
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        now = now or datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return (now - started).total_seconds() > timeout_seconds

    def public_view(self, timeout_seconds: float) -> dict[str, Any]:
        """The GET body. A lost run reads as having run out of time."""
        if self.is_stale(timeout_seconds):
            return {"status": "failed", "message": TIMED_OUT}
        if self.status == "pending":
            return {"status": "pending"}
        if self.status == "failed":
            return {"status": "failed", "message": self.message or STOPPED}
        return {"status": "ready", **(self.result or {})}
