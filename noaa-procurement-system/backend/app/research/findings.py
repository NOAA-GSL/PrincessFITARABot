"""Turn a search-grounded reply into validated price sources.

The model reports prices as JSON in its reply text. A price is kept only when
it is cited to a site the search really returned, so the model cannot credit a
price to a page it never saw. This is a site-level check: nothing opens the
page to confirm the price on it.
"""
import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import ValidationError

from app.llm.base import SearchCitation, SearchResult
from app.models.estimate import PriceSource, SourceType

logger = logging.getLogger(__name__)

MAX_SOURCES = 3
MAX_NOTE_LENGTH = 200
MAX_NAME_LENGTH = 120
# Vertex reports each cited page as a redirect through this host.
GROUNDING_REDIRECT_HOST = "vertexaisearch.cloud.google.com"
# Only the start of a reply is read, and only a few redirects are looked up for
# each source, so a long or hostile reply cannot cause many requests.
MAX_CANDIDATES = 10
MAX_REDIRECT_LOOKUPS = 3

_COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|corp|corporation|co|company)\b\.?", re.IGNORECASE
)
_SOURCE_TYPES = {t.value for t in SourceType}
_JSON_FENCE = re.compile(r"```json\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_UNSAFE_IN_URL = re.compile(r"[\s\\\x00-\x1f\x7f]")


class UnreadableReply(ValueError):
    """The reply did not contain a JSON array of candidates."""


@dataclass
class ResearchContext:
    """What research needs to know beyond the line itself."""
    # The vendor whose quote supplied the items. Never an independent source.
    vendor_name: str | None = None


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


def _candidate_list(text: str) -> list[dict] | None:
    """The first JSON array in ``text`` whose items are all objects."""
    decoder = json.JSONDecoder()
    start = text.find("[")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, list) and all(isinstance(item, dict) for item in value):
            return value
        start = text.find("[", start + 1)
    return None


def parse_candidates(text: str) -> list[dict]:
    """Extract the JSON array of candidates from the reply text.

    A fenced ``json`` block is read first. Otherwise the reply is scanned, so
    brackets in the surrounding prose ("see [1]") do not hide the array.
    """
    fenced = _JSON_FENCE.search(text)
    candidates = _candidate_list(fenced.group(1)) if fenced else None
    if candidates is None:
        candidates = _candidate_list(text)
    if candidates is None:
        raise UnreadableReply("no JSON array of candidates in the reply")
    return candidates


def _domain(url: object) -> str | None:
    host = _web_host(url)
    # A bare label ("com", "localhost") is not a site.
    if host is None or "." not in host:
        return None
    return host.removeprefix("www.")


def _same_site(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _same_page(a: str, b: str) -> bool:
    """Whether two addresses name one page, ignoring scheme, www and a trailing slash."""
    def key(url: str) -> tuple[str | None, str, str]:
        parts = urlsplit(url)
        return _domain(url), parts.path.rstrip("/"), parts.query

    return _domain(a) is not None and key(a) == key(b)


def _reference(url: str, domain: str, citations: list[SearchCitation]) -> str:
    """The address to store for a kept candidate.

    The page the search returned is better than the address the model typed,
    but only when it is known to be the same page: the site was cited once, or
    one of its cited pages is the model's address.
    """
    uris = list(dict.fromkeys(c.uri for c in citations))
    cited_once = len(uris) == 1
    for uri in [u for u in uris if u][:MAX_REDIRECT_LOOKUPS]:
        resolved = resolve_redirect(uri)
        resolved_domain = _domain(resolved)
        if resolved is None or resolved_domain is None or not _same_site(resolved_domain, domain):
            continue
        if cited_once or _same_page(resolved, url):
            return resolved
    return url


def _compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _COMPANY_SUFFIXES.sub("", name.lower()))


def _is_vendor(vendor_name: str | None, source_name: str, domain: str) -> bool:
    vendor = _compact(vendor_name or "")
    if len(vendor) < 3:
        return False
    source = _compact(source_name)
    # "cdw" from cdw.com, "gsaadvantage" from gsaadvantage.gov
    site = re.sub(r"[^a-z0-9]", "", domain.rsplit(".", 1)[0])
    return (
        (len(source) >= 3 and (source in vendor or vendor in source))
        or (len(site) >= 3 and (site in vendor or vendor in site))
    )


def _price(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace("$", "").replace(",", "").strip())
        except ValueError:
            return None
    return None


def build_sources(
    result: SearchResult, context: ResearchContext, *, today: date | None = None
) -> list[PriceSource]:
    """Validated agent-found sources from one search reply, best first."""
    cited: dict[str, list[SearchCitation]] = {}
    for citation in result.citations:
        if citation.domain:
            cited.setdefault(citation.domain.lower().removeprefix("www."), []).append(citation)
    as_of_date = (today or datetime.now().astimezone().date()).isoformat()
    sources: list[PriceSource] = []
    seen: list[str] = []
    for candidate in parse_candidates(result.text)[:MAX_CANDIDATES]:
        if len(sources) == MAX_SOURCES:
            break
        url = candidate.get("url")
        url = url.strip() if isinstance(url, str) else None
        domain = _domain(url)
        name = str(candidate.get("source_name") or domain or "").strip()
        price = _price(candidate.get("unit_price"))
        if url is None or domain is None or price is None or not name:
            continue
        citations = [c for d, found in cited.items() if _same_site(domain, d) for c in found]
        if not citations:
            logger.info("Dropped a price cited to %s: the search did not return it", domain)
            continue
        if _is_vendor(context.vendor_name, name, domain):
            continue
        if any(_same_site(domain, d) for d in seen):
            continue

        source_type = candidate.get("source_type")
        note = candidate.get("note")
        try:
            source = PriceSource(
                id=uuid4().hex[:12],
                found_by="agent",
                source_type=(
                    source_type
                    if isinstance(source_type, str) and source_type in _SOURCE_TYPES
                    else "other"
                ),
                name=name[:MAX_NAME_LENGTH],
                reference=url,
                unit_price=price,
                as_of_date=as_of_date,
                note=str(note)[:MAX_NOTE_LENGTH] if note else None,
            )
        except ValidationError:
            continue
        # Looked up last: no request is made for a candidate that is dropped.
        source.reference = _reference(url, domain, citations)
        sources.append(source)
        seen.append(domain)
    return sources
