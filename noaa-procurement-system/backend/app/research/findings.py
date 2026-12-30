"""Turn a search-grounded reply into validated price sources.

The model reports each price as one plain sentence. The search provider says
which pages it used for which passages of the reply, and that attribution, not
anything the model typed, decides where a price is cited: a sentence the
search did not tie to a page is dropped. The model's own web addresses are
never used; it is not asked for any.

This is a site-level check. Nothing opens the page to confirm the price on it.

A price is kept only from a site that can sell the item: not from a school's
site, not from a page whose address marks it as an article, a guide or a
forum, and not when the sentence names one site and the search cites
another. These are told by the address alone, so a page that writes about
prices under a plain address is still kept.
"""
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import ValidationError

from app.llm.base import SearchCitation, SearchResult
from app.log_detail import error_detail
from app.models.estimate import EstimateLine, PriceSource, SourceType
from app.text_clean import clean

logger = logging.getLogger(__name__)

MAX_SOURCES = 3
MAX_NAME_LENGTH = 120
# Shorter names and host labels are too common to identify a company.
MIN_NAME_LENGTH = 3
# Vertex reports each cited page as a redirect through this host.
GROUNDING_REDIRECT_HOST = "vertexaisearch.cloud.google.com"
# Only the start of a reply is read, so a long or hostile reply cannot cause
# many requests.
MAX_SENTENCES = 10
# What the prompt asks the model to say when it finds nothing.
NOTHING_FOUND_REPLY = "No reliable price found."
_NOTHING_FOUND = "no reliable price"
_GSA_SITES = ("gsaadvantage.gov", "gsa.gov")

_COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|corp|corporation|co|company)\b\.?", re.IGNORECASE
)
_UNSAFE_IN_URL = re.compile(r"[\s\\\x00-\x1f\x7f]")
# "<Site name> lists it at $<price> per unit." The name cannot contain a "$",
# so two sentences run together on one line are not read as one.
_SENTENCE = re.compile(
    r"(?P<site>[^$]+?)\s+lists it at\s+(?P<price>\$\s?[0-9][0-9,]*(?:\.[0-9]+)?)\s+per unit\.?",
    re.IGNORECASE,
)
# "<Site name> lists <product name> at $<price> per unit.": the form asked for when the item is
# only described (described_only). The product is what the price is of; "it" is the item.
_NAMING_SENTENCE = re.compile(
    r"(?P<site>[^$]+?)\s+lists\s+(?P<product>[^$]+?)\s+at\s+(?P<price>\$\s?[0-9][0-9,]*(?:\.[0-9]+)?)\s+per unit\.?",
    re.IGNORECASE,
)
# What a model puts around a product's name that is no part of it.
_ARTICLE = re.compile(r"^the\s+", re.IGNORECASE)
_QUOTES = "\"'\u201c\u201d\u2018\u2019"
_LIST_MARKER = re.compile(r"^(?:[-*\u2022]|[0-9]+[.)])\s+")
# Where a sentence of the model's own runs into the site's name ("I will use these two
# sources.Tropicapp.io", "GSA Advantage: ABM Federal"): the end of a word of four letters or
# more, then a capital. Not the full stop in "U.S. Plastic", "St. Louis" or "cdw.com".
_RUN_IN = re.compile(r"(?<=[a-z]{4})[.!?:]\s*(?=[A-Z])")
# Marks of emphasis a model puts around a name.
_EMPHASIS = re.compile(r"[*_`]+")
# Sites that sell nothing to the Government: a school's page says what its own people pay.
_NOT_SELLERS = (".edu",)
# A page that writes about what something costs is not where it is sold at that price. Such a
# page is known by a part of its address: a folder of the site, or the label its host begins
# with ("blog.example.com"). Whole parts only: "/blog/" is one, "/blogger-kit" is not.
_ARTICLE_FOLDERS = frozenset({
    "blog", "blogs", "glossary", "news", "article", "articles", "insights", "press", "review", "reviews",
    "guide", "guides", "learn", "forum", "forums", "community", "wiki",
})
# Words in a page's own name that mark it as writing about a product's price ("slack-pricing-explained",
# "slack-vs-teams"). Not on the maker's own site or a GSA one, whose "pricing" page is where the price is published.
_ARTICLE_WORDS = frozenset({"pricing", "explained", "review", "reviews", "vs", "versus", "alternatives", "comparison"})
_ARTICLE_HOSTS = frozenset({"blog", "blogs", "news", "forum", "forums", "community", "wiki", "help", "support", "docs"})
# A name written as a web address ("Dell.com", "www.cdw.com"): it says which site the price is on.
_WRITTEN_HOST = re.compile(
    r"(?:https?://)?(?:www\.)?(?P<host>[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,})/?",
    re.IGNORECASE,
)


class UnreadableReply(ValueError):
    """The reply has no price sentence and does not say that nothing was found."""


@dataclass
class ResearchContext:
    """What research needs to know beyond the line itself."""
    # The vendors whose quotes are linked to the procurement. Never independent
    # sources.
    vendor_names: list[str] = field(default_factory=list)


def described_only(line: EstimateLine) -> bool:
    """Whether the item is only described: it names no manufacturer and no part number.

    There is then no one product that is "the exact item", and a search held
    to that finds nothing more often than not. The research is asked for a
    product that fits the description instead, and each price says which
    product it is of (PriceSource.priced_product).
    """
    return not (line.part_number or "").strip() and not (line.manufacturer or "").strip()


@dataclass
class _Sentence:
    """One price the model reported."""
    # The sentence as written, trimmed.
    text: str
    site: str
    # The price as written, "$" included: "$1,095.00".
    price: str
    # The product the sentence names as priced, or "" when it says "it".
    product: str = ""


@dataclass
class _Site:
    """A site the search attributes a sentence to, with the first page it gave for it."""
    domain: str
    citation: SearchCitation


def _web_host(url: object, schemes: tuple[str, ...] = ("http", "https")) -> str | None:
    """Host of a plain web address, lower-cased, or None when it is not one.

    Refuses anything a browser could read differently from ``urlsplit``:
    backslashes, whitespace, control characters and ``user@host`` forms.
    """
    if not isinstance(url, str) or _UNSAFE_IN_URL.search(url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in schemes or not host or "@" in parts.netloc:
        return None
    return host.lower()


def resolve_redirect(uri: str) -> str | None:
    """Return the page a grounding redirect points to, or None.

    Only the grounding host is ever contacted, over https, and the redirect is
    not followed.
    """
    # The whole authority must be the host: no user@, no port, no lookalike.
    if _web_host(uri, ("https",)) is None or urlsplit(uri).netloc.lower() != GROUNDING_REDIRECT_HOST:
        return None
    try:
        response = httpx.get(uri, follow_redirects=False, timeout=5.0)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return None
    location = response.headers.get("location", "")
    if response.is_redirect and location.startswith(("http://", "https://")):
        return location
    return None


def _domain(url: object) -> str | None:
    host = _web_host(url)
    # A bare label ("com", "localhost") is not a site.
    if host is None or "." not in host:
        return None
    return host.removeprefix("www.")


def _same_site(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _COMPANY_SUFFIXES.sub("", name.lower()))


def _words(name: str) -> list[str]:
    """The significant words of a company name: no suffixes, three letters or more."""
    words = re.split(r"[^a-z0-9]+", _COMPANY_SUFFIXES.sub(" ", name.lower()))
    return [word for word in words if len(word) >= MIN_NAME_LENGTH]


def _site_labels(domain: str) -> list[str]:
    """The parts of a host name that can name a company.

    "us.vwr.com" gives ["vwr"]: the top-level label and very short labels
    ("us", "www") say nothing about who runs the site.
    """
    labels = [re.sub(r"[^a-z0-9]", "", label) for label in domain.split(".")[:-1]]
    return [label for label in labels if len(label) >= MIN_NAME_LENGTH]


def _names_site(name: str, domain: str) -> bool:
    """Whether a company or site name is the name of the site at ``domain``.

    "B&H Photo Video" names bhphotovideo.com, and "Dell" names
    delltechnologies.com: the compacted name and a host label contain one
    another.
    """
    compact = _compact(name)
    if len(compact) < MIN_NAME_LENGTH:
        return False
    return any(label in compact or compact in label for label in _site_labels(domain))


def site_of(url: object) -> str | None:
    """The site of a plain web address, lower-cased and without "www.", or None."""
    return _domain(url)


def names_site(name: str, domain: str) -> bool:
    """Whether a company or source name is the name of the site at ``domain``."""
    return _names_site(name, domain)


def _is_vendor(vendor_name: str, source_name: str, domain: str) -> bool:
    """Best-effort check that a source is the quoting vendor, by name or by site."""
    vendor = _compact(vendor_name)
    if len(vendor) < MIN_NAME_LENGTH:
        return False
    # The whole name: "cdw" is in "cdwgovernment", "acmereseller" is acmereseller.com.
    if _names_site(vendor_name, domain):
        return True
    source = _compact(source_name)
    if len(source) >= MIN_NAME_LENGTH and (source in vendor or vendor in source):
        return True
    # The first word: "Insight Public Sector" is ips.insight.com and "Insight Enterprises".
    first = _words(vendor_name)[:1]
    return bool(first) and first[0] in [*_site_labels(domain), *_words(source_name)[:1]]


def _price_sentences(text: str, naming: bool = False) -> list[_Sentence]:
    """The price sentences in a reply, one per line, in order.

    Other lines are ignored. A reply with none is unreadable unless it is
    empty or says that nothing was found. With ``naming`` a sentence that
    names the product it prices is one too; without it such a sentence is
    not, since the price it gives is of something other than the item.
    """
    sentences: list[_Sentence] = []
    for raw in text.splitlines():
        line = _LIST_MARKER.sub("", raw.strip())
        match = _SENTENCE.fullmatch(line)
        if match:
            sentences.append(_Sentence(line, _site_name(match["site"]), match["price"]))
        elif naming and (match := _NAMING_SENTENCE.fullmatch(line)):
            sentences.append(_Sentence(line, _site_name(match["site"]), match["price"], match["product"].strip()))
    if not sentences and text.strip() and _NOTHING_FOUND not in text.lower():
        raise UnreadableReply("no price sentence in the reply")
    return sentences


def _site_name(written: str) -> str:
    """The site's name as a sentence gives it, without what the model wrote before it.

    A model that prefaces its reply can run the preface into the first
    sentence, or head a sentence with a label. What follows the last such
    break is the name, when what stands before the break is more than one
    word: a name is not cut at a full stop of its own ("Lenovo.Com").
    """
    name = _EMPHASIS.sub("", written).strip()
    for found in reversed(list(_RUN_IN.finditer(name))):
        if " " in name[:found.start()].strip() and name[found.end():].strip():
            return name[found.end():].strip()
    return name


def sells(domain: str) -> bool:
    """Whether a price on the site at ``domain`` can be a price the item is sold at to the Government."""
    return not domain.endswith(_NOT_SELLERS)


def is_article(url: object, *, own: bool = False) -> bool:
    """Whether a page's address marks it as writing about the item (an article, a guide, a forum), not selling it.

    By the address alone: nothing opens the page. An address that cannot
    be read marks nothing. ``own`` says the site is the item's maker's or
    a GSA one: there a page named for its "pricing" is the price list.
    """
    host = _web_host(url)
    if host is None:
        return False
    if host.removeprefix("www.").split(".")[0] in _ARTICLE_HOSTS:
        return True
    parts = urlsplit(str(url)).path.lower().split("/")
    # The last part is the page itself, unless the address ends in "/".
    if any(folder in _ARTICLE_FOLDERS for folder in parts[:-1]):
        return True
    return not own and any(word in _ARTICLE_WORDS for part in parts for word in re.split(r"[^a-z0-9]+", part))


def _written_site(name: str) -> str | None:
    """The site a name is, when it is written as a web address ("Dell.com"); None for any other name."""
    match = _WRITTEN_HOST.fullmatch(name.strip())
    return match["host"].lower() if match else None


def _product(named: str) -> str | None:
    """The product a sentence names as priced, as it is kept: no leading "the", no quotation marks around it.

    None when the sentence names none, or says "it": the price is then the item's.
    """
    name = _ARTICLE.sub("", named.strip()).strip(_QUOTES + " ")
    if name.lower() in ("", "it"):
        return None
    return clean(name, MAX_NAME_LENGTH, normalise=False) or None


def _amount(price: str) -> float:
    return float(re.sub(r"[$,\s]", "", price))


def _citation_domain(citation: SearchCitation) -> str | None:
    """The site a citation vouches for, or None when it names no plain host."""
    host = citation.domain.lower()
    return _domain(f"https://{host}/") if _web_host(f"https://{host}/") == host else None


def _attributed_sites(sentence: _Sentence, result: SearchResult) -> list[_Site]:
    """The sites the search attributes ``sentence`` to, in the order it gave them.

    A support attributes the sentence when it states the sentence's price as
    the sentence writes it and is part of the sentence, or the sentence is
    part of it. Supports are passages of the reply, so they can be shorter
    than a sentence or span several.
    """
    sites: list[_Site] = []
    for support in result.supports:
        passage = support.text.strip()
        if sentence.price not in passage:
            continue
        if passage not in sentence.text and sentence.text not in passage:
            continue
        for index in support.citation_indices:
            if not 0 <= index < len(result.citations):
                continue
            domain = _citation_domain(result.citations[index])
            # A citation with no usable domain vouches for nothing. Further
            # pages of a site already found add nothing either.
            if domain is None or any(_same_site(domain, site.domain) for site in sites):
                continue
            sites.append(_Site(domain, result.citations[index]))
    return sites


def _cited_site(sentence: _Sentence, result: SearchResult, single_site: bool = False) -> _Site | None:
    """The one site a sentence can be cited to, or None when that is not clear.

    With ``single_site`` a sentence the search attributes to more than one
    site is never cited to any of them, whatever it names.
    """
    sites = _attributed_sites(sentence, result)
    if not sites:
        # Lengths and counts only: the name is the model's text.
        logger.info("Dropped a price from a site named in %d characters: "
                    "not attributed to a page by the search", len(sentence.site))
        return None
    if len(sites) == 1:
        written = _written_site(sentence.site)
        if written is not None and not _same_site(written, sites[0].domain):
            # The sentence says which site the price is on, and the search's page is on another:
            # the page is where the price was read about, not where it is listed.
            logger.info("Dropped a price from a site named in %d characters: "
                        "it names a site other than the one the search attributes it to", len(sentence.site))
            return None
        return sites[0]
    named = [site for site in sites if _names_site(sentence.site, site.domain)]
    if single_site or len(named) != 1:
        logger.info(
            "Dropped a price from a site named in %d characters: "
            "attributed to %d sites, and %d of them match its name",
            len(sentence.site), len(sites), len(named),
        )
        return None
    return named[0]


def _source_type(domain: str, line: EstimateLine) -> SourceType:
    if any(domain == gsa or domain.endswith("." + gsa) for gsa in _GSA_SITES):
        return SourceType.GSA_ADVANTAGE
    if line.manufacturer and _names_site(line.manufacturer, domain):
        return SourceType.MANUFACTURER_LIST
    return SourceType.COMMERCIAL_CATALOG


def _front_page(citation: SearchCitation) -> str:
    return f"https://{citation.domain.lower()}/"


def _reference(site: _Site) -> str:
    """The address to store: the page the search used, or failing that its site."""
    resolved = resolve_redirect(site.citation.uri) if site.citation.uri else None
    resolved_domain = _domain(resolved)
    if resolved is None or resolved_domain is None:
        return _front_page(site.citation)
    return resolved if _same_site(resolved_domain, site.domain) else _front_page(site.citation)


def build_sources(
    result: SearchResult,
    context: ResearchContext,
    *,
    line: EstimateLine,
    today: date | None = None,
    single_site: bool = False,
    named_only: bool = False,
    naming: bool = False,
) -> list[PriceSource]:
    """Validated agent-found sources for ``line`` from one search reply, in reply order.

    ``single_site`` leaves out a price the search attributes to more than one
    site, instead of citing it to the one its sentence names: for a caller to
    whom the site a price is on is the whole finding.

    ``named_only`` leaves out a price whose sentence names nobody that can be
    seen, instead of keeping it under its site: for a caller that goes by
    whose price the model says it is, to whom the site is not a name.

    ``naming`` reads a sentence that names the product it prices, and keeps
    the product on the source (PriceSource.priced_product): for an item that
    is only described (described_only), whose prompt asks for that form.
    """
    as_of_date = (today or datetime.now().astimezone().date()).isoformat()
    sources: list[PriceSource] = []
    seen: list[str] = []
    for sentence in _price_sentences(result.text, naming)[:MAX_SENTENCES]:
        if len(sources) == MAX_SOURCES:
            break
        site = _cited_site(sentence, result, single_site)
        if site is None:
            continue
        if not sells(site.domain):
            # By the kind of site only: the name is the model's text.
            logger.info("Dropped a price from a site named in %d characters: the site does not sell", len(sentence.site))
            continue
        if any(_is_vendor(vendor, sentence.site, site.domain) for vendor in context.vendor_names):
            continue
        if any(_same_site(site.domain, domain) for domain in seen):
            continue
        try:
            source = PriceSource(
                id=uuid4().hex[:12],
                found_by="agent",
                source_type=_source_type(site.domain, line),
                # The name is the model's text and is stored: nothing that cannot be seen, and
                # no marker of a block. A name of nothing else is no name: the source is then
                # known by its site, which the search vouches for, as a source is shown
                # wherever its site does not bear its name.
                name=(clean(sentence.site, MAX_NAME_LENGTH, normalise=False)
                      or ("" if named_only else clean(site.domain, MAX_NAME_LENGTH, normalise=False))),
                reference=_front_page(site.citation),
                unit_price=_amount(sentence.price),
                as_of_date=as_of_date,
                # The model's text, stored and shown: cleaned as the name is.
                priced_product=_product(sentence.product),
            )
        except ValidationError as e:
            # A price that is none, or no name and no site to know the source by. By the
            # name's length and the kind of fault: the name is the model's text.
            logger.info("Dropped a price from a site named in %d characters: it could not be kept as a source (%s)",
                        len(sentence.site), error_detail(e))
            continue
        # Looked up last: no request is made for a sentence that is dropped.
        source.reference = _reference(site)
        own = source.source_type != SourceType.COMMERCIAL_CATALOG
        if is_article(source.reference, own=own) or is_article(f"https://{site.domain}/", own=own):
            logger.info("Dropped a price from a site named in %d characters: its page is an article, not a listing",
                        len(sentence.site))
            continue
        sources.append(source)
        seen.append(site.domain)
    return sources
