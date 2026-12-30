"""Step 6: why the price is fair and reasonable, every sentence of it written here from the evidence.

No model is asked. The statement goes into a purchase file, and a model's
prose could not be held to the evidence: it named another vendor as chosen,
turned "could not be checked" into "does not list", and stated counts and
percentages nobody gave it. So the count of sources, the range of their
prices, which source is suggested and why are written by this module from
the price rows, and the outcome sentences of the mandatory-source checks
(step 4) are appended word for word.

A source is said to be suggested "because it is a mandatory source" only
when that check itself priced every item on it. The sentences given must be
those of the same check as the findings the rows were built from: then that
reason never stands beside a sentence saying the check found no price.

Only sources that have a website and priced every item are counted and
compared, and every count and reason says "with a website". A source that
priced some of the items, or has no website, is said apart and never
compared; when one with no website priced every item for less than the
suggested vendor, that is said. A reason for the suggestion is given only
when the evidence bears it. When the sources compared are far apart and no
vendor is suggested among them, that is given as the reason.

A row can show a price on a mandatory source's own site that the check of
that source did not find: the price research found it. The statement then
says where that price came from and that the site is not treated as a
mandatory source, so that the row does not stand unexplained beside the
check's sentence that no price was found.
"""
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from app.models.estimate import EstimateLine
from app.preparation.common import NO_ANSWER, OK, SKIPPED
from app.preparation.mandatory import RULES, RULES_BY_KEY, MandatoryRule, is_source_site
from app.preparation.models import MAX_TEXT_LENGTH, money
from app.preparation.vendor import (
    GSA,
    MANDATORY,
    MAX_NAME,
    PriceRow,
    disagreement_note,
    disagreements,
    far_apart,
)
from app.text_clean import clean

logger = logging.getLogger(__name__)

# The most the workflow app takes in one answer. A statement is never cut to
# fit: one that is too long names fewer sources, and failing that is not given.
MAX_STATEMENT = MAX_TEXT_LENGTH
# How many sources a list in the statement names before it counts the rest.
MAX_LISTED_PARTIAL = 5
MAX_LISTED_NO_WEBSITE = 3


@dataclass(frozen=True)
class EvidenceRow:
    # How the source is shown (app.preparation.vendor.shown_as).
    source: str
    type: str
    # What the items it priced cost there. More than nothing, and finite.
    price: Decimal
    # "" for a source without a website.
    site: str
    chosen: bool
    items_priced: int
    items_in_all: int
    # The mandatory-source rule whose check found a price here, if one did.
    rule_key: str | None = None
    # How many of the items that check itself priced here.
    check_priced: int = 0
    # How many of the items are priced here by a product the research chose to fit a
    # description that gives no manufacturer or part number (PriceRow.fitted).
    fitted: int = 0

    @property
    def by_check(self) -> bool:
        """The mandatory-source check itself priced every item here."""
        return self.rule_key in RULES_BY_KEY and self.check_priced == self.items_in_all

    @property
    def complete(self) -> bool:
        """Priced every item."""
        return self.items_priced == self.items_in_all


@dataclass(frozen=True)
class Evidence:
    rows: tuple[EvidenceRow, ...]
    mandatory_sentences: tuple[str, ...]
    # How many items the purchase has.
    items: int = 1
    # Two prices for one item at one source: (site, the price used, the other).
    disagreements: tuple[tuple[str, Decimal, Decimal], ...] = ()
    # Mandatory-source rule key -> how many of the items its check came back
    # for (app.preparation.mandatory.MandatoryResult.answered). A rule that
    # is not here was not checked for this purchase.
    answered: Mapping[str, int] = field(default_factory=dict)
    # Mandatory-source rule key -> how many of those replies settled nothing
    # (app.preparation.mandatory.MandatoryResult.unclear). A rule that is
    # not here is taken to have had none.
    unclear: Mapping[str, int] = field(default_factory=dict)


def evidence_from(rows: list[PriceRow], lines: list[EstimateLine], mandatory_sentences: list[str],
                  answered: Mapping[str, int] | None = None, unclear: Mapping[str, int] | None = None) -> Evidence:
    """What the statement rests on. A row with no real price for these items is not evidence.

    Call it after app.preparation.vendor.choose, with the same ``lines``.
    The sentences are kept whole: they are step 4's, or the runner's own for
    a check that did not run, and the statement gives them word for word.
    ``answered`` is that same check's (MandatoryResult.answered): which
    mandatory sources were checked, and for how many items the check came
    back. Without it no source is taken to have been checked. ``unclear``
    is that same check's too (MandatoryResult.unclear): for how many items
    the reply that came back settled nothing. Give it: without it every
    reply that came back is taken to have settled something, and the
    statement can say the check "did not find" a price beside the check's
    own sentence that the source could not be confirmed either way.
    """
    def counts(given: Mapping[str, int] | None) -> dict[str, int]:
        return {key: count for key, count in (given or {}).items()
                if key in RULES_BY_KEY and isinstance(count, int) and not isinstance(count, bool)}

    kept = []
    for row in rows:
        price = row.total(lines)
        if not price.is_finite() or price <= 0:
            continue
        site = clean(row.site or "", MAX_NAME, normalise=False)
        kept.append(EvidenceRow(
            clean(row.source, MAX_NAME, normalise=False) or "A source",
            clean(row.type, MAX_NAME, normalise=False),
            price,
            site,
            # A mark on a source that cannot be suggested (no website, or
            # not every item priced) is not evidence of a suggestion.
            row.chosen is True and bool(site) and row.complete(lines),
            row.priced(lines),
            len(lines),
            row.rule_key,
            row.check_priced(lines),
            row.fitted(lines),
        ))
    sentences = (clean(sentence, MAX_STATEMENT, normalise=False) for sentence in mandatory_sentences)
    return Evidence(
        rows=tuple(kept),
        mandatory_sentences=tuple(s for s in sentences if s),
        items=len(lines),
        disagreements=tuple(disagreements(rows)),
        answered=counts(answered),
        unclear=counts(unclear),
    )


def _dollars(amount: Decimal) -> str:
    return "$" + money(amount)


def _listed(rows: list[EvidenceRow], most: int) -> str:
    """Sources with their prices, the first ``most`` of them, and how many more there are."""
    said = []
    for row in rows[:most]:
        part = "" if row.complete else f" for {row.items_priced} of the {row.items_in_all} items"
        said.append(f"{row.source}, {_dollars(row.price)}{part}")
    if len(rows) > most:
        said.append(f"and {len(rows) - most} more")
    return "; ".join(said)


def _type_reason(row: EvidenceRow) -> str | None:
    """Why a source comes before others, as far as the evidence says.

    A mandatory source's reason is given only when the mandatory-source
    check itself priced every item on it: the row's type alone, or a price
    the research found on the same site, is not that.
    """
    rule = RULES_BY_KEY.get(row.rule_key or "")
    if rule is not None and row.by_check and rule.said != rule.name:
        # The check looked at a site ("GSA Advantage") that sells more than
        # the rule ("GSA OS4") covers: only what was seen is said.
        return (f"its price was found on {rule.said} when the mandatory source {rule.name} was checked; "
                f"whether the listing is sold under {rule.name} was not checked")
    if row.type == GSA:
        return "it is a GSA source"
    if row.type == MANDATORY and row.by_check:
        return "it is a mandatory source"
    return None


def _part_checked(row: EvidenceRow) -> str | None:
    """For a source the mandatory-source check priced only some items of, with other prices beside: what came from where."""
    rule = RULES_BY_KEY.get(row.rule_key or "")
    rest = row.items_priced - row.check_priced
    if rule is None or not 0 < row.check_priced < row.items_in_all or rest <= 0:
        return None
    if rule.said == rule.name:
        when = "when it was checked as a mandatory source"
    else:
        when = f"when the mandatory source {rule.name} was checked"
    return (f"{rule.said} was found with a price for {row.check_priced} of the {row.items_in_all} items {when}; "
            f"the other {'price' if rest == 1 else 'prices'} on {row.site} came from the price research.")



def _own_rule(site: str) -> MandatoryRule | None:
    """The mandatory-source rule whose own site ``site`` is, if any."""
    return next((rule for rule in RULES if is_source_site(rule, site)), None)


def _research_only(evidence: Evidence) -> list[tuple[EvidenceRow, MandatoryRule]]:
    """The rows on a checked mandatory source's own site that hold no price of its check: all are the research's.

    Only for a source that was checked for this purchase: of one that was
    not (a rule that did not apply, or could not be decided), there is no
    check to speak of.
    """
    found = []
    for row in evidence.rows:
        rule = _own_rule(row.site) if row.site else None
        if rule is not None and rule.key in evidence.answered and row.check_priced == 0:
            found.append((row, rule))
    return found


def _not_mandatory(row: EvidenceRow, rule: MandatoryRule, evidence: Evidence) -> str:
    """For a row of _research_only: where its prices came from, and that its site is not treated as a mandatory source.

    The check "did not find" them only when every search of it found a
    price or was a counted nothing-found. When a search of it failed or did
    not finish, or a reply settled nothing, all that is known is that it
    "did not confirm" them: so "did not find" never stands beside the
    check's own "could not be confirmed either way".
    """
    if row.items_in_all == 1:
        what = "a price"
    elif row.complete:
        what = "prices for every item"
    elif row.items_priced == 1:
        what = f"a price for 1 of the {row.items_in_all} items"
    else:
        what = f"prices for {row.items_priced} of the {row.items_in_all} items"
    them = "it" if row.items_priced == 1 else "them"
    settled = evidence.answered[rule.key] >= row.items_in_all and not evidence.unclear.get(rule.key, 0)
    find = "find" if settled else "confirm"
    mine = [other for other in evidence.rows if other.rule_key == rule.key and other.check_priced]
    # The check found a price for the source on another of its hosts: here it found none.
    there = " there" if mine else ""
    if rule.said == rule.name:
        check = f"the mandatory-source check of {rule.said}"
    else:
        check = f"the check of {rule.said} for the mandatory source {rule.name}"
    said = (f"The price research found {what} on {row.site}; {check} did not {find} {them}{there}, "
            f"so {row.site} is not treated as a mandatory source here.")
    # Nobody is sent to check a source whose check priced every item.
    return said if any(other.by_check for other in mine) else f"{said} Check {rule.said} directly."


def _reconciled(evidence: Evidence, named: bool) -> list[str]:
    """What is said of the prices the research found on the sites of mandatory sources. See the module's text."""
    parts = [part for row in evidence.rows if (part := _part_checked(row))]
    unconfirmed = _research_only(evidence)
    if named:
        parts += [_not_mandatory(row, rule, evidence) for row, rule in unconfirmed]
    elif len(unconfirmed) == 1:
        parts.append("The price research found a price on one site of a mandatory source that the "
                     "mandatory-source check did not confirm; it is not treated as a mandatory source here.")
    elif unconfirmed:
        parts.append(f"The price research found prices on {len(unconfirmed)} sites of mandatory sources that the "
                     "mandatory-source check did not confirm; they are not treated as mandatory sources here.")
    return parts


def _whole_elsewhere(no_website: list[EvidenceRow]) -> str:
    """With no source with a website pricing every item: whether a price for the whole purchase was found at all."""
    whole = sorted(row.price for row in no_website if row.complete)
    if not whole:
        return "No price for the whole purchase was found."
    if len(whole) == 1:
        return (f"A price for the whole purchase, {_dollars(whole[0])}, came only from a source with no website; "
                "check it.")
    if whole[0] == whole[-1]:
        amounts = f"each {_dollars(whole[0])}"
    else:
        amounts = f"from {_dollars(whole[0])} to {_dollars(whole[-1])}"
    return f"Prices for the whole purchase, {amounts}, came only from sources with no website; check them."


def _suggestion(compared: list[EvidenceRow], every: str) -> str:
    """The sentences about the suggested vendor, among the sources that were compared.

    Those are the sources with a website that priced every item, and each
    reason says so: a source with no website may have priced everything too.
    """
    chosen = next((row for row in compared if row.chosen), None)
    if chosen is None:
        prices = [row.price for row in compared]
        if len(prices) > 1 and far_apart(min(prices), max(prices)):
            return ("No vendor is suggested: these prices are too far apart to be taken as prices for the same "
                    "thing, and each source should be checked.")
        return "No vendor is suggested."
    reason = _type_reason(chosen)
    if len(compared) == 1:
        only = f"{chosen.source} is suggested because it is the only source with a website that priced {every}"
        said = f"{only}, and {reason}." if reason else only + "."
    else:
        lowest = [row for row in compared if row.price == min(other.price for other in compared)]
        if reason is None and lowest == [chosen]:
            reason = f"it is the lowest price among the sources with a website that priced {every}"
        elif reason is None and lowest[0] is chosen:
            reason = f"no source with a website that priced {every} was lower; it was listed first"
        suggested = f"{chosen.source} at {_dollars(chosen.price)} is suggested"
        said = f"{suggested} because {reason}." if reason else suggested + "."
    return said


def _lower_elsewhere(compared: list[EvidenceRow], no_website: list[EvidenceRow]) -> str | None:
    """Said when a source with no website priced every item for less than the suggested vendor."""
    chosen = next((row for row in compared if row.chosen), None)
    lower = [row.price for row in no_website if row.complete and chosen is not None and row.price < chosen.price]
    if not lower:
        return None
    return f"A lower price, {_dollars(min(lower))}, came from a source with no website; check it."


def _fitted(evidence: Evidence, named: bool) -> str | None:
    """What is said of prices that are of products the research chose to fit a description, or None.

    Such a price is not known to be the item's: the statement says so
    beside the count of sources and the suggestion, which count it.
    """
    rows = [row for row in evidence.rows if row.fitted]
    if not rows:
        return None
    why = "which gives no manufacturer or part number"
    if len(rows) == 1 and evidence.items == 1:
        where = f"The price at {rows[0].source}" if named else "One price"
        return (f"{where} is of a product the price research chose to fit the item's description, {why}; "
                "check that it is the item wanted.")
    count = sum(row.fitted for row in rows)
    at = "one source" if len(rows) == 1 else f"{len(rows)} sources"
    return (f"{count} of the prices, at {at}, are of products the price research chose to fit a description "
            f"{why}; they may be of different products, and each should be checked against the item wanted.")


def write(evidence: Evidence, *, named: bool = True) -> str | None:
    """The statement, or None with no price. Not limited in length: see ``statement``.

    ``named=False`` counts the sources that were not compared, the places
    where prices disagree and the sites of mandatory sources the research
    alone priced, instead of naming them.
    """
    if not evidence.rows:
        return None
    every = "the item" if evidence.items == 1 else "every item"
    compared = [row for row in evidence.rows if row.site and row.complete]
    partial = [row for row in evidence.rows if row.site and not row.complete]
    no_website = [row for row in evidence.rows if not row.site]
    parts: list[str] = []
    if len(compared) > 1:
        prices = sorted(row.price for row in compared)
        if prices[0] == prices[-1]:
            parts.append(f"{len(compared)} sources with a website priced {every}, each at {_dollars(prices[0])}.")
        else:
            parts.append(f"{len(compared)} sources with a website priced {every}, "
                         f"from {_dollars(prices[0])} to {_dollars(prices[-1])}.")
    elif compared:
        parts.append(
            f"One source with a website priced {every}: {compared[0].source}, {_dollars(compared[0].price)}.")
    elif partial:
        parts.append("No single source with a website priced every item, so no vendor is suggested.")
        parts.append(_whole_elsewhere(no_website))
        one = len(partial) == 1
        if named:
            found = "A price was found for part of it" if one else "Prices were found for part of it"
            parts.append(f"{found}: {_listed(partial, MAX_LISTED_PARTIAL)}.")
        elif one:
            parts.append("A price for part of it was found at one source.")
        else:
            parts.append(f"Prices for part of it were found at {len(partial)} sources.")
        if not one:
            parts.append("These amounts may cover different items and were not compared with one another.")
    else:
        parts.append("No source with a website gave a price, so no vendor is suggested.")
    if compared and partial:
        if len(partial) == 1:
            parts.append("One other source priced only some of the items and was not compared.")
        else:
            parts.append(f"{len(partial)} other sources priced only some of the items and were not compared.")
    if no_website:
        if len(no_website) == 1:
            apart = "One price came from a source with no website and was not compared"
        else:
            apart = f"{len(no_website)} prices came from sources with no website and were not compared"
        parts.append(f"{apart}: {_listed(no_website, MAX_LISTED_NO_WEBSITE)}." if named else apart + ".")
    if compared:
        parts.append(_suggestion(compared, every))
        # Next to the suggestion: it is the suggested vendor's price that it is lower than.
        lower = _lower_elsewhere(compared, no_website)
        if lower:
            parts.append(lower)
    fitted = _fitted(evidence, named)
    if fitted:
        parts.append(fitted)
    parts.extend(_reconciled(evidence, named))
    disagreement = disagreement_note(list(evidence.disagreements), named=named)
    if disagreement:
        parts.append(disagreement)
    return " ".join([*parts, *evidence.mandatory_sentences])


async def statement(provider: object, evidence: Evidence) -> tuple[str | None, str]:
    """(statement, outcome). Never raises, never waits, and asks no model: ``provider`` is not used.

    (text, "ok"): the statement. (None, "skipped"): no price, so nothing to
    state. (None, "no_answer"): there are prices, but the statement would
    not fit the field even with its sources counted instead of named; it is
    not cut, and the requestor writes it from the price sources.
    """
    if not evidence.rows:
        return None, SKIPPED
    for named in (True, False):
        text = write(evidence, named=named)
        if text is not None and len(text) <= MAX_STATEMENT:
            return text, OK
    # Lengths only: the sentences are not this module's.
    logger.warning(
        "Fair-and-reasonable statement not given: too long for the field (%d rows, %d characters of "
        "mandatory-source sentences)",
        len(evidence.rows), sum(len(s) for s in evidence.mandatory_sentences),
    )
    return None, NO_ANSWER
