"""Step 5 and the answer rows: price sources, the suggested vendor, the third-party flag.

No model is involved. A row is one source for the whole purchase: its price
is what the items it priced would cost there, unit price times quantity. A
vendor is suggested only among sources that have a website and priced every
item: a mandatory source first, then GSA, then the lowest price; ties go to
the lower price, then to the source listed first. When those sources are too
far apart to be pricing the same thing (``apart``), none is suggested for
being the lowest: only a mandatory source or a GSA one, which is suggested
for what it is. A source is a mandatory
one here only when the mandatory-source check (step 4) itself priced every
item on it: then its price, its link and the reason given for it are all
that check's. A price the research found on a mandatory source's site does
not make it one.

Names and addresses here were written by a model or found on the web. An
address is kept only when it is a plain http or https one, and a price only
when it is a finite amount of at least a cent. A source is shown by its
site, which is what the search vouched for; the name a model gave it is
shown beside the site only when the label the site is registered under is
that name, and never with punctuation that could end a sentence. That is
how a source is displayed; it does not establish who the vendor is. A site
and its subdomains are one source. Everything the mandatory-source check
found for one source is one row, on however many of the source's own hosts
it was found, together with what the research found on those very hosts.
"""
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.models.estimate import (
    MAX_UNIT_PRICE,
    SOURCES_DISAGREE_RATIO,
    EstimateLine,
    PriceSource,
    SourceType,
)
from app.preparation.mandatory import (
    MAX_REFERENCE_LENGTH,
    MIN_UNIT_PRICE,
    RULES_BY_KEY,
    MandatoryFinding,
    MandatoryRule,
    is_source_site,
    plain_site,
)
from app.preparation.models import MAX_TEXT_LENGTH, money
from app.text_clean import clean

# The workflow app's four source types.
GSA = "GSA"
MANDATORY = "Mandatory source"
PRIOR_PURCHASE = "Prior purchase"
OPEN_MARKET = "Open market"
_MANDATORY_TIER, _GSA_TIER, _OTHER_TIER = 0, 1, 2
# The mandatory-source rules whose check reads GSA Advantage: a price found
# there is a GSA price, and whether it is sold under the rule's agreement is
# not something the check saw. Such a row is typed GSA, never "Mandatory
# source".
GSA_RULES = frozenset({"gsa_os4"})

# The most a source is shown in, name and site together.
MAX_NAME = 120
# A shorter name is too common to say whose a site is.
_MIN_NAME = 3
_NO_WEBSITE = " (no website)"
# Before the title of a cited page whose price is not the one its row uses:
# the mandatory-source check's price replaced it, or another price for the
# item was found at the source first. Before, not after: the workflow app
# cuts a long title at its end.
NOT_USED = "Another price, not the one used: "
# How many sites a note names before it counts the rest, and how many pairs
# of prices at one site.
_MAX_NAMED = 3
# How many sources a note lists before it counts the rest.
_MAX_LISTED = 10
_LEAST = Decimal(str(MIN_UNIT_PRICE))
_CENT = Decimal("0.01")

# Marketplaces and payment processors: the site is not the seller. Matched by
# the site and its subdomains only, never by a part of a name.
THIRD_PARTY_SITES = {
    "amazon.com": "Amazon Marketplace",
    "paypal.com": "PayPal",
    "squareup.com": "Square",
    "square.site": "Square",
    "groupon.com": "Groupon",
    "ebay.com": "eBay",
    "walmart.com": "Walmart",
    "etsy.com": "Etsy",
    "newegg.com": "Newegg",
    "aliexpress.com": "AliExpress",
    "alibaba.com": "Alibaba",
    "temu.com": "Temu",
    "aliexpress.us": "AliExpress",
    "walmart.ca": "Walmart",
    "walmart.com.mx": "Walmart",
    "newegg.ca": "Newegg",
    "bestbuy.com": "Best Buy",
    "target.com": "Target",
    "rakuten.com": "Rakuten",
    "mercari.com": "Mercari",
    "tiktok.com": "TikTok Shop",
    "facebook.com": "Facebook Marketplace",
    "stripe.com": "Stripe",
    "shopify.com": "Shopify",
    "shop.app": "Shop (Shopify)",
    "wish.com": "Wish",
    "dhgate.com": "DHgate",
    "backmarket.com": "Back Market",
    "reverb.com": "Reverb",
}
# Marketplaces with a site of their own in other countries, by the label the
# site is registered under and what stands right of it: "amazon.co.uk" and
# "www.amazon.de" are Amazon's, "amazon.com.evil.example" (registered under
# "evil") and "amazon.example" are not. The endings are listed, not guessed:
# a site is called a marketplace only where the marketplace is known to
# trade under that address.
THIRD_PARTY_COUNTRY_SITES = {
    "amazon": ("Amazon Marketplace", frozenset({
        "ca", "com.mx", "com.br", "co.uk", "de", "fr", "it", "es", "nl", "se", "pl", "com.be", "com.tr", "ie",
        "ae", "sa", "eg", "in", "co.jp", "com.au", "sg", "cn", "co.za",
    })),
    "ebay": ("eBay", frozenset({
        "co.uk", "de", "fr", "it", "es", "ca", "com.au", "at", "ch", "ie", "nl", "pl", "be", "com.hk", "com.sg",
        "com.my", "ph", "com.tw", "vn", "co.th",
    })),
}


# Sites where each subdomain is another seller's shop or another party's
# pages: a subdomain there is never counted as the parent's.
SHARED_SITES = frozenset({
    "myshopify.com", "square.site", "wixsite.com", "weebly.com", "bigcartel.com", "squarespace.com",
    "godaddysites.com", "wordpress.com", "blogspot.com", "github.io", "web.app", "pages.dev", "netlify.app",
    "herokuapp.com", "azurewebsites.net", "amazonaws.com", "cloudfront.net", "appspot.com",
})
_WEB_ADDRESS = re.compile(r"\s*https?:", re.IGNORECASE)


def type_label(source_type: SourceType) -> str:
    if source_type == SourceType.GSA_ADVANTAGE:
        return GSA
    if source_type == SourceType.PRIOR_PURCHASE:
        return PRIOR_PURCHASE
    return OPEN_MARKET


def _amount(value: object) -> Decimal | None:
    """A unit price to the cent, or None when it is not a finite amount of at least a cent.

    Rounded half up, as a price is shown (app.preparation.models.money), so
    a row's price is its items' shown unit prices times their quantities.
    """
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if not amount.is_finite() or not _LEAST <= amount <= MAX_UNIT_PRICE:
        return None
    return amount.quantize(_CENT, rounding=ROUND_HALF_UP)


def _site(link: object) -> str | None:
    """The site of a plain web address; "amazon.com." is amazon.com.

    A host that is no plain name, or too long to show whole, is no site:
    the same test the mandatory-source check puts its findings to
    (app.preparation.mandatory.plain_site).
    """
    return plain_site(link)


def _front_page(site: str) -> str | None:
    front = f"https://{site}/"
    # A host name that cleaning would change is not one to keep.
    return front if clean(front, MAX_REFERENCE_LENGTH, normalise=False) == front else None


def web_link(value: object) -> str:
    """``value`` when it is a plain http or https address fit to store, else its site's front page, else "".

    Fit to store: unchanged by cleaning, and printable ASCII throughout.
    The workflow app refuses a whole answer (every item, every price
    source) for one link it cannot take, such as one with an unassigned
    code point; an address written in ASCII is read alike by everything.
    """
    site = _site(value)
    if not isinstance(value, str) or site is None:
        return ""
    if value.isascii() and value.isprintable() and clean(value, MAX_REFERENCE_LENGTH, normalise=False) == value:
        return value
    return _front_page(site) or ""


# What a name is written with: letters, digits, spaces and & ' + - . /
_NOT_IN_A_NAME = re.compile(r"[^\w\s&'\u2019+\-./]|_")
_FULL_STOP = re.compile(r"\.(?=\s|$)")


def plain_name(value: object) -> str:
    """A name a model or a person wrote, as kept: cleaned, and with nothing that punctuates a sentence.

    A name is put into sentences and rows that state facts. Without ";", ":",
    brackets, quotes, "$", commas and full stops it cannot end the sentence it
    is in, start another or pass for a second field. May be empty.
    """
    text = clean(value, MAX_NAME, normalise=False)
    return " ".join(_FULL_STOP.sub(" ", _NOT_IN_A_NAME.sub(" ", text)).split())


# Labels that stand before the top-level one in many addresses ("foo.com.au",
# "example.co.uk") and say nothing about whose the site is.
_SECOND_LEVEL = frozenset({"com", "co", "gov", "org", "net", "edu"})
# Labels that are never a name.
_NEVER_A_NAME = _SECOND_LEVEL | {"www"}


def _own_label(site: str) -> str:
    """The label a site is registered under, as far as can be told without a list of public suffixes.

    The one left of the top-level label, or left of "com", "co" and the
    like when one of those stands there: "cdwg" for cdwg.com, "foo" for
    foo.com.au, "example" for shop.example.com. A label further left is a
    subdomain, which whoever holds the site can name as they please.
    """
    labels = site.split(".")[:-1]
    if len(labels) > 1 and labels[-1] in _SECOND_LEVEL:
        labels = labels[:-1]
    return labels[-1] if labels else ""


def _bears(site: str, name: str) -> bool:
    """Whether ``site`` bears ``name``: the name, letters and digits only, is the site's own label.

    "CDW-G" is borne by cdwg.com and "B&H Photo" by bhphoto.com. A name
    that only begins the label is not borne by it: anyone can register
    unicor-store.com or dell-outlet.com. Nor is "Apple" by
    pineapple-supplies.com, "Shop" by shop.example.com, a name of one or
    two letters by any site, or any name by "www" or "com".
    """
    compact = re.sub(r"[^a-z0-9]", "", name.lower())
    label = _own_label(site)
    return (len(compact) >= _MIN_NAME and label not in _NEVER_A_NAME
            and label.replace("-", "") == compact)


def own_site(site: str) -> bool:
    """Whether ``site`` is the site its name is registered under, and no subdomain of it.

    Its first label is the one it is registered under (_own_label):
    "dell.com", "www.dell.com" and "acme.com.au" are, "shop.dell.com",
    "sites.google.com" and "acme-labels.vercel.app" are not, for who holds
    a subdomain is not told by the site above it. Nor is an address that is
    only "co.uk" or the like.
    """
    site = site.removeprefix("www.")
    label = _own_label(site)
    return bool(label) and label not in _NEVER_A_NAME and site.split(".")[0] == label


def _shows_name(name: str, site: str | None, rule: bool = False) -> bool:
    """Whether a source is shown with its name beside its site, or by its name for want of a site."""
    if site is None:
        return bool(name)
    return (rule or _bears(site, name)) and len(f"{name} ({site})") <= MAX_NAME


def shown_as(name: str, site: str | None) -> str:
    """How a source is shown: "CDW-G (cdwg.com)"; the site alone when it does not bear the name.

    ``name`` must be a plain name (plain_name). A source without a website
    is shown by its name, which nothing vouches for, and marked as such.
    """
    if site is None:
        return (name or "A source")[:MAX_NAME - len(_NO_WEBSITE)].rstrip() + _NO_WEBSITE
    return f"{name} ({site})" if _shows_name(name, site) else site


def _rule_shown(said: str, site: str) -> str:
    """How a mandatory source is shown: by what its sentences call it, and the site of its own it was read on."""
    return f"{said} ({site})" if _shows_name(said, site, rule=True) else site


def _shared(site: str) -> bool:
    """Whether the subdomains of ``site`` belong to others: a platform, or "co.uk" and the like."""
    labels = site.split(".")
    return site in SHARED_SITES or (len(labels) == 2 and labels[0] in _SECOND_LEVEL)


def _home(site: str, seen: set[str]) -> str:
    """The site a page on ``site`` is counted under: the shortest site found that it is, or is a subdomain of.

    A site and its subdomains are one source, as the research counts sites
    (app.research.findings), in whatever order they were found. Two
    subdomains of a site not itself found ("a.shop.example",
    "b.shop.example") stay two, and so does every subdomain of a shared
    site: they may be two sellers on one platform.
    """
    homes = [other for other in seen if site.endswith("." + other) and not _shared(other)]
    return min([site, *homes], key=len)


@dataclass
class PriceRow:
    key: str
    # How the source is shown (shown_as).
    source: str
    type: str
    # A plain http or https address, or "": the first page the research
    # found, or the mandatory-source check's page when it found a price here.
    link: str
    # Line id -> unit price at this source.
    unit_prices: dict[str, float] = field(default_factory=dict)
    chosen: bool = False
    # The name the research gave the source, plain (plain_name); for a
    # mandatory source the name its sentences use. Nothing vouches for it.
    name: str = ""
    # The site the source is on; None for a source without a website. Read
    # from the link when not given.
    site: str | None = None
    # The mandatory-source rule whose check found a price here, if one did.
    # That alone does not make the row a mandatory source's: see by_check.
    rule_key: str | None = None
    # Line id -> the unit price that rule's check (step 4) itself found here.
    # Such a price is the one used for its item, in ``unit_prices`` too.
    checked: dict[str, float] = field(default_factory=dict)
    # The page the check first found a price on, or "".
    check_link: str = ""
    # Whether ``source`` shows ``name``: only then is the name one that the
    # site bears (or a mandatory source's own). How the source is displayed,
    # not proof of who the vendor is.
    name_shown: bool = False
    # Line id -> the page the price used for the item was found on, or "".
    pages: dict[str, str] = field(default_factory=dict)
    # Pages that showed a price for an item other than the one used for it.
    # Never a page whose price for that item equals the one used.
    other_pages: list[str] = field(default_factory=list)
    # A second, different price for an item this row already priced:
    # (line id, the price used, the other price). The price used is the
    # mandatory-source check's when it found one, else the first found.
    conflicts: list[tuple[str, Decimal, Decimal]] = field(default_factory=list)
    # What each of ``other_pages`` showed: (line id, the price, the page).
    noted: list[tuple[str, Decimal, str]] = field(default_factory=list, repr=False)
    # Line id -> the product the price used for the item is of, where the research chose a
    # product to fit an item described without a manufacturer or part number
    # (PriceSource.priced_product). An item whose price here is its own is not in it.
    products: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.site is None:
            self.site = _site(self.link)

    def _note(self, line_id: str, used: Decimal, other: Decimal, page: str = "") -> None:
        """Note a price for an item that is not the one used for it, and the page it was on."""
        self.conflicts.append((line_id, used, other))
        if page:
            self._note_page(line_id, other, page)

    def _note_page(self, line_id: str, price: Decimal, page: str) -> None:
        self.noted.append((line_id, price, page))
        self.other_pages.append(page)

    def add(self, line_id: str, unit_price: float, page: str = "", product: str = "") -> None:
        """Take a price for an item, found on ``page``: the first one is kept, a different later one is noted.

        ``product`` is the product the price is of, when the research chose
        one to fit the item's description; it is kept with the price used.
        """
        if line_id not in self.unit_prices:
            self.pages[line_id] = page
            if product:
                self.products[line_id] = product
        kept = _amount(self.unit_prices.setdefault(line_id, unit_price))
        other = _amount(unit_price)
        if kept is not None and other is not None and kept != other:
            self._note(line_id, kept, other, page)

    def take(self, other: "PriceRow") -> None:
        """Take everything another row of the same source holds, as if it had been found here after this row's own.

        What the other row noted is said against the price this row uses
        for the item: a price it noted that equals the one used here is no
        other price, and its page is not another price's.
        """
        for line_id, unit_price in other.unit_prices.items():
            self.add(line_id, unit_price, other.pages.get(line_id, ""), other.products.get(line_id, ""))
        for line_id, _, price in other.conflicts:
            used = _amount(self.unit_prices.get(line_id))
            if used is not None and price != used:
                self.conflicts.append((line_id, used, price))
        for line_id, price, page in other.noted:
            if price != _amount(self.unit_prices.get(line_id)):
                self._note_page(line_id, price, page)

    def add_checked(self, line_id: str, unit_price: float, link: str) -> None:
        """Take the price the mandatory-source check found for an item.

        It is the one used: any other price found for the item, by the
        research or by a later finding, is noted as the other. A page noted
        before for a price that equals it shows the price used, and is no
        longer a page of another price.
        """
        found = _amount(unit_price)
        if found is None:
            return
        if not self.check_link:
            self.check_link = link
        if line_id in self.checked:
            used = _amount(self.checked[line_id])
            if found != used:
                self._note(line_id, used, found, link)
            return
        # What the research found for the item, the price it kept first.
        others = [_amount(self.unit_prices.get(line_id))]
        if others[0] not in (None, found) and self.pages.get(line_id):
            self._note_page(line_id, others[0], self.pages[line_id])
        self.pages[line_id] = link
        others += [price for line, *pair in self.conflicts if line == line_id for price in pair]
        self.conflicts = [conflict for conflict in self.conflicts if conflict[0] != line_id]
        for other in dict.fromkeys(others):
            if other is not None and other != found:
                self.conflicts.append((line_id, found, other))
        self.noted = [(line, price, page) for line, price, page in self.noted if line != line_id or price != found]
        self.other_pages = [page for _, _, page in self.noted]
        self.checked[line_id] = self.unit_prices[line_id] = unit_price
        # The check's price is of the item on the mandatory source, not of a product the research chose.
        self.products.pop(line_id, None)

    def check_priced(self, lines: list[EstimateLine]) -> int:
        """How many of the items the mandatory-source check itself priced here."""
        if self.rule_key is None:
            return 0
        return sum(_amount(self.checked.get(line.id)) is not None for line in lines)

    def by_check(self, lines: list[EstimateLine]) -> bool:
        """Whether the mandatory-source check itself priced every item here.

        Only then is the row the mandatory source's: its price, its link
        and the reason for suggesting it are all the check's. A price the
        research found on the same site does not make it so.
        """
        return bool(lines) and self.check_priced(lines) == len(lines)

    def total(self, lines: list[EstimateLine]) -> Decimal:
        """What the items this source priced would cost there."""
        total = Decimal(0)
        for line in lines:
            price = _amount(self.unit_prices.get(line.id))
            if price is not None:
                total += price * line.quantity
        return total

    def priced(self, lines: list[EstimateLine]) -> int:
        """How many of the items this source gave a price for."""
        return sum(_amount(self.unit_prices.get(line.id)) is not None for line in lines)

    def complete(self, lines: list[EstimateLine]) -> bool:
        """Whether this source gave a price for every item."""
        return bool(lines) and self.priced(lines) == len(lines)

    def fitted(self, lines: list[EstimateLine]) -> int:
        """How many of the items are priced here by a product the research chose to fit their description."""
        return sum(line.id in self.products and _amount(self.unit_prices.get(line.id)) is not None for line in lines)

    def partial(self, lines: list[EstimateLine]) -> bool:
        """Whether this source priced some of the items and not all: its price is not the purchase's."""
        return 0 < self.priced(lines) < len(lines)


def _kept_findings(
    lines: list[EstimateLine], findings: list[MandatoryFinding]
) -> list[tuple[MandatoryRule, MandatoryFinding, str]]:
    """The findings that count, each with its rule and its link.

    One counts when it is for an item of this purchase, its rule is one of
    the rules, its price is a real amount and its page is on that rule's own
    site. Anything else is no row and is not cited.
    """
    known = {line.id for line in lines}
    kept = []
    for finding in findings:
        rule = RULES_BY_KEY.get(finding.rule_key)
        link = web_link(finding.reference)
        site = _site(link)
        if rule is None or finding.line_id not in known or _amount(finding.unit_price) is None:
            continue
        if site is None or not is_source_site(rule, site):
            continue
        kept.append((rule, finding, link))
    return kept


def _rule_site(rule: MandatoryRule, sites: list[str]) -> str:
    """The site a mandatory source's row stands for, given the hosts of the source its prices were found on.

    The host itself when there is one. With several ("store.unicor.gov",
    "catalog.unicor.gov"), the site of the source they are all part of
    ("unicor.gov"): the row is not any one of them.
    """
    distinct = list(dict.fromkeys(sites))
    if len(distinct) == 1:
        return distinct[0]
    for own in rule.sites:
        if all(site == own or site.endswith("." + own) for site in distinct):
            return own
    return distinct[0]


def _rule_row(rows: list[PriceRow], rule: MandatoryRule, sites: list[str]) -> PriceRow:
    """The one row for everything the check of ``rule`` found, on the hosts ``sites``; made when there is none.

    Whatever the order of the findings, and however many of the source's
    own hosts they are on, they are one source and one row. The rows the
    research made on those very hosts, or on a site of the source that one
    of them is a subdomain of, are that same row and are folded into the
    first of them. A row the research made on any other host of the source
    is not: the check found nothing there, and who sells there is not known
    from a finding elsewhere.
    """
    def there(row: PriceRow) -> bool:
        return row.site is not None and any(
            row.site == site or (site.endswith("." + row.site) and is_source_site(rule, row.site))
            for site in sites)

    mine = [row for row in rows if there(row)]
    if mine:
        row = mine[0]
        for other in mine[1:]:
            row.take(other)
        rows[:] = [kept for kept in rows if kept is row or not any(kept is other for other in mine)]
    else:
        row = PriceRow("", "", OPEN_MARKET, "", site=sites[0])
        rows.append(row)
    row.site = _rule_site(rule, [*(other.site for other in mine), *sites])
    return row


def _research(lines: list[EstimateLine]) -> list[tuple[EstimateLine, PriceSource, str, str | None]]:
    """The estimate's sources that can be rows, in the order found: (line, source, link, site).

    A price that is not a finite amount of at least a cent is none. Nor is
    a web address whose host is not a plain name (an IP address, a name
    with other characters, one too long to show), whoever entered it: with
    no site to show, only the name would be left, and nothing vouches for
    a name. A reference that is no web address at all (a purchase order, a
    quote on paper) is one, without a website, only when a person entered
    it.
    """
    kept = []
    for line in lines:
        for source in line.sources:
            if _amount(source.unit_price) is None:
                continue
            link = web_link(source.reference)
            site = _site(link)
            if site is None:
                reference = source.reference
                if source.found_by != "user" or not isinstance(reference, str) or _WEB_ADDRESS.match(reference):
                    continue
            kept.append((line, source, link, site))
    return kept


def build_rows(lines: list[EstimateLine], findings: list[MandatoryFinding]) -> list[PriceRow]:
    """One row per source: the research's sites in the order found, then the mandatory sources not among them.

    A site and its subdomains are one row, in whatever order they were
    found (_home). All the findings of one mandatory source are one row,
    whichever of its own hosts they are on, and what the research found on
    those hosts is that same row (_rule_row): one source is never counted
    as two prices. For an item the check priced, the check's price is the row's
    and the research's is noted as the other (disagreements). The row is
    typed "Mandatory source" only when the check itself priced every item
    (PriceRow.by_check). A row with a finding links to the check's page,
    and one with findings of the GSA OS4 check is typed "GSA". Otherwise a
    row keeps the type the research gave it, or is "Open market". Where two
    prices of the research for one item meet in a row, the first is kept. What a
    person entered with a reference that is no web address (a document) is
    a row of its own, without a website. See _research for what is no row.
    """
    rows: list[PriceRow] = []
    by_key: dict[str, PriceRow] = {}
    research = _research(lines)
    seen = {site for _, _, _, site in research if site is not None}
    for line, source, link, site in research:
        home = None if site is None else _home(site, seen)
        key = "reference:" + str(source.reference) if home is None else "site:" + home
        row = by_key.get(key)
        if row is None:
            row = by_key[key] = PriceRow(key, "", type_label(source.source_type), link,
                                         name=plain_name(source.name), site=home)
            rows.append(row)
        row.add(line.id, source.unit_price, link, plain_name(source.priced_product or ""))
    by_rule: dict[str, list[tuple[MandatoryRule, MandatoryFinding, str]]] = {}
    for kept in _kept_findings(lines, findings):
        by_rule.setdefault(kept[0].key, []).append(kept)
    for found in by_rule.values():
        rule = found[0][0]
        row = _rule_row(rows, rule, [_site(link) for _, _, link in found])
        # What was looked at ("GSA Advantage"), as the rule's sentences call
        # it: not the rule ("GSA OS4") and not a model's name. The site is
        # the source's own, so the name is the site's.
        row.rule_key, row.name = rule.key, rule.said
        for _, finding, link in found:
            row.add_checked(finding.line_id, finding.unit_price, link)
    for row in rows:
        if row.rule_key in GSA_RULES:
            row.type = GSA
        elif row.by_check(lines):
            row.type = MANDATORY
        if row.rule_key is not None:
            # The check's page: its price is in the row. The research's
            # first page may show a price the check's has replaced.
            row.link = row.check_link
        if row.site is not None:
            row.key = "site:" + row.site
        row.source = _rule_shown(row.name, row.site) if row.rule_key else shown_as(row.name, row.site)
        row.name_shown = _shows_name(row.name, row.site, rule=row.rule_key is not None)
    return rows


def disagreements(rows: list[PriceRow]) -> list[tuple[str, Decimal, Decimal]]:
    """Where two different prices were found for one item at one source: (site, the price kept, the other)."""
    return [(row.site or row.source, kept, other)
            for row in rows for _, kept, other in row.conflicts]


def disagreement_note(found: list[tuple[str, Decimal, Decimal]], *, named: bool = True) -> str | None:
    """One sentence for a note flag and for the statement, or None when no prices disagree.

    A source is named once, with each pair of prices found there, the price
    used listed first. ``named=False`` counts the sources instead of naming
    them; with no price listed, it says only that one of them is used.
    """
    if not found:
        return None
    by_site: dict[str, list[str]] = {}
    for where, used, other in found:
        by_site.setdefault(where, []).append(f"${money(used)} and ${money(other)} per unit")
    if named:
        said = []
        for where, pairs in list(by_site.items())[:_MAX_NAMED]:
            listed = pairs[:_MAX_NAMED] + ([f"and {len(pairs) - _MAX_NAMED} more"] if len(pairs) > _MAX_NAMED else [])
            said.append(f"{where} ({'; '.join(listed)})")
        if len(by_site) > _MAX_NAMED:
            said.append(f"{len(by_site) - _MAX_NAMED} more")
        at = said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]
        which = "the price listed first is used"
    else:
        at = "one source" if len(by_site) == 1 else f"{len(by_site)} sources"
        which = "one of them is used"
    # More disagreements than sources: say how many, so a site named once is not read as one.
    cases = f" in {len(found)} cases" if len(found) > len(by_site) else ""
    # A source without a website has no site to check a price on.
    sites_only = not any(where.endswith(_NO_WEBSITE) for where in by_site)
    if len(found) == 1:
        end = ". Check the price on the site." if sites_only else ". Check the price at the source."
    elif sites_only:
        end = f" for each. Check these prices on the {'site' if len(by_site) == 1 else 'sites'}."
    else:
        end = f" for each. Check these prices at the {'source' if len(by_site) == 1 else 'sources'}."
    return f"More than one price was found for the same item{cases} at {at}; {which}{end}"


def far_apart(low: Decimal, high: Decimal) -> bool:
    """Whether two prices for the same purchase are too far apart to be prices for the same thing.

    The measure the estimate uses for the sources of one item
    (SOURCES_DISAGREE_RATIO).
    """
    return high > low * SOURCES_DISAGREE_RATIO


def apart(rows: list[PriceRow], lines: list[EstimateLine]) -> tuple[Decimal, Decimal] | None:
    """The lowest and the highest price among the sources a vendor is suggested from, when they are far apart.

    Those are the sources with a website that priced every item. None when
    there are fewer than two, or their prices are near enough to one another.
    """
    totals = [row.total(lines) for row in rows if row.site is not None and row.complete(lines)]
    if len(totals) < 2 or not far_apart(min(totals), max(totals)):
        return None
    return min(totals), max(totals)


def apart_note(rows: list[PriceRow], lines: list[EstimateLine]) -> str | None:
    """One sentence for a note flag saying why no vendor is suggested among prices that are far apart, or None."""
    found = apart(rows, lines)
    if found is None or any(row.chosen for row in rows):
        return None
    every = "the item" if len(lines) == 1 else "every item"
    return (f"No vendor is suggested: the sources with a website that priced {every} are far apart, from "
            f"${money(found[0])} to ${money(found[1])}, so they may not be pricing the same thing (another "
            "product, quantity or term). Check each source before choosing one.")


def estimate_note(rows: list[PriceRow], lines: list[EstimateLine], estimate: Decimal, *,
                  named: bool = True) -> str | None:
    """One sentence for a note flag naming the sources whose price is far from the requestor's estimate, or None.

    Only a source that priced every item is compared: its price is a price
    for the purchase, as the estimate is. With no estimate (nothing, or
    less) nothing is compared. ``named=False`` counts the sources instead
    of naming them.
    """
    if not estimate.is_finite() or estimate <= 0:
        return None
    far = [(row, total) for row in rows
           if row.complete(lines) and (total := row.total(lines)) > 0
           and far_apart(min(total, estimate), max(total, estimate))]
    if not far:
        return None
    start = f"The requestor's estimate for the purchase is ${money(estimate)}."
    end = "Check that it is for the same item, quantity and term before using it."
    if len(far) > 1:
        end = "Check that each is for the same item, quantity and term before using it."
    if not named:
        which = "The price at one source is" if len(far) == 1 else f"The prices at {len(far)} sources are"
        return f"{start} {which} far from it. {end}"
    said = [f"{row.source} (${money(total)})" for row, total in far[:_MAX_LISTED]]
    if len(far) > _MAX_LISTED:
        said.append(f"and {len(far) - _MAX_LISTED} more")
    which = "The price at one source is" if len(far) == 1 else f"The prices at {len(far)} sources are"
    return f"{start} {which} far from it: {'; '.join(said)}. {end}"


def _tier(row: PriceRow, lines: list[EstimateLine]) -> int:
    if row.type == MANDATORY:
        # Not on the word of its type: on the check's own prices.
        return _MANDATORY_TIER if row.by_check(lines) else _OTHER_TIER
    return _GSA_TIER if row.type == GSA else _OTHER_TIER


def _best(rows: list[PriceRow], lines: list[EstimateLine]) -> PriceRow | None:
    """The source that would be suggested with nothing against it: see ``choose``."""
    # A source without a website is never suggested: nothing shows where its price is published.
    candidates = [(index, row) for index, row in enumerate(rows) if row.site is not None and row.complete(lines)]
    if not candidates:
        return None
    return min(candidates, key=lambda pair: (_tier(pair[1], lines), pair[1].total(lines), pair[0]))[1]


def far_from_known(rows: list[PriceRow], lines: list[EstimateLine], known: Decimal | None) -> PriceRow | None:
    """The source that would be suggested for its price, when that price is far from the one the requestor knows.

    ``known`` is the requestor's own price for the whole purchase, given
    with its source; None, or nothing, when they gave none. A rough
    estimate is not one: it is compared in a note (``estimate_note``) and
    stops no suggestion.
    """
    best = _best(rows, lines)
    if best is None or known is None or not known.is_finite() or known <= 0 or _tier(best, lines) != _OTHER_TIER:
        return None
    total = best.total(lines)
    return best if far_apart(min(total, known), max(total, known)) else None


def known_note(rows: list[PriceRow], lines: list[EstimateLine], known: Decimal | None) -> str | None:
    """One sentence for a note flag saying why no vendor is suggested beside the requestor's own price, or None."""
    best = far_from_known(rows, lines, known)
    if best is None or known is None or any(row.chosen for row in rows):
        return None
    return (f"No vendor is suggested: the lowest price found on a website, ${money(best.total(lines))} at "
            f"{best.source}, is far from the requestor's price of ${money(known)}, so it may not be for the same "
            "thing. Check it before choosing a vendor.")


def choose(rows: list[PriceRow], lines: list[EstimateLine], known: Decimal | None = None) -> PriceRow | None:
    """Mark and return the suggested vendor, or None when none can be suggested.

    None when no source with a website priced every item, and when those
    that did are far apart (``apart``): the lowest of prices that may be for
    different things is no suggestion. Nor is a price far from the one the
    requestor knows (``known``, see ``far_from_known``). A mandatory source
    or a GSA one is suggested all the same: for what it is, not for its
    price.
    """
    for row in rows:
        row.chosen = False
    best = _best(rows, lines)
    if best is None:
        return None
    if _tier(best, lines) == _OTHER_TIER and (apart(rows, lines) is not None
                                              or far_from_known(rows, lines, known) is not None):
        return None
    best.chosen = True
    return best


def answer_row(row: PriceRow, lines: list[EstimateLine]) -> dict[str, str]:
    """A row of the workflow app's ``price_sources``.

    A source that priced only some of the items says so beside its name:
    its price is not a price for the purchase. It is said there because the
    app refuses a row with a column it does not know.
    """
    source = row.source
    if row.partial(lines):
        source += f": price for {row.priced(lines)} of the {len(lines)} items only"
    # A mark on a row that cannot be suggested (choose never gives one) is not shown.
    chosen = row.chosen is True and row.site is not None and row.complete(lines)
    return {"source": source, "type": row.type, "price": money(row.total(lines)),
            "link": row.link, "chosen": "Yes" if chosen else ""}


def partial_note(rows: list[PriceRow], lines: list[EstimateLine]) -> str | None:
    """One sentence for a note flag naming the sources that priced only some of the items, or None."""
    partial = [row for row in rows if row.partial(lines)]
    if not partial:
        return None
    said = [f"{row.source}, {row.priced(lines)} of the {len(lines)} items" for row in partial[:_MAX_LISTED]]
    if len(partial) > _MAX_LISTED:
        said.append(f"and {len(partial) - _MAX_LISTED} more")
    if len(partial) == 1:
        start = "One source priced only some of the items, so its price covers part of the purchase and was"
    else:
        start = (f"{len(partial)} sources priced only some of the items, so their prices cover part of the "
                 "purchase and were")
    return f"{start} not compared with the others: {'; '.join(said)}."


FITTED_START = ("The price research priced products chosen to fit the description, which gives no manufacturer "
                "or part number")
FITTED_END = "Check that each is the item wanted before using its price."


def fitted_note(rows: list[PriceRow], lines: list[EstimateLine], *, named: bool = True) -> str | None:
    """One sentence for a note flag saying which prices are of products the research chose, or None.

    ``named=False`` counts them instead of naming the sources and products.
    With more than one item each is said with its number, counted from the
    top of the list of items.
    """
    numbers = {line.id: number for number, line in enumerate(lines, start=1)}
    found = [(row, line_id, product) for row in rows for line_id, product in row.products.items()
             if line_id in numbers and _amount(row.unit_prices.get(line_id)) is not None]
    if not found:
        return None
    if not named:
        return f"{FITTED_START}: {len(found)} of the prices found. {FITTED_END}"
    said = []
    for row, line_id, product in found[:_MAX_LISTED]:
        item = f"item {numbers[line_id]}, " if len(lines) > 1 else ""
        said.append(f'{item}{row.source}: "{product}"')
    if len(found) > _MAX_LISTED:
        said.append(f"and {len(found) - _MAX_LISTED} more")
    return f"{FITTED_START}: {'; '.join(said)}. {FITTED_END}"


def website(link: object) -> str | None:
    """The front page of the site a link is on, or None."""
    site = _site(link)
    return _front_page(site) if site else None


def typed_site(value: object) -> str | None:
    """The site of a web address as a person typed it into a record, or None when it is not one that can be read.

    For text that came from outside (SAM.gov's ``entityURL``): with or
    without "http://" or "https://", in either letter case, with "www.", a
    path or a full stop at its end. What comes back is a site as ``_site``
    gives one (lower-case letters, digits, dots and hyphens, no "www."),
    fit to show; the text itself never is. Another scheme, a user name, a
    space, a bare word, an address in numbers: None.
    """
    if not isinstance(value, str):
        return None
    address = value.strip()
    if not _WEB_ADDRESS.match(address):
        if "://" in address or not address:
            return None
        address = "https://" + address
    return _site(address)


def on_site(site: str, of: str) -> bool:
    """Whether ``site`` is the site ``of`` or a subdomain of it, as a row counts a page (_home).

    A site and its subdomains are one source; the subdomains of a shared
    site ("github.io", "co.uk") are other parties'. One way only: a site
    above ``of`` is not on it. "cdw.com" is not on "cdwg.com".
    """
    return site == of or (site.endswith("." + of) and not _shared(of))


def third_party(link: object) -> str | None:
    """The marketplace or payment processor a link is on, or None."""
    site = _site(link)
    if site is None:
        return None
    for domain, name in THIRD_PARTY_SITES.items():
        if site == domain or site.endswith("." + domain):
            return name
    for label, (name, endings) in THIRD_PARTY_COUNTRY_SITES.items():
        if any(site == f"{label}.{ending}" or site.endswith(f".{label}.{ending}") for ending in endings):
            return name
    return None


def shared_platform(link: object) -> str | None:
    """The platform a link's site is a subdomain of, where each subdomain is another party's (SHARED_SITES), or None.

    "github.io" for acme-labels.github.io and for a.b.github.io; None for
    github.io itself, which is the platform's own, and for a site that only
    ends alike ("notgithub.io").
    """
    site = _site(link)
    if site is None:
        return None
    return next((platform for platform in sorted(SHARED_SITES) if site.endswith("." + platform)), None)


def item_answer(line: EstimateLine) -> dict[str, str]:
    """A row of the workflow app's ``items``: the estimate's unit price, and the page of the source nearest it.

    The unit price is the estimate's (the middle of the sources' prices, or
    a price a person set), so the page beside it is the one whose price is
    closest to it: the first of them on a tie. Not the cheapest source's,
    whose price can be far from the one shown.
    """
    try:
        unit = _amount(line.resolve_unit_price())
    except (ArithmeticError, TypeError, ValueError):
        # A stored price the estimate's own arithmetic cannot take: no unit price is given.
        unit = None
    priced = [(price, source) for source in line.sources if (price := _amount(source.unit_price)) is not None]
    # The first of the nearest: min keeps the earliest on a tie. With no unit price, the lowest.
    nearest = min(priced, key=lambda pair: abs(pair[0] - unit) if unit is not None else pair[0])[1] if priced else None
    return {
        "description": clean(line.description, MAX_TEXT_LENGTH, normalise=False),
        "part_number": clean(line.part_number, MAX_NAME, normalise=False),
        "quantity": str(line.quantity),
        "unit_price": money(unit) if unit is not None else "",
        "link": web_link(nearest.reference) if nearest else "",
    }


def cited_sources(lines: list[EstimateLine], findings: list[MandatoryFinding]) -> list[dict[str, str]]:
    """Every web page a price came from, once, in the order found, titled as its source is shown.

    A page whose price is not the one its row uses for the item (the
    mandatory-source check's price replaced it, or another price was found
    at the source first) is still cited: the item's unit price in the
    estimate counts it, and the note on prices that disagree gives it. Its
    title says so (NOT_USED), so that it is not read as where the row's
    price is published. A page that gave the price used for any item is
    cited plainly.
    """
    rows = build_rows(lines, findings)
    used = {page for row in rows for page in row.pages.values()}
    not_used = {page for row in rows for page in row.other_pages} - used
    pairs = [(plain_name(s.name), s.reference, None)
             for line in lines for s in line.sources if _amount(s.unit_price) is not None]
    pairs += [(rule.said, link, rule) for rule, _, link in _kept_findings(lines, findings)]
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for name, reference, rule in pairs:
        url = web_link(reference)
        site = _site(url)
        if site is not None and url not in seen:
            seen.add(url)
            title = _rule_shown(name, site) if rule else shown_as(name, site)
            out.append({"title": NOT_USED + title if url in not_used else title, "url": url})
    return out
