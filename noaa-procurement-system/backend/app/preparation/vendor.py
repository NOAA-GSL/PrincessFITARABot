"""Step 5 and the answer rows: price sources, the suggested vendor, the third-party flag.

No model is involved. A row is one source for the whole purchase: its price
is what the items it priced would cost there, unit price times quantity. A
vendor is suggested only among sources that priced every item: a mandatory
source first, then GSA, then the lowest price; ties go to the lower price,
then to the source listed first.

Names and addresses here were written by a model or found on the web. A name
is cleaned before it is kept, an address is kept only when it is a plain http
or https one, and a price only when it is a finite amount of at least a cent.
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from app.models.estimate import MAX_UNIT_PRICE, EstimateLine, SourceType
from app.preparation.common import clean
from app.preparation.mandatory import MAX_REFERENCE_LENGTH, MIN_UNIT_PRICE, MandatoryFinding
from app.preparation.models import MAX_TEXT_LENGTH, money
from app.research.findings import site_of

# The workflow app's four source types.
GSA = "GSA"
MANDATORY = "Mandatory source"
PRIOR_PURCHASE = "Prior purchase"
OPEN_MARKET = "Open market"
_TIER = {MANDATORY: 0, GSA: 1}
_OTHER_TIER = 2

MAX_NAME = 120
_LEAST = Decimal(str(MIN_UNIT_PRICE))

# Marketplaces and payment processors: the site is not the seller. Matched by
# the site and its subdomains only, never by a part of a name.
THIRD_PARTY_SITES = {
    "amazon.com": "Amazon Marketplace",
    "paypal.com": "PayPal",
    "squareup.com": "Square",
    "square.site": "Square",
    "groupon.com": "Groupon",
}


def type_label(source_type: SourceType) -> str:
    if source_type == SourceType.GSA_ADVANTAGE:
        return GSA
    if source_type == SourceType.PRIOR_PURCHASE:
        return PRIOR_PURCHASE
    return OPEN_MARKET


def _amount(value: object) -> Decimal | None:
    """A unit price as an exact amount, or None when it is not a finite one of at least a cent."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if not amount.is_finite() or not _LEAST <= amount <= MAX_UNIT_PRICE:
        return None
    return amount


def _site(link: object) -> str | None:
    """The site of a plain web address; "amazon.com." is amazon.com."""
    site = (site_of(link) or "").rstrip(".")
    if not isinstance(link, str) or "." not in site:
        return None
    try:
        # Reading the port is what refuses one that is not a number.
        urlsplit(link).port
    except ValueError:
        return None
    return site


def _front_page(site: str) -> str | None:
    front = f"https://{site}/"
    # A host name that cleaning would change is not one to keep.
    return front if clean(front, MAX_REFERENCE_LENGTH, normalise=False) == front else None


def web_link(value: object) -> str:
    """``value`` when it is a plain http or https address fit to store, else its site's front page, else ""."""
    site = _site(value)
    if not isinstance(value, str) or site is None:
        return ""
    if clean(value, MAX_REFERENCE_LENGTH, normalise=False) == value:
        return value
    return _front_page(site) or ""


def _name(value: object, link: str) -> str:
    """A source's name as kept: cleaned, and never empty."""
    return clean(value, MAX_NAME, normalise=False) or _site(link) or "Source"


@dataclass
class PriceRow:
    key: str
    source: str
    type: str
    # A plain http or https address, or "".
    link: str
    # Line id -> unit price at this source.
    unit_prices: dict[str, float] = field(default_factory=dict)
    chosen: bool = False

    def total(self, lines: list[EstimateLine]) -> Decimal:
        """What the items this source priced would cost there."""
        total = Decimal(0)
        for line in lines:
            price = _amount(self.unit_prices.get(line.id))
            if price is not None:
                total += price * line.quantity
        return total

    def complete(self, lines: list[EstimateLine]) -> bool:
        """Whether this source gave a price for every item."""
        return bool(lines) and all(_amount(self.unit_prices.get(line.id)) is not None for line in lines)


def build_rows(lines: list[EstimateLine], findings: list[MandatoryFinding]) -> list[PriceRow]:
    """The research's sources, one row per site, then one row per mandatory source.

    A price that is not a finite amount of at least a cent is no row.
    """
    rows: dict[str, PriceRow] = {}
    for line in lines:
        for source in line.sources:
            if _amount(source.unit_price) is None:
                continue
            link = web_link(source.reference)
            site = _site(link)
            # A reference that is no web address (a document) is a source of its own.
            key = "site:" + site if site else "reference:" + str(source.reference)
            row = rows.setdefault(
                key, PriceRow(key, _name(source.name, link), type_label(source.source_type), link))
            row.unit_prices.setdefault(line.id, source.unit_price)
    known = {line.id for line in lines}
    for finding in findings:
        if finding.line_id not in known or _amount(finding.unit_price) is None:
            continue
        key = "mandatory:" + finding.rule_key
        link = web_link(finding.reference)
        row = rows.setdefault(key, PriceRow(key, _name(finding.source, link), MANDATORY, link))
        row.unit_prices.setdefault(finding.line_id, finding.unit_price)
    return list(rows.values())


def choose(rows: list[PriceRow], lines: list[EstimateLine]) -> PriceRow | None:
    """Mark and return the suggested vendor, or None when no source priced every item."""
    for row in rows:
        row.chosen = False
    candidates = [(index, row) for index, row in enumerate(rows) if row.complete(lines)]
    if not candidates:
        return None
    _, best = min(
        candidates,
        key=lambda pair: (_TIER.get(pair[1].type, _OTHER_TIER), pair[1].total(lines), pair[0]),
    )
    best.chosen = True
    return best


def answer_row(row: PriceRow, lines: list[EstimateLine]) -> dict[str, str]:
    """A row of the workflow app's ``price_sources``."""
    return {"source": row.source, "type": row.type, "price": money(row.total(lines)),
            "link": row.link, "chosen": "Yes" if row.chosen else ""}


def website(link: object) -> str | None:
    """The front page of the site a link is on, or None."""
    site = _site(link)
    return _front_page(site) if site else None


def third_party(link: object) -> str | None:
    """The marketplace or payment processor a link is on, or None."""
    site = _site(link)
    if site is None:
        return None
    for domain, name in THIRD_PARTY_SITES.items():
        if site == domain or site.endswith("." + domain):
            return name
    return None


def item_answer(line: EstimateLine) -> dict[str, str]:
    """A row of the workflow app's ``items``: the estimate's unit price, the cheapest source's page."""
    try:
        unit = _amount(line.resolve_unit_price())
    except (ArithmeticError, TypeError, ValueError):
        # A stored price the estimate's own arithmetic cannot take: no unit price is given.
        unit = None
    priced = [(price, source) for source in line.sources if (price := _amount(source.unit_price)) is not None]
    # The first of the lowest: min keeps the earliest on a tie.
    cheapest = min(priced, key=lambda pair: pair[0])[1] if priced else None
    return {
        "description": clean(line.description, MAX_TEXT_LENGTH, normalise=False),
        "part_number": clean(line.part_number, MAX_NAME, normalise=False),
        "quantity": str(line.quantity),
        "unit_price": money(unit) if unit is not None else "",
        "link": web_link(cheapest.reference) if cheapest else "",
    }


def cited_sources(lines: list[EstimateLine], findings: list[MandatoryFinding]) -> list[dict[str, str]]:
    """Every web page a price came from, once, in the order found."""
    pairs = [(s.name, s.reference) for line in lines for s in line.sources if _amount(s.unit_price) is not None]
    pairs += [(f.source, f.reference) for f in findings if _amount(f.unit_price) is not None]
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for title, reference in pairs:
        url = web_link(reference)
        if url and url not in seen:
            seen.add(url)
            out.append({"title": _name(title, url), "url": url})
    return out
