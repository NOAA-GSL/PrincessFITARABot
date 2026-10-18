"""SAM.gov Entity API client.

Looks a company up by legal business name and by "doing business as" name,
active registrations only, and decides whether exactly one registration is
that company. Documentation: https://open.gsa.gov/api/entity-api/ (verified
2026-10-18). The key goes in the query string, so httpx's request log (which
prints URLs) is kept at WARNING and errors are reported by status code only.
"""
import logging
import re
import time

import httpx

from app.config import get_settings
from app.models.sourcing import SamEntity, SamFinding

logger = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and the URL carries the API key.
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE_URL = "https://api.sam.gov/entity-information/v4/entities"
TIMEOUT_SECONDS = 15
CACHE_SECONDS = 24 * 60 * 60
MAX_CANDIDATES = 3

NOT_CONFIGURED = "SAM is not configured; check at sam.gov."
KEY_REFUSED = "The SAM API key was refused."
LIMIT_REACHED = "SAM's daily limit was reached."
UNREACHABLE = "SAM could not be reached."

_SUFFIXES = {"inc", "incorporated", "llc", "corp", "corporation", "co", "company", "ltd", "limited"}


class SamError(Exception):
    """A lookup that could not be answered. ``note`` is safe to show and store."""

    def __init__(self, note: str) -> None:
        super().__init__(note)
        self.note = note


def normalise(name: str) -> str:
    """Case-folded words with punctuation and trailing company suffixes removed."""
    words = re.sub(r"[^a-z0-9]+", " ", name.casefold()).split()
    while len(words) > 1 and words[-1] in _SUFFIXES:
        words.pop()
    # "L.L.C." splits into single letters; drop a trailing l l c as well.
    if len(words) > 3 and words[-3:] == ["l", "l", "c"]:
        words = words[:-3]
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
        entities.append(SamEntity(
            legal_name=name,
            dba_name=dba if isinstance(dba, str) and dba else None,
            uei=uei,
            registration_status=reg.get("registrationStatus"),
            expiration_date=reg.get("registrationExpirationDate"),
            small_naics=_small_naics(record),
        ))
    return entities


def match(name: str, entities: list[SamEntity]) -> SamFinding:
    """Decide what the registrations found for ``name`` mean."""
    unique = list({e.uei: e for e in entities}.values())
    target = normalise(name)
    exact = [
        e for e in unique
        if target in (normalise(e.legal_name), normalise(e.dba_name or ""))
    ]
    if len(exact) == 1:
        return SamFinding(match="registered", candidates=exact)
    if exact:
        return SamFinding(match="ambiguous", candidates=exact[:MAX_CANDIDATES])
    if unique:
        return SamFinding(match="ambiguous", candidates=unique[:MAX_CANDIDATES])
    return SamFinding(match="not_found")


class SamClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient | None = None) -> None:
        self._key = api_key
        self._http = http or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
        self._cache: dict[str, tuple[float, SamFinding]] = {}

    async def _search(self, param: str, name: str) -> list[SamEntity]:
        params = {
            "api_key": self._key,
            param: name,
            "registrationStatus": "A",
            "includeSections": "entityRegistration,assertions",
        }
        try:
            response = await self._http.get(BASE_URL, params=params)
        except httpx.HTTPError as e:
            # The exception text can carry the URL, and so the key.
            logger.warning("SAM request failed: %s", type(e).__name__)
            raise SamError(UNREACHABLE) from None
        if response.status_code in (401, 403):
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

    async def lookup(self, name: str) -> SamFinding:
        """Find ``name`` among active SAM registrations. Raises SamError."""
        key = normalise(name)
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        entities = await self._search("legalBusinessName", name)
        entities += await self._search("dbaName", name)
        finding = match(name, entities)
        self._cache[key] = (time.monotonic(), finding)
        return finding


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
