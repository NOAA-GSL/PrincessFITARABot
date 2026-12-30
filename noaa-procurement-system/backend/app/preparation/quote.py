"""Read a quote the requestor uploaded: the text of the file, then one JSON-only call, no search.

The workflow app sends the file (a PDF, a Word document or an Excel
workbook) and is answered with what was read: the vendor, the quote's
number and date, and its priced lines. Nothing is stored here. The workflow
app keeps the file and sends the reading back with the preparation
(``app.preparation.models.Quote``).

The file is a document someone outside wrote. Its text goes into the marked
block of the prompt, line by line and cleaned, and what the model answers
is cleaned and cut to length before it is given back.
"""
import io
import logging
import math
import zipfile
from dataclasses import dataclass, field
from datetime import date as calendar_day
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.llm.base import LLMProvider
from app.models.estimate import MAX_QUANTITY, MAX_UNIT_PRICE
from app.preparation.common import DATA_NOTE, ask_json, fenced, strict_object
from app.preparation.models import MAX_TEXT_LENGTH, money
from app.text_clean import clean

logger = logging.getLogger(__name__)

QUOTE_TASK = "Task: read a vendor's quote."
# The file types that are read, by the end of the file's name, and what each must begin with.
PDF, WORD, EXCEL = ".pdf", ".docx", ".xlsx"
_STARTS = {PDF: b"%PDF-", WORD: b"PK", EXCEL: b"PK"}
MAX_FILE_BYTES = 10 * 1024 * 1024
# A Word or Excel file is a zip: what it unpacks to is counted before anything is unpacked.
MAX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_PAGES = 30
MAX_SHEETS = 10
# What of the file's text is given to the model: lines, each cut, and characters in all.
MAX_LINE = 400
MAX_LINES = 600
MAX_TEXT = 30_000
# As many lines as the workflow app takes rows.
MAX_ITEMS = 50
MAX_VENDOR = 120
MAX_NUMBER = 100
MAX_DATE = 40
MAX_TITLE = 200
MAX_DESCRIPTION = 200
MAX_IDENTIFIER = 120
_CENT = Decimal("0.01")
_LEAST = Decimal("0.01")

_KEYS = frozenset({"vendor", "quote_number", "quote_date", "valid_until", "period_start", "period_end", "product",
                   "total", "items"})
_ITEM_KEYS = frozenset({"description", "manufacturer", "part_number", "quantity", "unit_price"})
_RULES = QUOTE_TASK + """
You help a US government office prepare a small purchase. The marked block
below is the text of a quote, a price list or a catalog page that the
requestor got during market research. Read from it what is being offered.

Give:
- vendor: the company that issued the quote, or null when the text does not say
- quote_number: the quote's own number or reference, or null
- quote_date: the date the quote was issued, as written, or null
- valid_until: the date the quote expires, as written, or null
- period_start and period_end: the first and the last day of the period of performance the
  quote gives for a service, a subscription, a license term, support or maintenance, each as
  YYYY-MM-DD. Both null when the text gives no such period, or not both of its days. The
  quote's own date and the date it expires are not a period, and neither is a warranty or
  a delivery time. Do not work a day out from a length of time ("12 months") unless the
  text also gives the day it starts
- product: a short plain name for what is being bought, at most 100 characters, without
  the vendor's name and without a price, or null
- total: the quote's total as a number, without shipping or tax when it shows them
  separately, or null when the text gives none
- items: the priced lines, each with
  - description: a short plain description of the item, at most 200 characters
  - manufacturer: the maker, only when the text names one, otherwise null
  - part_number: the model, part or SKU number of the line, only when the text gives one, otherwise null
  - quantity: a whole number, 1 when the text gives none
  - unit_price: the price of one unit in US dollars, as a number

Leave out lines that are not items: subtotals, totals, tax, shipping, discounts.
Do not add items the text does not list. Do not guess a maker, a part number or a price.
Reply with JSON only, no markdown, in exactly this form:
{"vendor": null, "quote_number": null, "quote_date": null, "valid_until": null, "period_start": null,
 "period_end": null, "product": null, "total": null,
 "items": [{"description": "...", "manufacturer": null, "part_number": null, "quantity": 1, "unit_price": 0.00}]}
"""


QUANTITY_TASK = "Task: read how many of each quoted item a purchase request asks for."
_QUANTITY_RULES = QUANTITY_TASK + """
You help a US government office prepare a small purchase. The first marked
block below says, in the requestor's own words, what they want to buy. The
second lists, one per numbered line, the items of a quote they already have,
each with the quantity the quote was written for.

For each numbered line, in order, give the quantity the requestor's own words
ask for of that item: a whole number. Give null when their words give no
quantity for it. Do not take a quantity from the quote, and do not guess one.
Reply with JSON only, no markdown, in exactly this form, with one entry per numbered line:
{"quantities": [null]}
"""


def build_quantity_prompt(what: str, items: list[tuple[str, int]]) -> str:
    """The prompt asking how many of each of the quote's lines (description, quantity quoted) the request asks for."""
    lines = [f"{number}. {clean(description, MAX_DESCRIPTION)} (quoted for {quantity})"
             for number, (description, quantity) in enumerate(items, start=1)]
    # Concatenated, not formatted: the text can contain braces.
    return (_QUANTITY_RULES + "\n" + DATA_NOTE + fenced("REQUEST", [f"What: {clean(what, MAX_TEXT_LENGTH)}"])
            + fenced("QUOTE", lines))


def parse_quantities(text: str, count: int) -> list[int | None] | None:
    """The quantity asked for of each line, None where the request gives none; None when the reply is not usable.

    Not usable: anything but the asked-for JSON with exactly one entry per
    line. An entry that is no quantity (a fraction, nothing, too many) is
    taken as none given: the quote's own quantity then stands for that line.
    """
    data = strict_object(text, frozenset({"quantities"}))
    raw = data["quantities"] if data else None
    if not isinstance(raw, list) or len(raw) != count:
        return None
    return [None if value is None else _quantity(value) for value in raw]


async def asked_quantities(provider: LLMProvider, what: str, items: list[tuple[str, int]]) -> list[int | None] | None:
    """Ask the model how many of each quoted line the request asks for. Never raises: None when it cannot be told."""
    try:
        reply = await ask_json(provider, build_quantity_prompt(what, items))
    except Exception as e:
        # Type only: the error text could echo the prompt.
        logger.warning("Reading the quantities a request asks for failed: %s", type(e).__name__)
        return None
    return parse_quantities(reply, len(items))


class NotAQuoteFile(Exception):
    """The file is of a type that is not read, or is not what its name says."""


class NothingRead(Exception):
    """The file was opened, but no text, or no priced line, could be taken from it."""


def kind_of(filename: object) -> str | None:
    """The type of the file by the end of its name, or None for one that is not read."""
    name = filename.lower() if isinstance(filename, str) else ""
    return next((kind for kind in _STARTS if name.endswith(kind) and len(name) > len(kind)), None)


def _pdf(data: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    lines: list[str] = []
    for page in reader.pages[:MAX_PAGES]:
        lines += (page.extract_text() or "").splitlines()
    return lines


def _unpacks_small(data: bytes) -> bool:
    """Whether the zip says it unpacks to no more than MAX_UNPACKED_BYTES."""
    with zipfile.ZipFile(io.BytesIO(data)) as packed:
        return sum(entry.file_size for entry in packed.infolist()) <= MAX_UNPACKED_BYTES


def _word(data: bytes) -> list[str]:
    from docx import Document

    document = Document(io.BytesIO(data))
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            # A merged cell is given once for each column it spans: said once.
            cells = list(dict.fromkeys(cell.text.strip() for cell in row.cells))
            lines.append(" | ".join(cell for cell in cells if cell))
    return lines


def _excel(data: bytes) -> list[str]:
    from openpyxl import load_workbook

    # Read only, and the values as they were last calculated: no formula is read as text.
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        lines: list[str] = []
        for sheet in workbook.worksheets[:MAX_SHEETS]:
            for row in sheet.iter_rows(values_only=True):
                cells = [str(value).strip() for value in row if value is not None]
                lines.append(" | ".join(cell for cell in cells if cell))
                if len(lines) > MAX_LINES * 4:
                    return lines
        return lines
    finally:
        workbook.close()


_READERS = {PDF: _pdf, WORD: _word, EXCEL: _excel}


def lines_of(filename: str, data: bytes) -> list[str]:
    """The file's text as cleaned lines, at most MAX_LINES of them and MAX_TEXT characters. Blocking.

    Raises NotAQuoteFile for a type that is not read and for a file that
    does not begin as its type does, and NothingRead for one that cannot
    be opened or holds no text (a scan is a picture of text).
    """
    kind = kind_of(filename)
    if kind is None or not data.startswith(_STARTS[kind]):
        raise NotAQuoteFile
    try:
        if kind != PDF and not _unpacks_small(data):
            raise NothingRead
        raw = _READERS[kind](data)
    except NothingRead:
        raise
    except Exception as e:
        # Type only: a reader's error can quote the file.
        logger.warning("A quote file could not be opened: %s", type(e).__name__)
        raise NothingRead from None
    lines: list[str] = []
    room = MAX_TEXT
    for line in raw:
        text = clean(line, MAX_LINE)
        if not text:
            continue
        if len(lines) == MAX_LINES or len(text) > room:
            break
        lines.append(text)
        room -= len(text)
    if not lines:
        raise NothingRead
    return lines


def build_prompt(lines: list[str]) -> str:
    # Concatenated, not formatted: the text can contain braces.
    return _RULES + "\n" + DATA_NOTE + fenced("QUOTE", lines)


@dataclass
class Reading:
    """What was read from a quote, as the workflow app is answered."""
    items: list[dict[str, Any]] = field(default_factory=list)
    vendor: str = ""
    number: str = ""
    date: str = ""
    valid_until: str = ""
    title: str = ""
    total: str = ""
    # The period of performance the quote gives, as YYYY-MM-DD: both, or neither.
    period_start: str = ""
    period_end: str = ""

    def answer(self) -> dict[str, Any]:
        return {"vendor": self.vendor, "number": self.number, "date": self.date, "valid_until": self.valid_until,
                "period_start": self.period_start, "period_end": self.period_end,
                "total": self.total, "title": self.title, "items": self.items}


def a_day(value: object) -> str | None:
    """A day written as YYYY-MM-DD, as it is kept; None for anything else, a day that does not exist included."""
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return calendar_day.fromisoformat(value).isoformat()
    except ValueError:
        return None


def a_period(start: object, end: object) -> tuple[str, str] | None:
    """A period of performance: two days, the second not before the first. None for anything else."""
    first, last = a_day(start), a_day(end)
    return (first, last) if first and last and first <= last else None


def _text(value: object, limit: int) -> str:
    return clean(value, limit, normalise=False) if isinstance(value, str) else ""


def _amount(value: object) -> Decimal | None:
    """A price a model gave as a number, to the cent; None for what is no price of at least a cent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    return amount if _LEAST <= amount <= MAX_UNIT_PRICE else None


def _quantity(value: object) -> int | None:
    """A whole number of units: 1 when none was given, None for what is no quantity."""
    if value is None:
        return 1
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_QUANTITY:
        return None
    return value


def parse_reply(text: str) -> Reading | None:
    """What the reply says of the quote, or None when it is not the asked-for JSON or names no priced line.

    A line without a description, a usable price or a usable quantity is
    left out: the others are still the quote's lines. The total is the
    quote's own when it gave one, else the lines added up.
    """
    data = strict_object(text, _KEYS)
    raw = data["items"] if data else None
    if data is None or not isinstance(raw, list):
        return None
    reading = Reading(vendor=_text(data["vendor"], MAX_VENDOR), number=_text(data["quote_number"], MAX_NUMBER),
                      date=_text(data["quote_date"], MAX_DATE), valid_until=_text(data["valid_until"], MAX_DATE),
                      title=_text(data["product"], MAX_TITLE))
    period = a_period(data["period_start"], data["period_end"])
    if period:
        reading.period_start, reading.period_end = period
    added = Decimal(0)
    for entry in raw:
        if not isinstance(entry, dict) or not set(entry) <= _ITEM_KEYS:
            continue
        description = _text(entry.get("description"), MAX_DESCRIPTION)
        unit, quantity = _amount(entry.get("unit_price")), _quantity(entry.get("quantity"))
        if not description or unit is None or quantity is None:
            continue
        reading.items.append({
            "description": description, "part_number": _text(entry.get("part_number"), MAX_IDENTIFIER),
            "manufacturer": _text(entry.get("manufacturer"), MAX_IDENTIFIER), "quantity": quantity,
            "unit_price": money(unit),
        })
        added += unit * quantity
        if len(reading.items) == MAX_ITEMS:
            break
    if not reading.items:
        return None
    total = _amount(data["total"])
    reading.total = money(total if total is not None else added)
    return reading


async def read(provider: LLMProvider, lines: list[str]) -> Reading:
    """Ask the model what the quote says. Raises NothingRead when its answer cannot be used.

    Whatever the provider raises (and TimeoutError) is passed on: the
    caller says that the agent could not be reached.
    """
    reply = await ask_json(provider, build_prompt(lines))
    reading = parse_reply(reply)
    if reading is None:
        # Length only: the reply can repeat the quote.
        logger.warning("The reading of a quote could not be used (%d characters)", len(reply))
        raise NothingRead
    return reading
