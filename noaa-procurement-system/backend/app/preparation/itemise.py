"""Step 1: split what the requestor typed into items. One JSON-only call, no search."""
import logging
from dataclasses import dataclass

from app.llm.base import LLMProvider
from app.models.estimate import MAX_QUANTITY
from app.preparation.common import (
    DATA_NOTE,
    NO_ANSWER,
    OK,
    ask_json,
    error_outcome,
    fenced,
    strict_object,
)
from app.preparation.models import MAX_TEXT_LENGTH
from app.text_clean import clean

logger = logging.getLogger(__name__)

ITEMISE_TASK = "Task: split a purchase request into the items it names."
MAX_DESCRIPTION = 200
MAX_IDENTIFIER = 120
# The fallback item is the request itself; research reads at most this much of it.
MAX_FALLBACK = 500
_ITEM_KEYS = frozenset({"description", "manufacturer", "part_number", "quantity"})

_RULES = ITEMISE_TASK + """

You help a US government office prepare a small purchase. The marked block
below says, in the requestor's own words, what they want to buy. List the
separate items it names.

For each item give:
- description: a short plain description of the item, at most 200 characters
- manufacturer: the maker, only when the text names one, otherwise null
- part_number: the model or part number, only when the text gives one, otherwise null
- quantity: a whole number, only when the text gives one, otherwise 1

Do not add items the text does not name. Do not guess a maker or a part number.
Reply with JSON only, no markdown, in exactly this form:
{"items": [{"description": "...", "manufacturer": null, "part_number": null, "quantity": 1}]}
"""


@dataclass(frozen=True)
class DraftItem:
    """An item as step 1 found it, before any price.

    The text is the model's, written from what a person typed: cleaned and
    cut to length, but untrusted. Whatever shows it must escape it. It is
    kept as written (a one-half sign stays one), so whatever puts it in a
    prompt cleans it again, as app.research.prompt does.
    """
    description: str
    manufacturer: str | None = None
    part_number: str | None = None
    quantity: int = 1


@dataclass
class ItemiseResult:
    items: list[DraftItem]
    outcome: str
    # How many items the answer named before the cut to the setting's limit.
    named: int


def build_prompt(what: str) -> str:
    # Concatenated, not formatted: the request can contain braces.
    return _RULES + "\n" + DATA_NOTE + fenced("REQUEST", [f"What: {clean(what, MAX_TEXT_LENGTH)}"])


def _optional_text(value: object, limit: int) -> tuple[bool, str | None]:
    """(acceptable, cleaned value) for a string-or-null field."""
    if value is None:
        return True, None
    if not isinstance(value, str):
        return False, None
    return True, clean(value, limit, normalise=False) or None


def parse_reply(text: str) -> list[DraftItem] | None:
    """The items in a reply, or None when the reply is not exactly the asked-for JSON."""
    data = strict_object(text, frozenset({"items"}))
    raw = data["items"] if data else None
    if not isinstance(raw, list) or not raw:
        return None
    items: list[DraftItem] = []
    for entry in raw:
        if not isinstance(entry, dict) or not set(entry) <= _ITEM_KEYS or "description" not in entry:
            return None
        description = entry["description"]
        # Stored, so not normalised.
        description = clean(description, MAX_DESCRIPTION, normalise=False) if isinstance(description, str) else ""
        if not description:
            return None
        manufacturer_ok, manufacturer = _optional_text(entry.get("manufacturer"), MAX_IDENTIFIER)
        part_ok, part_number = _optional_text(entry.get("part_number"), MAX_IDENTIFIER)
        # null means the text gave no quantity, the same as leaving the key out.
        quantity = entry.get("quantity")
        if quantity is None:
            quantity = 1
        if not (manufacturer_ok and part_ok):
            return None
        if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= MAX_QUANTITY:
            return None
        items.append(DraftItem(description, manufacturer, part_number, quantity))
    return items


def fallback(what: str) -> list[DraftItem]:
    """With no usable answer: one item, the text itself, quantity 1."""
    return [DraftItem(description=clean(what, MAX_FALLBACK, normalise=False) or "Item")]


async def itemise(provider: LLMProvider, what: str, max_items: int) -> ItemiseResult:
    """Ask the model for the items. Never raises: a failure falls back to the text itself."""
    try:
        reply = await ask_json(provider, build_prompt(what))
    except Exception as e:
        # Type only: the error text could echo the prompt.
        logger.warning("Itemising the request failed: %s", type(e).__name__)
        return ItemiseResult(fallback(what), error_outcome(e), 1)
    items = parse_reply(reply)
    if items is None:
        # Length only: the reply can echo the request.
        logger.warning("Itemise reply could not be read (%d characters)", len(reply))
        return ItemiseResult(fallback(what), NO_ANSWER, 1)
    return ItemiseResult(items[:max(1, max_items)], OK, len(items))
