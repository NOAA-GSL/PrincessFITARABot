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

from app.llm.base import SearchResult
from app.models.estimate import PriceSource, SourceType

logger = logging.getLogger(__name__)

MAX_SOURCES = 3
MAX_NOTE_LENGTH = 200
MAX_NAME_LENGTH = 120
# Vertex reports each cited page as a redirect through this host.
GROUNDING_REDIRECT_HOST = "vertexaisearch.cloud.google.com"

_COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|corp|corporation|co|company)\b\.?", re.IGNORECASE
)
_SOURCE_TYPES = {t.value for t in SourceType}


class UnreadableReply(ValueError):
    """The reply did not contain a JSON array of candidates."""


@dataclass
class ResearchContext:
    """What research needs to know beyond the line itself."""
    # The vendor whose quote supplied the items. Never an independent source.
    vendor_name: str | None = None


def resolve_redirect(uri: str) -> str | None:
    """Return the page a grounding redirect points to, or None.

    Only the grounding host is ever contacted, and the redirect is not followed.
    """
    if urlsplit(uri).hostname != GROUNDING_REDIRECT_HOST:
        return None
    try:
        response = httpx.get(uri, follow_redirects=False, timeout=5.0)
    except httpx.HTTPError:
        return None
    location = response.headers.get("location", "")
    if response.is_redirect and location.startswith(("http://", "https://")):
        return location
    return None


def parse_candidates(text: str) -> list[dict]:
    """Extract the JSON array of candidates from the reply text."""
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        raise UnreadableReply("no JSON array in the reply")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise UnreadableReply(str(e)) from e
    if not isinstance(data, list):
        raise UnreadableReply("the reply is not a JSON array")
    return [item for item in data if isinstance(item, dict)]


def _domain(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.hostname.lower().removeprefix("www.")


def _same_site(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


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
    cited = {
        c.domain.lower().removeprefix("www."): c for c in result.citations if c.domain
    }
    sources: list[PriceSource] = []
    seen: list[str] = []
    for candidate in parse_candidates(result.text):
        if len(sources) == MAX_SOURCES:
            break
        url = candidate.get("url")
        domain = _domain(url)
        name = str(candidate.get("source_name") or domain or "").strip()
        price = _price(candidate.get("unit_price"))
        if domain is None or price is None or not name:
            continue
        citation = next((c for d, c in cited.items() if _same_site(domain, d)), None)
        if citation is None:
            logger.info("Dropped a price cited to %s: the search did not return it", domain)
            continue
        if _is_vendor(context.vendor_name, name, domain):
            continue
        if any(_same_site(domain, d) for d in seen):
            continue

        # Prefer the page the search returned over the address the model typed.
        resolved = resolve_redirect(citation.uri) if citation.uri else None
        resolved_domain = _domain(resolved)
        reference = resolved if resolved_domain and _same_site(resolved_domain, domain) else url

        source_type = candidate.get("source_type")
        note = candidate.get("note")
        try:
            source = PriceSource(
                id=uuid4().hex[:12],
                found_by="agent",
                source_type=source_type if source_type in _SOURCE_TYPES else "other",
                name=name[:MAX_NAME_LENGTH],
                reference=reference,
                unit_price=price,
                as_of_date=(today or datetime.now().astimezone().date()).isoformat(),
                note=str(note)[:MAX_NOTE_LENGTH] if note else None,
            )
        except ValidationError:
            continue
        sources.append(source)
        seen.append(domain)
    return sources
