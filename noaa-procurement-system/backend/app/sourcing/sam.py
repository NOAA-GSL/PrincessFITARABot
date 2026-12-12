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

"Prepare this purchase" asks one thing more of a registration: what the
entity represents for Section 889 (``lookup_representation``). Verified live
2026-12-09: with ``includeSections=entityRegistration,repsAndCerts`` the
answer holds repsAndCerts.certifications.fARResponses[], each {provisionId,
listOfAnswers[]}; the provision is "FAR 52.204-26", with two answers,
``section`` "52.204-26.c.1" (does the entity provide covered
telecommunications equipment or services) and "52.204-26.c.2" (does it use
them), ``answerText`` "Yes" or "No"; entityRegistration.exclusionStatusFlag
is "Y" or "N". repsAndCerts.pdfLinks carries a placeholder for the key and
is never read. The sourcing checks do not ask for that section, and what
they store is unchanged.

The same lookup asks for ``coreData`` as well, for one field of it: the web
address the entity gave for itself. Verified live 2026-12-11 (one lookup,
both searches, ``includeSections=entityRegistration,coreData,repsAndCerts``):
the field is coreData.entityInformation.entityURL, a string such as
"http://www.example.com"; ``totalRecords`` is a whole number beside
``entityData``; and a search that matches nothing is answered with HTTP 200,
``totalRecords`` 0 and an empty list under ``entityData``. Nothing else of
``coreData`` (addresses, dates, business types) is read or kept.

A representation is what a compliance answer may rest on, so that lookup
takes nothing for granted that the sourcing lookup does: SAM's
``totalRecords`` must say, for both searches, that the registrations sent
are all it holds (NOT verified live: how SAM answers a name with more
registrations than one answer holds, that is how many it sends at once and
that ``totalRecords`` then counts every match; no further page is asked
for, a lookup staying at two requests); every record sent must be readable; the answer
must hold a list under ``entityData``; and nothing is answered from a cache.
"""
import logging
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal, TypeVar

import httpx
from pydantic import ValidationError

from app.config import get_settings
from app.models.sourcing import (
    SamEntity,
    SamFinding,
    SamMatch,
    SamRepresentation,
    SamRepresentationFinding,
)

logger = logging.getLogger(__name__)
E = TypeVar("E", bound=SamEntity)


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

# What a lookup asks SAM to send: the sourcing checks, and the Section 889 representation.
SOURCING_SECTIONS = "entityRegistration,assertions"
REPRESENTATION_SECTIONS = "entityRegistration,coreData,repsAndCerts"
# The provision an entity answers for Section 889, and where its two answers stand.
SEC889_PROVISION = "far 52.204-26"
SEC889_PROVIDES, SEC889_USES = "52.204-26.c.1", "52.204-26.c.2"
# From this many days before SAM_API_KEY_EXPIRES the key is said to need renewing.
KEY_EXPIRY_WARNING_DAYS = 14

NOT_CONFIGURED = "SAM is not configured; check at sam.gov."
KEY_REFUSED = "The SAM API key was refused."
LIMIT_REACHED = "SAM's daily limit was reached."
UNREACHABLE = "SAM could not be reached."
# Only the representation lookup says this of a 404; to the sourcing lookup it is a refused key, as
# SAM was seen to answer one (see above), though an address SAM does not know is answered the same.
NO_SUCH_ADDRESS = "SAM answered HTTP 404."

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


def _yes_no(value: object, yes: str, no: str) -> bool | None:
    """``value`` as SAM writes a yes or a no; None for anything else."""
    text = value.strip().casefold() if isinstance(value, str) else None
    return True if text == yes else False if text == no else None


def _sec889_answers(record: dict) -> tuple[bool | None, bool | None]:
    """What the entity answered to FAR 52.204-26: (provides, uses). None for an answer that cannot be read.

    An answer is read only when it is there once, or every time the same:
    one given as "Yes" in one place and "No" in another is not read.
    """
    reps = record.get("repsAndCerts")
    certifications = reps.get("certifications") if isinstance(reps, dict) else None
    responses = certifications.get("fARResponses") if isinstance(certifications, dict) else None
    given: dict[str, set[bool | None]] = {SEC889_PROVIDES: set(), SEC889_USES: set()}
    for response in responses if isinstance(responses, list) else []:
        if not isinstance(response, dict) or not isinstance(response.get("provisionId"), str):
            continue
        if response["provisionId"].strip().casefold() != SEC889_PROVISION:
            continue
        listed = response.get("listOfAnswers")
        for answer in listed if isinstance(listed, list) else []:
            section = answer.get("section") if isinstance(answer, dict) else None
            if isinstance(section, str) and section.strip().casefold() in given:
                given[section.strip().casefold()].add(_yes_no(answer.get("answerText"), "yes", "no"))
    provides, uses = (next(iter(said)) if len(said) == 1 else None for said in given.values())
    return provides, uses


def _website(record: dict) -> str | None:
    """The web address the entity gave for itself, as SAM holds it, or None when it gave no text for one."""
    core = record.get("coreData")
    information = core.get("entityInformation") if isinstance(core, dict) else None
    address = information.get("entityURL") if isinstance(information, dict) else None
    return address if isinstance(address, str) and address.strip() else None


def _representation(record: dict) -> dict[str, bool | str | None]:
    """What a registration says for Section 889, and its website, for a lookup that asked for them."""
    reg = record.get("entityRegistration") or {}
    provides, uses = _sec889_answers(record)
    return {"provides_covered_telecom": provides, "uses_covered_telecom": uses,
            "excluded": _yes_no(reg.get("exclusionStatusFlag"), "y", "n"), "website": _website(record)}


def _entity(record: object, kind: type[E], more: Callable[[dict], dict[str, object]] | None = None) -> E | None:
    """One record of a search response as a registration, or None for one that cannot be read as one."""
    if not isinstance(record, dict):
        return None
    reg = record.get("entityRegistration") or {}
    if not isinstance(reg, dict):
        return None
    uei, name = reg.get("ueiSAM"), reg.get("legalBusinessName")
    if not isinstance(uei, str) or not uei or not isinstance(name, str) or not name:
        return None
    dba = reg.get("dbaName")
    try:
        return kind(
            legal_name=name,
            dba_name=dba if isinstance(dba, str) and dba else None,
            uei=uei,
            registration_status=reg.get("registrationStatus"),
            expiration_date=reg.get("registrationExpirationDate"),
            small_naics=_small_naics(record),
            **(more(record) if more else {}),
        )
    except ValidationError:
        logger.warning("Skipped a malformed SAM record")
        return None


def parse_entities(payload: object) -> list[SamEntity]:
    """The usable registrations in a search response. Malformed records are skipped."""
    records = payload.get("entityData") if isinstance(payload, dict) else None
    return [entity for entity in (_entity(record, SamEntity) for record in records or []) if entity is not None]


RepresentationCount = Literal["all", "more", "miscounted", "uncounted"]


@dataclass(frozen=True)
class RepresentationsRead:
    """One search of the representation lookup: what was read, and whether that is all SAM holds.

    ``unread`` when a record SAM sent could not be read as a registration.
    ``count`` is "all" when SAM's ``totalRecords`` is the number of records
    it sent, "more" when it is greater, "miscounted" when it is less (a
    count that contradicts what came with it counts nothing), and
    "uncounted" when it is missing or no count (a whole number, zero or
    more).
    """
    entities: list[SamRepresentation]
    unread: bool
    count: RepresentationCount


def read_representations(payload: object) -> RepresentationsRead:
    """What a search response holds, each registration with what it says for Section 889.

    Raises SamError when the answer holds no list of registrations: that is
    not an answer that none is registered.
    """
    records = payload.get("entityData") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        logger.warning("SAM answered with no list of registrations")
        raise SamError(UNREACHABLE)
    total = payload.get("totalRecords")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        count: RepresentationCount = "uncounted"
    else:
        count = "more" if total > len(records) else "all" if total == len(records) else "miscounted"
    read = [_entity(record, SamRepresentation, _representation) for record in records]
    entities = [entity for entity in read if entity is not None]
    return RepresentationsRead(entities, len(entities) < len(records), count)


def _decide(name: str, entities: list[E]) -> tuple[SamMatch, list[E]]:
    target = normalise(name)
    if not target:
        return "not_found", []
    unique = list({e.uei: e for e in entities}.values())
    legal = [e for e in unique if normalise(e.legal_name) == target]
    dba = [e for e in unique if e not in legal and e.dba_name and normalise(e.dba_name) == target]
    # A DBA name is not an identity: "registered" needs exactly one legal-name
    # match and no other entity that could equally be the company.
    if len(legal) == 1 and not dba:
        return "registered", legal
    if unique:
        wanted = set(target.split())

        def rank(e: SamEntity) -> tuple[bool, int]:
            words = normalise(e.legal_name)
            return (not words.startswith(target), -len(wanted & set(words.split())))

        exact = legal + dba
        partial = sorted((e for e in unique if e not in exact), key=rank)
        return "ambiguous", (exact + partial)[:MAX_CANDIDATES]
    return "not_found", []


def match(name: str, entities: list[SamEntity]) -> SamFinding:
    """Decide what the registrations found for ``name`` mean."""
    found, candidates = _decide(name, entities)
    return SamFinding(match=found, candidates=candidates)


def match_representation(name: str, searches: list[RepresentationsRead]) -> SamRepresentationFinding:
    """As ``match``, by the same rule, for registrations read with their representations.

    The rule is put only to a reading known to be whole: when SAM holds
    more than it sent for either search, gave no count for one or a count
    below what it sent, or sent a record that could not be read, that is
    the finding, and it has no candidates, for one that was not read may be
    the vendor's as well. Two records with one identifier that do not say
    the same are a finding of their own ("conflicting"), without candidates
    either: which of them is the registration is not known, and the rule
    would keep the last and drop the other without a word.
    """
    for incomplete in ("more", "uncounted", "miscounted"):
        if any(search.count == incomplete for search in searches):
            return SamRepresentationFinding(match=incomplete)
    if any(search.unread for search in searches):
        return SamRepresentationFinding(match="unread")
    entities = [entity for search in searches for entity in search.entities]
    first: dict[str, SamRepresentation] = {}
    if any(first.setdefault(entity.uei, entity) != entity for entity in entities):
        return SamRepresentationFinding(match="conflicting")
    found, candidates = _decide(name, entities)
    return SamRepresentationFinding(match=found, candidates=candidates)


class SamClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient | None = None) -> None:
        self._key = api_key
        # None means a client per lookup: an AsyncClient must not be shared
        # across event loops, and each background run may have its own.
        self._http = http
        # Of the sourcing lookup only: a representation is read each time it is asked for.
        self._cache: dict[str, tuple[float, SamFinding]] = {}

    async def _answer(self, http: httpx.AsyncClient, param: str, name: str, sections: str,
                      on_404: str = KEY_REFUSED) -> object:
        """What SAM answered to one search, as JSON. Raises SamError; ``on_404`` is the note for an HTTP 404."""
        params = {
            param: name,
            "registrationStatus": "A",
            "includeSections": sections,
        }
        try:
            response = await http.get(BASE_URL, params=params, headers={"X-Api-Key": self._key})
        except Exception as e:
            # The exception text can carry the URL, and so the key. Anything
            # that is not an httpx error is a bug, not an outage.
            level = logging.WARNING if isinstance(e, httpx.HTTPError) else logging.ERROR
            logger.log(level, "SAM request failed: %s", type(e).__name__)
            raise SamError(UNREACHABLE) from None
        if response.status_code == 404 and on_404 != KEY_REFUSED:
            logger.warning("SAM answered HTTP 404")
            raise SamError(on_404)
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
            return response.json()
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

    async def lookup_representation(self, name: str) -> SamRepresentationFinding:
        """As ``lookup``, with what each registration says for Section 889. Raises SamError.

        The same two searches, by the same normalised name and matched by
        the same rule, put only to a reading known to be whole (see
        ``match_representation``); the sections asked for differ. Nothing
        but the name is sent. Never cached: SAM is asked each time, twice,
        so that what is said of a registration is what SAM holds now.
        """
        term = normalise(name)
        if not term:
            return SamRepresentationFinding(match="not_found")
        if self._http is not None:
            searches = await self._read_both(self._http, term)
        else:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
                searches = await self._read_both(http, term)
        return match_representation(name, searches)

    async def _read_both(self, http: httpx.AsyncClient, term: str) -> list[RepresentationsRead]:
        return [read_representations(await self._answer(http, param, term, REPRESENTATION_SECTIONS, NO_SUCH_ADDRESS))
                for param in ("legalBusinessName", "dbaName")]

    async def _search(self, http: httpx.AsyncClient, param: str, name: str) -> list[SamEntity]:
        return parse_entities(await self._answer(http, param, name, SOURCING_SECTIONS))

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


@dataclass(frozen=True)
class KeyExpiry:
    """The SAM.gov key is about to expire, or has, by the date written in SAM_API_KEY_EXPIRES."""
    day: date
    past: bool

    @property
    def sentence(self) -> str:
        """For the log at startup. Only the date: nothing of the key."""
        when = "having expired" if self.past else "expiring"
        return (f"The SAM.gov API key is recorded as {when} on {self.day.isoformat()} "
                "(SAM_API_KEY_EXPIRES): it needs renewing.")


def today() -> date:
    """Today's date, by UTC: what the key's expiry date and a registration's are compared with."""
    return datetime.now(UTC).date()


def key_expiry(on: date | None = None) -> KeyExpiry | None:
    """What to say of the key's expiry date: within KEY_EXPIRY_WARNING_DAYS of it, or past it. Else None.

    By the setting alone, which a person keeps: SAM.gov is not asked, and
    nothing here knows whether the key it names was renewed.
    """
    day = get_settings().SAM_API_KEY_EXPIRES
    if day is None:
        return None
    on = on or today()
    if on > day:
        return KeyExpiry(day, True)
    return KeyExpiry(day, False) if day - on <= timedelta(days=KEY_EXPIRY_WARNING_DAYS) else None
