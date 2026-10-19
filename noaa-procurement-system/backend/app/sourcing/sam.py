"""SAM.gov Entity API client.

Looks a company up by legal business name and by "doing business as" name,
active registrations only, and decides whether exactly one registration is
that company. Documentation: https://open.gsa.gov/api/entity-api/. Verified
live 2026-10-18: the response paths entityRegistration.{legalBusinessName,
dbaName, ueiSAM, registrationStatus, registrationExpirationDate} and
assertions.goodsAndServices.naicsList[].{naicsCode, sbaSmallBusiness (Y/N)}
are as parsed here; the key goes in the X-Api-Key header; a missing or
invalid key is answered with an empty HTTP 404. Search terms are the
normalised name, which recalls more than punctuation and suffixes do. As
defence in depth a filter on the httpx logger rewrites ``api_key=...`` to
``api_key=REDACTED`` in every record, and errors are reported by status code
or exception type only.
"""
import logging
import re
import time
import unicodedata

import httpx
from pydantic import ValidationError

from app.config import get_settings
from app.models.sourcing import SamEntity, SamFinding

logger = logging.getLogger(__name__)


class _RedactApiKey(logging.Filter):
    """httpx logs every request URL at INFO, and the URL carries the API key."""

    _pattern = re.compile(r"(api_key=)[^&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "api_key=" in message:
            record.msg = self._pattern.sub(r"\1REDACTED", message)
            record.args = None
        return True


_httpx_logger = logging.getLogger("httpx")
if not any(isinstance(f, _RedactApiKey) for f in _httpx_logger.filters):
    _httpx_logger.addFilter(_RedactApiKey())

BASE_URL = "https://api.sam.gov/entity-information/v4/entities"
TIMEOUT_SECONDS = 15
CACHE_SECONDS = 24 * 60 * 60
MAX_CANDIDATES = 3
MAX_CACHE_ENTRIES = 1000

NOT_CONFIGURED = "SAM is not configured; check at sam.gov."
KEY_REFUSED = "The SAM API key was refused."
LIMIT_REACHED = "SAM's daily limit was reached."
UNREACHABLE = "SAM could not be reached."

_SUFFIXES = {"inc", "incorporated", "llc", "corp", "corporation", "co", "company", "ltd", "limited",
             "lp", "llp", "pllc", "plc", "gmbh", "ag", "sa"}


class SamError(Exception):
    """A lookup that could not be answered. ``note`` is safe to show and store."""

    def __init__(self, note: str) -> None:
        super().__init__(note)
        self.note = note


def normalise(name: str) -> str:
    """Case-folded words with punctuation and trailing company suffixes removed."""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    words = re.sub(r"[^a-z0-9]+", " ", plain).split()
    while len(words) > 1:
        if words[-1] in _SUFFIXES:
            words.pop()
        elif len(words) > 3 and words[-3:] == ["l", "l", "c"]:
            # "L.L.C." splits into single letters.
            del words[-3:]
        else:
            break
    return " ".join(words)


def _small_naics(record: dict) -> list[str]:
    goods = ((record.get("assertions") or {}).get("goodsAndServices") or {})
    codes = []
    for entry in goods.get("naicsList") or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("sbaSmallBusiness", "")).strip().upper() in ("Y", "YES", "TRUE"):
            codes.append(str(entry.get("naicsCode", "")).strip())
    return [c for c in codes if c]


def parse_entities(payload: object) -> list[SamEntity]:
    """The usable registrations in a search response. Malformed records are skipped."""
    records = payload.get("entityData") if isinstance(payload, dict) else None
    entities: list[SamEntity] = []
    for record in records or []:
        if not isinstance(record, dict):
            continue
        reg = record.get("entityRegistration") or {}
        uei, name = reg.get("ueiSAM"), reg.get("legalBusinessName")
        if not isinstance(uei, str) or not uei or not isinstance(name, str) or not name:
            continue
        dba = reg.get("dbaName")
        try:
            entities.append(SamEntity(
                legal_name=name,
                dba_name=dba if isinstance(dba, str) and dba else None,
                uei=uei,
                registration_status=reg.get("registrationStatus"),
                expiration_date=reg.get("registrationExpirationDate"),
                small_naics=_small_naics(record),
            ))
        except ValidationError:
            logger.warning("Skipped a malformed SAM record")
    return entities


def match(name: str, entities: list[SamEntity]) -> SamFinding:
    """Decide what the registrations found for ``name`` mean."""
    target = normalise(name)
    if not target:
        return SamFinding(match="not_found")
    unique = list({e.uei: e for e in entities}.values())
    legal = [e for e in unique if normalise(e.legal_name) == target]
    dba = [e for e in unique if e not in legal and e.dba_name and normalise(e.dba_name) == target]
    # A DBA name is not an identity: "registered" needs exactly one legal-name
    # match and no other entity that could equally be the company.
    if len(legal) == 1 and not dba:
        return SamFinding(match="registered", candidates=legal)
    if unique:
        wanted = set(target.split())

        def rank(e: SamEntity) -> tuple[bool, int]:
            words = normalise(e.legal_name)
            return (not words.startswith(target), -len(wanted & set(words.split())))

        exact = legal + dba
        partial = sorted((e for e in unique if e not in exact), key=rank)
        return SamFinding(match="ambiguous", candidates=(exact + partial)[:MAX_CANDIDATES])
    return SamFinding(match="not_found")


class SamClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient | None = None) -> None:
        self._key = api_key
        # None means a client per lookup: an AsyncClient must not be shared
        # across event loops, and each background run may have its own.
        self._http = http
        self._cache: dict[str, tuple[float, SamFinding]] = {}

    async def _search(self, http: httpx.AsyncClient, param: str, name: str) -> list[SamEntity]:
        params = {
            param: name,
            "registrationStatus": "A",
            "includeSections": "entityRegistration,assertions",
        }
        try:
            response = await http.get(BASE_URL, params=params, headers={"X-Api-Key": self._key})
        except Exception as e:
            # The exception text can carry the URL, and so the key. Anything
            # that is not an httpx error is a bug, not an outage.
            level = logging.WARNING if isinstance(e, httpx.HTTPError) else logging.ERROR
            logger.log(level, "SAM request failed: %s", type(e).__name__)
            raise SamError(UNREACHABLE) from None
        if response.status_code in (401, 403, 404):
            logger.warning("SAM refused the API key (HTTP %s)", response.status_code)
            raise SamError(KEY_REFUSED)
        if response.status_code == 429:
            logger.warning("SAM rate limit reached (HTTP 429)")
            raise SamError(LIMIT_REACHED)
        if response.status_code >= 400:
            logger.warning("SAM answered HTTP %s", response.status_code)
            raise SamError(UNREACHABLE)
        try:
            return parse_entities(response.json())
        except ValueError:
            logger.warning("SAM answered with something that is not JSON")
            raise SamError(UNREACHABLE) from None

    async def lookup(self, name: str, *, fresh: bool = False) -> SamFinding:
        """Find ``name`` among active SAM registrations. Raises SamError.

        ``fresh`` asks SAM even when the answer is cached, and caches the new one.
        """
        key = normalise(name)
        if not key:
            return SamFinding(match="not_found")
        cached = None if fresh else self._cache.get(key)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        if self._http is not None:
            entities = await self._search_both(self._http, name)
        else:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
                entities = await self._search_both(http, name)
        finding = match(name, entities)
        self._remember(key, finding)
        return finding

    async def _search_both(self, http: httpx.AsyncClient, name: str) -> list[SamEntity]:
        term = normalise(name)
        entities = await self._search(http, "legalBusinessName", term)
        return entities + await self._search(http, "dbaName", term)

    def _remember(self, key: str, finding: SamFinding) -> None:
        now = time.monotonic()
        for k in [k for k, (at, _) in self._cache.items() if now - at >= CACHE_SECONDS]:
            del self._cache[k]
        self._cache.pop(key, None)
        self._cache[key] = (now, finding)
        while len(self._cache) > MAX_CACHE_ENTRIES:
            del self._cache[next(iter(self._cache))]


_client: SamClient | None = None


def configured_client() -> SamClient | None:
    """The shared SAM client, or None when no API key is configured."""
    global _client
    key = get_settings().SAM_API_KEY
    if not key:
        return None
    if _client is None or _client._key != key:
        _client = SamClient(key)
    return _client


def get_client() -> SamClient | None:
    """What the routes call. Tests replace this one; configured_client stays real."""
    return configured_client()
