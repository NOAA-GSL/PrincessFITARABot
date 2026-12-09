"""Step 6: why the price is fair and reasonable, written from the evidence only.

The model sees source names, their types, prices, site names and the
outcome sentences of the mandatory-source checks; never an item's text, a
person or the request. If the call fails, or its answer cannot be used, the
same evidence gives a statement built without a model. An answer that states
a dollar amount other than the prices it was given is not used.
"""
import logging
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.llm.base import LLMProvider
from app.models.estimate import EstimateLine
from app.preparation.common import (
    DATA_NOTE,
    NO_ANSWER,
    OK,
    SKIPPED,
    ask_json,
    error_outcome,
    fenced,
    strict_object,
)
from app.preparation.models import money
from app.preparation.vendor import GSA, MANDATORY, PriceRow
from app.research.findings import site_of
from app.text_clean import clean

logger = logging.getLogger(__name__)

FAIR_TASK = "Task: write why a price is fair and reasonable."
MAX_STATEMENT = 1500
MAX_NAME = 120
MAX_SENTENCE = 300
_WHY = {MANDATORY: "it is a mandatory source", GSA: "it is a GSA source"}
_LOWEST = "it is the lowest price found"

_RULES = FAIR_TASK + """

You help a US government office document a small purchase. The marked block
below lists the published prices found for it (each the price of the whole
purchase at that source), which source was chosen, and what the checks of the
mandatory sources showed. Write three to five plain sentences that say how
many sources were found, the range of their prices, which source was chosen
and why, and which mandatory sources were checked and what they showed.

Use only the facts in the block. Do not add prices, sources or claims that are
not there. Write each price exactly as the block gives it. No headings, lists
or markdown.
Reply with JSON only, in exactly this form:
{"statement": "..."}
"""

# A number as an amount is written: "389", "389.00", "1,234.50".
_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_STATED = re.compile(
    rf"(?P<lead>\$|\bUSD)\s*(?P<after>{_NUMBER})|(?<![0-9.,])(?P<before>{_NUMBER})\s*(?:dollars?|USD)\b",
    re.IGNORECASE,
)
# What makes the number before it another amount: more digits ("$3,95.00"), a
# letter ("$395k") or a word of size ("$395 million").
_NOT_THE_AMOUNT = re.compile(
    r"[.,]?[0-9]|[a-z]|\s*(?:hundred|thousand|million|billion|trillion|mm|bn|[kmb])\b", re.IGNORECASE
)


@dataclass(frozen=True)
class EvidenceRow:
    source: str
    type: str
    # More than nothing, and finite.
    price: Decimal
    site: str
    chosen: bool
    # Priced every item.
    complete: bool


@dataclass(frozen=True)
class Evidence:
    rows: tuple[EvidenceRow, ...]
    mandatory_sentences: tuple[str, ...]


def evidence_from(rows: list[PriceRow], lines: list[EstimateLine], mandatory_sentences: list[str]) -> Evidence:
    """What the statement may rest on. A row with no real price for these items is not evidence.

    The text is kept as it will be stored: the fallback is built from it.
    """
    kept = []
    for row in rows:
        price = row.total(lines)
        if not price.is_finite() or price <= 0:
            continue
        kept.append(EvidenceRow(
            clean(row.source, MAX_NAME, normalise=False) or "A source",
            clean(row.type, MAX_NAME, normalise=False),
            price,
            clean(site_of(row.link) or "", MAX_NAME, normalise=False),
            row.chosen is True,
            row.complete(lines),
        ))
    sentences = (clean(sentence, MAX_SENTENCE, normalise=False) for sentence in mandatory_sentences)
    return Evidence(rows=tuple(kept), mandatory_sentences=tuple(s for s in sentences if s))


def build_prompt(evidence: Evidence) -> str:
    lines = []
    for row in evidence.rows:
        text = (f"Source: {clean(row.source, MAX_NAME)}; type: {clean(row.type, MAX_NAME)}; "
                f"price for the purchase: ${money(row.price)}; site: {clean(row.site, MAX_NAME)}")
        if not row.complete:
            text += "; priced only some of the items"
        if row.chosen:
            text += "; chosen"
        lines.append(text)
    lines.extend(f"Mandatory source check: {clean(s, MAX_SENTENCE)}" for s in evidence.mandatory_sentences)
    return _RULES + "\n" + DATA_NOTE + fenced("EVIDENCE", lines)


def parse_reply(text: object) -> str | None:
    """The statement as it is stored: one line, cut to MAX_STATEMENT. None for anything else."""
    data = strict_object(text, frozenset({"statement"}))
    value = data["statement"] if data else None
    if not isinstance(value, str):
        return None
    return clean(value, MAX_STATEMENT, normalise=False) or None


def states_only_given_amounts(text: str, evidence: Evidence) -> bool:
    """Whether every dollar amount in ``text`` is one of the prices in the evidence.

    A "$" that no readable amount follows fails too: what it says cannot be checked.
    """
    given = {Decimal(money(row.price)) for row in evidence.rows}
    # Look-alikes (the fullwidth dollar sign and digits) as the real characters.
    plain = unicodedata.normalize("NFKC", text)
    dollar_signs = 0
    for match in _STATED.finditer(plain):
        dollar_signs += match["lead"] == "$"
        if match["after"] is not None and _NOT_THE_AMOUNT.match(plain, match.end()):
            return False
        try:
            amount = Decimal((match["after"] or match["before"]).replace(",", ""))
        except InvalidOperation:
            return False
        if amount not in given:
            return False
    return dollar_signs == plain.count("$")


def fallback_statement(evidence: Evidence) -> str | None:
    """The statement built from the same evidence without a model. None with no price."""
    if not evidence.rows:
        return None
    priced = [row for row in evidence.rows if row.complete] or list(evidence.rows)
    prices = sorted(row.price for row in priced)
    if len(priced) == 1:
        first = f"One published price was found: {priced[0].source}, ${money(prices[0])}."
    else:
        first = f"{len(priced)} published prices were found, from ${money(prices[0])} to ${money(prices[-1])}."
    chosen = next((row for row in evidence.rows if row.chosen), None)
    if chosen is None:
        second = "No single source priced every item, so no vendor is suggested."
    else:
        second = f"{chosen.source} at ${money(chosen.price)} is suggested because {_WHY.get(chosen.type, _LOWEST)}."
    return " ".join([first, second, *evidence.mandatory_sentences])


async def statement(provider: LLMProvider, evidence: Evidence) -> tuple[str | None, str]:
    """(statement, outcome). Never raises; with no price there is no statement and no call."""
    if not evidence.rows:
        return None, SKIPPED
    try:
        reply = await ask_json(provider, build_prompt(evidence))
    except Exception as e:
        # Type only: the error text could echo the prompt.
        logger.warning("Fair-and-reasonable statement failed: %s", type(e).__name__)
        return fallback_statement(evidence), error_outcome(e)
    text = parse_reply(reply)
    if text is None:
        logger.warning("Fair-and-reasonable reply could not be read (%d characters)", len(reply))
        return fallback_statement(evidence), NO_ANSWER
    if not states_only_given_amounts(text, evidence):
        logger.warning("Fair-and-reasonable reply states an amount it was not given (%d characters)", len(reply))
        return fallback_statement(evidence), NO_ANSWER
    return text, OK
