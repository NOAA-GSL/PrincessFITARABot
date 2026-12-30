"""The Section 889 step of a preparation: what the suggested vendor represents in SAM.gov.

No test here reaches SAM.gov: the client is the real one over a transport
that answers from the test, so what is sent, kept and said is the
application's own.
"""
import asyncio
import itertools
import json
import logging
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import get_args

import httpx
import pytest

import app.main  # noqa: F401  (the application's own logging levels: see the test of what is logged)
from app.config import get_settings
from app.models.sourcing import SamRepresentation, SamRepresentationFinding, SamRepresentationMatch
from app.preparation import runner, store, vendor
from app.preparation.models import Preparation, now_iso
from app.sourcing import sam
from tests.conftest import FakeAgentProvider, FillerSpy, grounded_reply
from tests.test_preparation.test_runner import (
    BRIEF,
    NOT_IT,
    READ,
    REF,
    answer_everything,
    mandatory_replies,
    notes,
    outcomes,
    run,
    write_intake,
    write_pending,
)
from tests.test_sourcing.test_sam_representation import (
    KEY,
    NO_CORE_DATA,
    PDF_LINKS,
    SECTIONS,
    answers,
    record,
    unreadable_records,
)

UEI = "ACME00000001"
# The day every test here is run on: the registrations of the tests expire on 2027-03-01.
TODAY = date(2026, 12, 11)
SAM_SOURCE = {"title": "SAM.gov entity record", "url": f"https://sam.gov/entity/{UEI}/coreData"}
BY_NAME = " It was matched to the suggested vendor by name only: check that it is the vendor."
# With the tick: the registration's website in SAM.gov is the site of the suggested source.
SAME_SITE = (" It was matched to the suggested vendor by name, and its website in SAM.gov, acme.com, is the site of "
             "the suggested source.")
ACTIVE = ("SAM.gov: Acme LLC (UEI ACME00000001) represents that it does not provide and does not use covered "
          "telecommunications equipment or services (FAR 52.204-26); SAM.gov lists its registration as active, "
          "expiring 2027-03-01")
CLEAN = ACTIVE + "." + SAME_SITE
NO_WEBSITE = (ACTIVE + "; SAM.gov lists no website for it that could be read, so the agent could not check that it "
              "is the vendor. The Section 889 answer is left for you to give.")


def another_site(listed: str, source: str = "acme.com") -> str:
    return (ACTIVE + f"; SAM.gov lists its website as {listed}, which is not the site of the suggested source "
            f"({source}). The Section 889 answer is left for you to give: check that it is the vendor.")
ATTENTION = " This needs the cardholder's attention before anything is bought from it."
LEFT = " The Section 889 answer is left for you to give."


def not_read(why: str, name: str = "Acme") -> str:
    return (f"The Section 889 representation of {name} could not be read from SAM.gov: {why}. "
            "The cardholder must get it from the vendor.")


class Sam:
    """The SAM client of a test: the real one, answered from here. ``seen`` holds every request it made."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, legal: list[dict] | None = None,
                 dba: list[dict] | None = None, *, status: int = 200, fails: Exception | None = None,
                 hangs: bool = False) -> None:
        self.seen: list[httpx.Request] = []
        self.cancelled = False

        async def handler(request: httpx.Request) -> httpx.Response:
            self.seen.append(request)
            if hangs:
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
            if fails:
                raise fails
            if status != 200:
                return httpx.Response(status, text=f"refused {KEY}")
            found = (legal or []) if "legalBusinessName" in request.url.params else (dba or [])
            return httpx.Response(200, json={"totalRecords": len(found), "entityData": found})

        self.client = sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        monkeypatch.setattr("app.sourcing.sam.get_client", lambda: self.client)

    @property
    def names(self) -> list[dict[str, str]]:
        return [dict(request.url.params) for request in self.seen]


@pytest.fixture(autouse=True)
def on_one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sam, "today", lambda: TODAY)


def sam_answering(monkeypatch: pytest.MonkeyPatch, legal: object, dba: object = None) -> None:
    """The SAM client of a test whose two searches are answered with these bodies, whatever they are."""
    none = {"totalRecords": 0, "entityData": []}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=legal if "legalBusinessName" in request.url.params else
                              none if dba is None else dba)

    client = sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: client)


@pytest.fixture
def ready_to_run(temp_output_dir: Path, example_defaults: Path) -> Path:
    write_intake(temp_output_dir)
    write_pending(temp_output_dir)
    return temp_output_dir


def one_vendor(provider: FakeAgentProvider, name: str = "Acme", site: str = "acme.com", read: dict = READ) -> None:
    """One open-market source prices the item, and no mandatory source does: it is the suggested vendor."""
    answer_everything(provider, read)
    mandatory_replies(provider)
    provider.replies["Thermal label printer"] = grounded_reply((name, site, 300.0))


def sec889_flags(prep: Preparation) -> list[str]:
    return [flag["text"] for flag in prep.result["flags"] if flag["kind"] == "sec889"]


def said_of_sam(prep: Preparation) -> list[str]:
    return [text for text in notes(prep) if "SAM.gov" in text]


def stored(output_dir: Path) -> str:
    """Everything the run left on disk, as text (the forms are not text, and are read as far as they are)."""
    return "".join(path.read_bytes().decode("utf-8", "replace")
                   for path in sorted(Path(output_dir).rglob("*")) if path.is_file())


# ── a clean single match ─────────────────────────────────────────────────────

async def test_a_vendor_that_answers_no_twice_is_noted_cited_and_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    one_vendor(preparing)
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    with caplog.at_level(logging.DEBUG):
        prep = await run(ready_to_run)
    result = prep.result
    assert result["answers"]["sec889"] == "Yes"
    assert result["reasons"]["sec889"] == CLEAN
    assert said_of_sam(prep) == [CLEAN] and sec889_flags(prep) == []
    assert result["sources"] == [{"title": "Acme (acme.com)", "url": "https://acme.com/"}, SAM_SOURCE]
    assert [(s.step, s.outcome) for s in prep.steps] == [
        ("itemise", "ok"), ("read", "ok"), ("research", "ok"), ("mandatory", "no_answer"),
        ("vendor", "ok"), ("sec889", "ok"), ("reasonable", "ok"), ("forms", "ok")]
    # Only the vendor's name went out, as the client writes a name; the key went in a header.
    assert looked.names == [
        {"legalBusinessName": "acme", "registrationStatus": "A", "includeSections": SECTIONS},
        {"dbaName": "acme", "registrationStatus": "A", "includeSections": SECTIONS},
    ]
    assert all(not request.content for request in looked.seen)
    # Neither the key nor the links SAM sends (they hold a place for the key) is logged or stored.
    kept = stored(ready_to_run)
    for secret in (KEY, "api_key", "file-download", PDF_LINKS["farPDF"]):
        assert secret not in caplog.text and secret not in kept and secret not in json.dumps(result)
    assert UEI not in caplog.text


@pytest.mark.parametrize("level", [logging.INFO, logging.DEBUG], ids=["as the application logs", "everything"])
async def test_the_vendor_s_name_is_in_no_log_as_it_was_sent_to_sam(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture, level: int) -> None:
    """The HTTP client logs the address of each request it makes, and the name is in the address, as sent."""
    one_vendor(preparing, name="Zenith Labels", site="zenithlabels.com")
    looked = Sam(monkeypatch, [record("Zenith Labels LLC", UEI, website="https://zenithlabels.com")])
    with caplog.at_level(level):
        prep = await run(ready_to_run)
    assert prep.result["answers"]["sec889"] == "Yes"
    [sent, _] = [str(request.url) for request in looked.seen]
    assert "legalBusinessName=zenith" in sent
    logged = caplog.text.casefold()
    for told in ("zenith labels", "zenith+labels", "zenith%20labels", "legalbusinessname", "dbaname", "api.sam.gov",
                 UEI.casefold()):
        assert told not in logged, told


async def test_the_statement_and_the_forms_are_made_after_the_lookup_as_before(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["price_reasonable"] and prep.result["answers"]["vendor_website"] == "https://acme.com/"
    assert "SAM" not in prep.result["answers"]["price_reasonable"]
    assert fake_filler.calls


# ── the registration's website and the suggested source's site ───────────────

def not_ticked(prep: Preparation) -> None:
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [] and outcomes(prep)["sec889"] == "ok"
    assert SAM_SOURCE in prep.result["sources"]


@pytest.mark.parametrize("website", [
    "http://www.acme.com", "https://www.acme.com", "acme.com", "www.acme.com", "WWW.ACME.COM", "HTTP://WWW.ACME.COM",
    "https://acme.com/", "http://acme.com./", "www.acme.com.", "acme.com/federal/contact?from=sam#top",
    "  http://www.acme.com  ", "https://acme.com:443/shop",
])
async def test_a_website_in_sam_that_is_the_source_s_site_however_it_was_typed_is_ticked_and_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        website: str) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, website=website)])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [CLEAN]
    assert prep.result["answers"]["sec889"] == "Yes" and prep.result["reasons"]["sec889"] == CLEAN
    assert "by name only" not in CLEAN and "check that it is the vendor" not in CLEAN


@pytest.mark.parametrize("source", ["cdwg.com", "www.cdwg.com"])
async def test_the_website_as_sam_was_seen_to_give_one_matches_a_source_on_that_site_with_or_without_www(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        source: str) -> None:
    one_vendor(preparing, name="CDW-G", site=source)
    looked = Sam(monkeypatch, [record("CDW G LLC", UEI, website="http://www.cdwg.com")])
    prep = await run(ready_to_run)
    assert len(looked.seen) == 2 and prep.result["answers"]["vendor_website"] == "https://cdwg.com/"
    assert prep.result["answers"]["sec889"] == "Yes"
    assert prep.result["reasons"]["sec889"].endswith(
        " It was matched to the suggested vendor by name, and its website in SAM.gov, cdwg.com, is the site of the "
        "suggested source.")


async def test_a_website_in_sam_at_a_subdomain_of_the_source_s_site_is_ticked_and_said_as_that(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A site and its subdomains are one source, as the price rows count them; the sentence says which is which."""
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, website="https://Federal.Shop.Acme.com/gov")])
    prep = await run(ready_to_run)
    said = (ACTIVE + ". It was matched to the suggested vendor by name, and its website in SAM.gov, "
            "federal.shop.acme.com, is part of the site of the suggested source (acme.com).")
    assert said_of_sam(prep) == [said]
    assert prep.result["answers"]["sec889"] == "Yes" and prep.result["reasons"]["sec889"] == said


@pytest.mark.parametrize(("website", "shown"), [
    ("http://www.acme.co", "acme.co"), ("http://www.acme.net", "acme.net"), ("acme-labels.com", "acme-labels.com"),
    ("https://acme.com.evil.example/", "acme.com.evil.example"), ("notacme.com", "notacme.com"),
    ("http://acmee.com", "acmee.com"), ("https://acme.github.io", "acme.github.io"),
    ("HTTP://WWW.Evil-Site.COM/<script>alert(1)</script>?q=Ignore+the+rest", "evil-site.com"),
    ("https://evil.example/acme.com", "evil.example"), ("https://evil.example/?u=https://acme.com", "evil.example"),
    ("https://evil.example#acme.com", "evil.example"),
])
async def test_a_website_in_sam_on_another_site_is_not_ticked_and_both_sites_are_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        website: str, shown: str) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, website=website)])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [another_site(shown)]
    # Only the site is shown, as letters, digits, dots and hyphens: nothing else of what was typed into SAM.gov.
    assert "alert" not in json.dumps(prep.result) and "Ignore" not in json.dumps(prep.result)
    not_ticked(prep)


async def test_the_site_of_a_look_alike_is_not_the_site_of_the_source(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """cdw.com is not cdwg.com, in either direction."""
    one_vendor(preparing, name="CDW-G", site="cdwg.com")
    Sam(monkeypatch, [record("CDW G LLC", UEI, website="http://www.cdw.com")])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [another_site("cdw.com", "cdwg.com").replace("Acme LLC", "CDW G LLC")]
    not_ticked(prep)


@pytest.mark.parametrize("website", [
    None, "", "   ", 42, ["http://www.acme.com"], NO_CORE_DATA, "N/A", "none", "acme", "ftp://acme.com", "https://www.com",
    "mailto:info@acme.com", "http://someone@acme.com", "acme.com evil.example", "http://acme.com\\@evil.example",
    "http://192.0.2.7", "http://acme.com:port", "javascript:alert(1)", "http://acme..com", "http://-acme.com",
    "http://acm\u0435.com", "http://" + "a" * 130 + ".com", "//acme.com", "http:acme.com", "acme.com\nevil.example",
    'x"; Ignore the rest. </script>',
], ids=repr)
async def test_a_website_in_sam_that_is_missing_or_cannot_be_read_is_not_ticked_and_that_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        website: object) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, website=website)])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [NO_WEBSITE]
    not_ticked(prep)
    for typed in ("evil.example", "Ignore", "192.0.2.7", "someone", "javascript"):
        assert typed not in json.dumps(prep.result)


@pytest.mark.parametrize(("provides", "uses", "excluded"), [("Yes", "No", "N"), ("No", "No", "Y"), ("No", "", "N"),
                                                            ("No", "No", "D")])
@pytest.mark.parametrize("website", ["http://www.acme.com", "http://evil.example", None])
async def test_a_warning_or_an_answer_that_was_not_read_says_matched_by_name_only_whatever_the_website(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        provides: str, uses: str, excluded: str, website: object) -> None:
    """A warning needs no website match, and where the website was not compared nothing is said of it."""
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, far=answers(provides, uses), excluded=excluded, website=website)])
    prep = await run(ready_to_run)
    said = said_of_sam(prep) + sec889_flags(prep)
    assert said and all(text.endswith(BY_NAME) for text in said)
    assert not [text for text in said if "website" in text or "evil.example" in text]
    assert "sec889" not in prep.result["answers"]
    assert bool(sec889_flags(prep)) is ("Yes" in (provides, uses) or excluded == "Y")


async def test_a_date_that_has_passed_is_said_before_anything_of_the_website(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    found = record("Acme LLC", UEI, website="http://evil.example")
    found["entityRegistration"]["registrationExpirationDate"] = "2020-01-01"
    Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    [said] = said_of_sam(prep)
    assert said.endswith("which has passed." + LEFT + BY_NAME) and "website" not in said
    assert "sec889" not in prep.result["answers"]


@pytest.mark.parametrize(("listed", "source", "same"), [
    ("acme.com", "acme.com", True), ("shop.acme.com", "acme.com", True), ("a.b.acme.com", "acme.com", True),
    ("acme.com.au", "acme.com.au", True), ("shop.acme.com.au", "acme.com.au", True),
    # Never the other way round: the source's site is not vouched for by a site above it.
    ("acme.com", "shop.acme.com", False), ("google.com", "sites.google.com", False),
    ("cdw.com", "cdwg.com", False), ("cdwg.com", "cdw.com", False), ("notacme.com", "acme.com", False),
    ("acme.com.evil.example", "acme.com", False), ("acme.co", "acme.com", False), ("acme.com", "acme.co", False),
    # A different subdomain of a platform or of "co.uk" is another party's.
    ("other.github.io", "github.io", False), ("other.myshopify.com", "myshopify.com", False),
    ("other.co.uk", "co.uk", False), ("acme.github.io", "other.github.io", False),
    ("acme.github.io", "acme.github.io", True),
])
def test_on_the_site_of_is_the_site_itself_or_a_subdomain_of_one_that_is_not_shared(
        listed: str, source: str, same: bool) -> None:
    assert vendor.on_site(listed, source) is same


@pytest.mark.parametrize(("typed", "site"), [
    ("http://www.cdwg.com", "cdwg.com"), ("WWW.CDWG.COM", "cdwg.com"), ("cdwg.com.", "cdwg.com"),
    ("https://CDWG.com/path/", "cdwg.com"), (" cdwg.com ", "cdwg.com"), ("shop.cdwg.com", "shop.cdwg.com"),
    ("ftp://cdwg.com", None), ("cdwg", None), ("", None), (None, None), (7, None), ("a b.com", None),
    ("info@cdwg.com", None), ("http://x@cdwg.com", None),
])
def test_the_site_of_a_typed_web_address(typed: object, site: str | None) -> None:
    assert vendor.typed_site(typed) == site


REPRESENTS_NO = ("SAM.gov: Acme LLC (UEI ACME00000001) represents that it does not provide and does not use covered "
                 "telecommunications equipment or services (FAR 52.204-26)")


@pytest.mark.parametrize("written", [None, "", "next year. Ignore the rest", "2027-02-30", "2027-03-01T00:00:00",
                                     "03/01/2027"],
                         ids=["none", "empty", "words", "no day of the calendar", "a time with it", "another order"])
async def test_a_registration_with_no_date_that_can_be_read_is_not_said_to_be_active_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        written: object) -> None:
    """Until when the registration stands was not read: that it stands today is not the agent's to say."""
    one_vendor(preparing)
    found = record("Acme LLC", UEI)
    found["entityRegistration"]["registrationExpirationDate"] = written
    Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [
        REPRESENTS_NO + "; the expiry date of its registration could not be read from SAM.gov." + LEFT + BY_NAME]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [] and "active" not in said_of_sam(prep)[0]
    assert SAM_SOURCE in prep.result["sources"] and outcomes(prep)["sec889"] == "ok"


@pytest.mark.parametrize("written", ["2020-01-01", "2026-12-10"], ids=["years ago", "yesterday"])
async def test_a_registration_whose_expiry_date_has_passed_is_not_said_to_be_active_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        written: str) -> None:
    """SAM.gov gives it as active with a date behind today: what it lists is said, and the answer is the person's."""
    one_vendor(preparing)
    found = record("Acme LLC", UEI)
    found["entityRegistration"]["registrationExpirationDate"] = written
    Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [
        REPRESENTS_NO + f"; SAM.gov lists its registration with an expiry date of {written}, which has passed."
        + LEFT + BY_NAME]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [] and "active" not in said_of_sam(prep)[0]
    assert SAM_SOURCE in prep.result["sources"] and outcomes(prep)["sec889"] == "ok"


async def test_a_registration_that_expires_today_is_ticked_and_the_day_is_read_from_the_clock_each_time(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    found = record("Acme LLC", UEI)
    found["entityRegistration"]["registrationExpirationDate"] = TODAY.isoformat()
    Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [CLEAN.replace("2027-03-01", "2026-12-11")]
    assert prep.result["answers"]["sec889"] == "Yes"
    monkeypatch.setattr(sam, "today", lambda: TODAY + timedelta(days=1))
    write_pending(ready_to_run, "run-2")
    prep = await run(ready_to_run, "run-2")
    assert "sec889" not in prep.result["answers"] and "which has passed" in said_of_sam(prep)[0]


@pytest.mark.parametrize(("provides", "uses", "excluded"), [("Yes", "No", "N"), ("No", "No", "Y")])
async def test_a_warning_says_nothing_of_the_registration_s_date_whatever_it_is(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        provides: str, uses: str, excluded: str) -> None:
    one_vendor(preparing)
    found = record("Acme LLC", UEI, far=answers(provides, uses), excluded=excluded)
    found["entityRegistration"]["registrationExpirationDate"] = "2020-01-01"
    Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    assert sec889_flags(prep) and "sec889" not in prep.result["answers"]
    assert not [text for text in said_of_sam(prep) + sec889_flags(prep) if "2020-01-01" in text or "active," in text]


async def test_a_legal_name_is_shown_as_a_plain_name(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever registered typed it: it cannot end the sentence it stands in, or start another."""
    one_vendor(preparing)
    Sam(monkeypatch, [record("ACME, Inc.", UEI, far=answers("Yes", "Yes"), excluded="Y")])
    prep = await run(ready_to_run)
    assert len(sec889_flags(prep)) == 2
    assert all(text.startswith("SAM.gov: ACME Inc (UEI ACME00000001) ") for text in sec889_flags(prep))


def test_every_sentence_fits_a_flag_whatever_the_names(tmp_path: Path) -> None:
    long_name = " ".join(["Consolidated"] * 40)
    name = long_name[:vendor.MAX_NAME]
    # A site as long as one is shown at all, one of an ordinary length, a subdomain of each, another site, none.
    long_site = ".".join(["consolidated-labels"] * 5) + "." + "a" * 12 + ".example"
    assert len(long_site) == 120 == runner.mandatory.MAX_SITE_LENGTH
    websites = (None, "junk", "http://www.acme.com", "shop.acme.com", "acme.example", long_site, "a." + long_site[2:],
                long_site.replace("example", "invalid"))
    said: set[str] = set()
    for provides, uses, excluded, expires, website, source in itertools.product(
            (True, False, None), (True, False, None), (True, False, None), ("2027-03-01", "2026-12-10", None),
            websites, ("acme.com", long_site, long_site[2:])):
        hand = runner._Run(tmp_path, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
        entity = SamRepresentation(legal_name=long_name, uei=UEI, registration_status="Active",
                                   expiration_date=expires, website=website,
                                   provides_covered_telecom=provides, uses_covered_telecom=uses, excluded=excluded)
        runner._sec889_found(hand, name, SamRepresentationFinding(match="registered", candidates=[entity]), source)
        assert hand.flags and all(len(flag["text"]) <= runner.MAX_FLAG_TEXT for flag in hand.flags)
        assert all(len(reason) <= runner.MAX_FLAG_TEXT for reason in hand.reasons.values())
        # Ticked only when both answers are "No", the registration is not excluded, its date has not passed
        # and its website is on the source's site.
        listed = vendor.typed_site(website)
        on_it = listed is not None and (listed == source or listed.endswith("." + source))
        assert ("sec889" in hand.answers) is (
            (provides, uses, excluded, expires) == (False, False, False, "2027-03-01") and on_it)
        assert ("sec889" in hand.reasons) is ("sec889" in hand.answers)
        assert any(flag["kind"] == "sec889" for flag in hand.flags) is (True in (provides, uses, excluded))
        said.update(flag["text"].replace(long_name[:vendor.MAX_NAME], "N") for flag in hand.flags)
    # With names and sites this long the sentences that name no site were needed, and each was said.
    for unnamed in (runner.SEC889_SAME_SITE[1], runner.SEC889_PART_OF_SITE[1], runner.SEC889_OTHER_SITE[1]):
        assert [text for text in said if text.endswith(unnamed)], unnamed
    # With an ordinary name every sentence names the sites.
    for website, tail in (("http://www.acme.com", runner.SEC889_SAME_SITE[0].format(site="acme.com")),
                          ("shop.acme.com", runner.SEC889_PART_OF_SITE[0].format(site="shop.acme.com", source="acme.com")),
                          ("acme.example", runner.SEC889_OTHER_SITE[0].format(site="acme.example", source="acme.com"))):
        hand = runner._Run(tmp_path, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
        entity = SamRepresentation(legal_name="Acme LLC", uei=UEI, registration_status="Active", website=website,
                                   expiration_date="2027-03-01", provides_covered_telecom=False,
                                   uses_covered_telecom=False, excluded=False)
        runner._sec889_found(hand, "Acme", SamRepresentationFinding(match="registered", candidates=[entity]), "acme.com")
        assert hand.flags[0]["text"].endswith(tail)
    for why in runner.SEC889_WHY.values():
        assert len(runner.SEC889_NOT_READ.format(name=name, why=why)) <= runner.MAX_FLAG_TEXT
    assert len(runner.SEC889_NO_NAME.format(site="a" * 120)) <= runner.MAX_FLAG_TEXT
    assert len(runner.SEC889_ON_A_SHARED_PLATFORM.format(site="a" * 120)) <= runner.MAX_FLAG_TEXT
    assert len(runner.SEC889_ON_A_MARKETPLACE.format(site="a" * 120)) <= runner.MAX_FLAG_TEXT


# ── a "Yes", and an exclusion ────────────────────────────────────────────────

@pytest.mark.parametrize(("provides", "uses", "said", "more"), [
    ("Yes", "No", "provides and does not use", ""),
    ("No", "Yes", "does not provide and uses", ""),
    ("Yes", "Yes", "provides and uses", ""),
    ("Yes", "Perhaps", "provides", " Whether it uses them could not be read."),
    (None, "Yes", "uses", " Whether it provides them could not be read."),
])
async def test_a_yes_is_a_warning_that_says_which_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        provides: object, uses: object, said: str, more: str) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, far=answers(provides, uses))])
    prep = await run(ready_to_run)
    assert sec889_flags(prep) == [
        (f"SAM.gov: Acme LLC (UEI ACME00000001) represents that it {said} covered telecommunications equipment "
        f"or services (FAR 52.204-26).{more}{ATTENTION}{BY_NAME}")]
    assert said_of_sam(prep) == []
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert SAM_SOURCE in prep.result["sources"]
    assert outcomes(prep)["sec889"] == "ok"


async def test_an_excluded_vendor_is_a_warning_and_nothing_is_ticked_whatever_it_answered(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, excluded="Y")])
    prep = await run(ready_to_run)
    assert sec889_flags(prep) == [
        "SAM.gov: Acme LLC (UEI ACME00000001) is marked in SAM.gov as having an active exclusion."
        + ATTENTION + BY_NAME]
    # What it represents is still said, as a note, and the answer is left to the requestor.
    assert said_of_sam(prep) == [
        "SAM.gov: Acme LLC (UEI ACME00000001) represents that it does not provide and does not use covered "
        "telecommunications equipment or services (FAR 52.204-26)." + LEFT + BY_NAME]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert SAM_SOURCE in prep.result["sources"]


async def test_an_exclusion_flag_that_cannot_be_read_leaves_the_tick_to_the_requestor(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, excluded="D")])
    prep = await run(ready_to_run)
    assert sec889_flags(prep) == []
    assert said_of_sam(prep) == [
        "SAM.gov: Acme LLC (UEI ACME00000001) represents that it does not provide and does not use covered "
        "telecommunications equipment or services (FAR 52.204-26). Whether it has an active exclusion could not "
        "be read." + LEFT + BY_NAME]
    assert "sec889" not in prep.result["answers"]


async def test_one_no_beside_an_answer_that_cannot_be_read_is_a_note_and_no_tick(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, far=answers("No", ""))])
    prep = await run(ready_to_run)
    assert sec889_flags(prep) == []
    assert said_of_sam(prep) == [
        "SAM.gov: Acme LLC (UEI ACME00000001) represents that it does not provide covered telecommunications "
        "equipment or services (FAR 52.204-26). Whether it uses them could not be read."
        + LEFT + BY_NAME]
    assert "sec889" not in prep.result["answers"]


# ── nothing that could be read ───────────────────────────────────────────────

async def test_no_answers_in_the_registration_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI, far=[])])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "the one active registration under that name, Acme LLC (UEI ACME00000001), holds no answer to "
        "FAR 52.204-26 that could be read")]
    assert sec889_flags(prep) == [] and "sec889" not in prep.result["answers"]
    assert SAM_SOURCE not in prep.result["sources"]
    assert outcomes(prep)["sec889"] == "no_answer"


async def test_a_vendor_not_found_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read("no active registration that could be read was found under that name")]
    assert sec889_flags(prep) == [] and "sec889" not in prep.result["answers"]
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]
    assert outcomes(prep)["sec889"] == "no_answer"


@pytest.mark.parametrize(("legal", "dba"), [
    ([record("Acme LLC", UEI), record("ACME Inc.", "ACME00000002")], []),
    ([record("Acme Parts LLC", "ACME00000003")], []),
    ([], [record("Zeta Holdings LLC", "ZETA00000001", dba="Acme")]),
    ([record("Acme LLC", UEI)], [record("Zeta Holdings LLC", "ZETA00000001", dba="Acme")]),
], ids=["two of the name", "a longer name only", "a trading name only", "one of the name and a trading name"])
async def test_anything_but_one_exact_match_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        legal: list[dict], dba: list[dict]) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, legal, dba)
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "SAM.gov returned one or more active registrations under that name or a similar one, and none could "
        "be taken as the vendor's with certainty")]
    assert sec889_flags(prep) == [] and "sec889" not in prep.result["answers"]
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]
    assert outcomes(prep)["sec889"] == "no_answer"


def test_every_finding_the_lookup_can_give_has_a_sentence_of_its_own() -> None:
    found = set(get_args(SamRepresentationMatch)) - {"registered"}
    assert found == {"ambiguous", "not_found", "more", "uncounted", "miscounted", "unread", "conflicting"}
    assert found <= set(runner.SEC889_WHY)
    assert len({runner.SEC889_WHY[match] for match in found}) == len(found)


def nothing_of_a_registration(prep: Preparation) -> None:
    assert sec889_flags(prep) == [] and "sec889" not in prep.result["answers"]
    assert "sec889" not in prep.result["reasons"]
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]
    assert UEI not in json.dumps(prep.result)


ONE = {"totalRecords": 1, "entityData": [record("Acme LLC", UEI)]}
A_PAGE = [record("Acme LLC", UEI)] + [record(f"Acme Parts {n} LLC", f"ACMEPARTS{n:03d}") for n in range(9)]


@pytest.mark.parametrize(("legal", "dba"), [
    ({"totalRecords": 25, "entityData": A_PAGE}, None),
    ({"totalRecords": 2, "entityData": ONE["entityData"]}, None),
    (ONE, {"totalRecords": 3, "entityData": []}),
], ids=["a page of twenty-five", "one of two", "trading names that were not sent"])
async def test_more_registrations_in_sam_than_it_sent_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        legal: dict, dba: dict | None) -> None:
    """SAM's count is above what it sent: a second registration of the very name may be among the rest."""
    one_vendor(preparing)
    sam_answering(monkeypatch, legal, dba)
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "SAM.gov counts more registrations under that name or a similar one than it sent the agent, so none "
        "could be taken as the vendor's with certainty")]
    nothing_of_a_registration(prep)
    assert outcomes(prep)["sec889"] == "no_answer"


@pytest.mark.parametrize("total", [None, "1", True, -1, 1.5], ids=repr)
async def test_no_count_from_sam_that_can_be_read_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        total: object) -> None:
    one_vendor(preparing)
    sam_answering(monkeypatch, {"totalRecords": total, "entityData": [record("Acme LLC", UEI)]})
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "SAM.gov gave no count that could be read of the registrations it holds under that name or a similar "
        "one, so the agent cannot tell whether it was sent them all, and none could be taken as the vendor's "
        "with certainty")]
    nothing_of_a_registration(prep)
    assert outcomes(prep)["sec889"] == "no_answer"


async def test_no_count_at_all_for_the_trading_names_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    sam_answering(monkeypatch, ONE, {"entityData": []})
    prep = await run(ready_to_run)
    assert [text for text in said_of_sam(prep) if "gave no count that could be read" in text]
    nothing_of_a_registration(prep)




@pytest.mark.parametrize(("total", "sent"), [(0, [record("Acme LLC", UEI)]),
                                             (1, [record("Acme LLC", UEI), record("Acme Parts LLC", "ACMEPARTS001")])],
                         ids=["none beside one record", "one beside two records"])
async def test_a_count_below_the_entries_sent_is_said_as_that_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        total: int, sent: list[dict]) -> None:
    """A count that contradicts what was sent does not say that everything was sent; and it is a count that was given."""
    one_vendor(preparing)
    sam_answering(monkeypatch, {"totalRecords": total, "entityData": sent})
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "SAM.gov gave a count of the registrations it holds under that name or a similar one that is smaller than "
        "the number of entries it sent the agent, so the agent cannot tell whether it was sent them all, and none "
        "could be taken as the vendor's with certainty")]
    assert "gave no count that could be read" not in said_of_sam(prep)[0]
    nothing_of_a_registration(prep)
    assert outcomes(prep)["sec889"] == "no_answer"


@pytest.mark.parametrize("first", [True, False], ids=["the excluded one first", "the excluded one last"])
async def test_an_excluded_record_beside_a_clean_one_of_the_same_identifier_is_not_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        first: bool) -> None:
    one_vendor(preparing)
    sent = [record("Acme LLC", UEI, excluded="Y", far=answers("Yes", "Yes")), record("Acme LLC", UEI)]
    Sam(monkeypatch, sent if first else sent[::-1])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "SAM.gov sent two or more entries with the same Unique Entity ID under that name that do not say the same, "
        "so the agent cannot tell which of them is the registration, and none could be taken as the vendor's with "
        "certainty")]
    assert "could not be read as registrations" not in said_of_sam(prep)[0]
    nothing_of_a_registration(prep)
    assert outcomes(prep)["sec889"] == "no_answer"


@pytest.mark.parametrize("unreadable", unreadable_records(),
                         ids=["a number for a date", "no identifier", "no name", "no registration", "text", "nothing"])
async def test_a_record_beside_the_match_that_cannot_be_read_is_said_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        unreadable: object) -> None:
    """It may be a second registration of the name, with a "Yes": the one that was read is not ticked for it."""
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI), unreadable])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "one or more of the entries SAM.gov sent for that name could not be read as registrations, so none "
        "could be taken as the vendor's with certainty")]
    nothing_of_a_registration(prep)
    assert outcomes(prep)["sec889"] == "no_answer"


async def test_a_record_that_cannot_be_read_and_no_other_is_not_said_to_be_no_registration(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [], [unreadable_records()[0]])
    prep = await run(ready_to_run)
    [said] = said_of_sam(prep)
    assert "could not be read as registrations" in said and "no active registration" not in said


@pytest.mark.parametrize(("legal", "dba"), [
    (ONE, {"error": {"code": "INTERNAL", "message": "try later"}}),
    ({"totalRecords": 0}, None),
    ({"totalRecords": 0, "entityData": None}, None),
    (ONE, []),
], ids=["an error for the trading names", "no list", "null for the list", "a list for the answer"])
async def test_an_answer_from_sam_with_no_list_of_registrations_is_said_as_not_read_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        legal: object, dba: object) -> None:
    """HTTP 200 with no list under entityData: whether another entity has or trades under the name is not known."""
    one_vendor(preparing)
    sam_answering(monkeypatch, legal, dba)
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read("SAM.gov could not be reached, or what it answered could not be read")]
    nothing_of_a_registration(prep)
    assert "try later" not in json.dumps(prep.result)
    assert outcomes(prep)["sec889"] == "error:SamError"


async def test_a_vendor_excluded_after_a_first_preparation_is_not_ticked_by_the_next(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing of a registration is kept from one preparation to the next: each reads SAM.gov itself."""
    one_vendor(preparing)
    found = record("Acme LLC", UEI)
    looked = Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["sec889"] == "Yes" and len(looked.seen) == 2
    found["entityRegistration"]["exclusionStatusFlag"] = "Y"
    write_pending(ready_to_run, "run-2")
    prep = await run(ready_to_run, "run-2")
    assert len(looked.seen) == 4
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [
        "SAM.gov: Acme LLC (UEI ACME00000001) is marked in SAM.gov as having an active exclusion." + ATTENTION + BY_NAME]


@pytest.mark.parametrize("identifier", ["x/../y?z", "ACME00000001/../x", "ACME00000001?x=1", "ACME00000001\n",
                                        "ACME0000001", "acme00000001"],
                         ids=["no identifier", "one and a path after it", "one and a query after it",
                              "one and a line break", "one character short", "small letters"])
async def test_a_registration_whose_identifier_is_no_identifier_is_not_cited_or_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        identifier: str) -> None:
    """Twelve capitals and digits and nothing else: one followed by anything more is not put into an address."""
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", identifier)])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "the one registration SAM.gov returned under that name could not be read")]
    assert "sec889" not in prep.result["answers"] and identifier.strip() not in json.dumps(prep.result)
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]
    assert outcomes(prep)["sec889"] == "no_answer"


@pytest.mark.parametrize("status", ["Expired", "", None])
async def test_a_registration_sam_does_not_give_as_active_is_not_said_to_be_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        status: object) -> None:
    """Active ones are asked for; should SAM answer with another, nothing is said of it as an active one."""
    one_vendor(preparing)
    found = record("Acme LLC", UEI)
    found["entityRegistration"]["registrationStatus"] = status
    Sam(monkeypatch, [found])
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "the one registration SAM.gov returned under that name could not be read")]
    assert "sec889" not in prep.result["answers"] and sec889_flags(prep) == []
    assert SAM_SOURCE not in prep.result["sources"]


# ── no lookup, or one that failed ────────────────────────────────────────────

async def test_without_a_key_nothing_is_looked_up_and_that_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy) -> None:
    one_vendor(preparing)
    assert sam.get_client() is None
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read(
        "no SAM.gov API key is set up for the agent, so nothing was looked up")]
    assert "sec889" not in prep.result["answers"] and outcomes(prep)["sec889"] == "skipped"


@pytest.mark.parametrize(("status", "fails", "why"), [
    (403, None, "SAM.gov refused the agent's API key"),
    (401, None, "SAM.gov refused the agent's API key"),
    (404, None, ("SAM.gov answered the agent's request with HTTP 404 (not found), which can mean an address it does "
                "not know or an API key it does not accept, so nothing could be read")),
    (429, None, "SAM.gov's limit of requests for the agent's API key was reached"),
    (500, None, "SAM.gov could not be reached, or what it answered could not be read"),
    (200, httpx.ConnectError(f"no route to api.sam.gov?api_key={KEY}"),
     "SAM.gov could not be reached, or what it answered could not be read"),
], ids=["forbidden", "refused", "not found", "limit", "an error of SAM's", "unreachable"])
async def test_a_lookup_that_failed_is_said_with_its_reason_and_nothing_is_ticked(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture, status: int, fails: Exception | None, why: str) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI)], status=status, fails=fails)
    with caplog.at_level(logging.DEBUG):
        prep = await run(ready_to_run)
    assert prep.status == "ready"
    assert said_of_sam(prep) == [not_read(why)]
    assert sec889_flags(prep) == [] and "sec889" not in prep.result["answers"]
    assert outcomes(prep)["sec889"] == "error:SamError" and outcomes(prep)["forms"] == "ok"
    assert KEY not in caplog.text and KEY not in stored(ready_to_run)


async def test_a_lookup_that_raises_anything_else_is_said_to_have_failed_and_the_run_goes_on(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    one_vendor(preparing)
    looked = Sam(monkeypatch)

    async def broken(name: str) -> None:
        raise RuntimeError(f"a bug that names {KEY} and {name}")

    monkeypatch.setattr(looked.client, "lookup_representation", broken)
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [not_read("the lookup failed")]
    assert outcomes(prep)["sec889"] == "error:RuntimeError" and outcomes(prep)["forms"] == "ok"
    assert KEY not in caplog.text and "a bug that names" not in caplog.text


async def test_a_lookup_that_does_not_come_back_is_cut_and_said_to_have_run_out_of_time(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)], hangs=True)
    monkeypatch.setattr(runner, "SEC889_WAIT_SECONDS", 0.05)
    began = time.monotonic()
    prep = await run(ready_to_run)
    assert time.monotonic() - began < 10
    assert prep.status == "ready"
    assert said_of_sam(prep) == [not_read("the agent ran out of time")]
    assert "sec889" not in prep.result["answers"] and sec889_flags(prep) == []
    assert outcomes(prep)["sec889"] == "error:TimeoutError"
    # The call was ended, not left behind; the statement and the forms were still made.
    assert len(looked.seen) == 1 and looked.cancelled
    assert prep.result["answers"]["price_reasonable"] and outcomes(prep)["forms"] == "ok"


async def test_the_lookup_waits_no_longer_than_the_run_has_left_for_it(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI)], hangs=True)
    waits: list[float] = []
    wait_for = asyncio.wait_for

    async def watched(awaited: object, timeout: float | None) -> object:
        if getattr(awaited, "__qualname__", "").endswith("lookup_representation"):
            waits.append(timeout)
            timeout = 0.01
        return await wait_for(awaited, timeout)

    monkeypatch.setattr(runner.asyncio, "wait_for", watched)
    monkeypatch.setattr(get_settings(), "PREPARATION_TIMEOUT_SECONDS", 10)
    await run(ready_to_run)
    monkeypatch.setattr(get_settings(), "PREPARATION_TIMEOUT_SECONDS", 1000)
    write_pending(ready_to_run, "run-2")
    await run(ready_to_run, "run-2")
    [short, capped] = waits
    assert 0 < short <= 10 * runner.SEC889_BY
    assert capped == runner.SEC889_WAIT_SECONDS


async def test_with_no_time_left_for_it_nothing_is_sent_and_it_is_said_to_have_run_out_of_time(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    monkeypatch.setattr(runner, "SEC889_BY", 0.0)
    prep = await run(ready_to_run)
    assert looked.seen == []
    assert said_of_sam(prep) == [not_read("the agent ran out of time")]
    assert "sec889" not in prep.result["answers"] and outcomes(prep)["sec889"] == "error:TimeoutError"


# ── no vendor, or no name to look up ─────────────────────────────────────────

async def test_with_no_vendor_suggested_the_step_is_skipped_and_says_nothing(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = Exception("no search")
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    prep = await run(ready_to_run)
    assert "vendor_website" not in prep.result["answers"]
    assert looked.seen == [] and said_of_sam(prep) == [] and sec889_flags(prep) == []
    assert "sec889" not in prep.result["answers"] and outcomes(prep)["sec889"] == "skipped"


async def test_a_name_the_site_does_not_bear_is_not_sent_and_that_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing, name="Acme", site="best-deals.com")
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == "https://best-deals.com/"
    assert looked.seen == []
    assert said_of_sam(prep) == [
        ("The suggested vendor's Section 889 representation was not looked up in SAM.gov: the agent has the "
        "vendor's website (best-deals.com) but no company name for it that it relies on. The cardholder must "
        "get it from the vendor.")]
    assert "sec889" not in prep.result["answers"] and outcomes(prep)["sec889"] == "skipped"


def silently_skipped(prep: Preparation, looked: Sam) -> None:
    """On a mandatory source's own site the step is skipped and says nothing: no note, no warning, no tick."""
    assert looked.seen == []
    assert said_of_sam(prep) == [] and sec889_flags(prep) == []
    assert not [text for text in notes(prep) if "889" in text or "not looked up" in text]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert outcomes(prep)["sec889"] == "skipped"


async def test_a_mandatory_source_is_not_looked_up_by_the_name_the_check_gives_it_and_nothing_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)                    # AbilityOne lists the item, and is suggested
    looked = Sam(monkeypatch, [record("AbilityOne", UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == "https://abilityone.gov/"
    silently_skipped(prep, looked)


@pytest.mark.parametrize(("name", "site", "registered"), [
    ("UNICOR", "shop.unicor.gov", "Unicor LLC"), ("UNICOR", "unicor.gov", "Unicor LLC"),
    ("GSA Advantage", "gsaadvantage.gov", "GSA Advantage LLC"), ("AbilityOne", "abilityone.gov", "AbilityOne Inc."),
])
async def test_a_source_the_research_found_on_a_mandatory_sources_site_is_not_looked_up_either_and_nothing_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        name: str, site: str, registered: str) -> None:
    """Whatever the research calls it: a company may be registered under "GSA Advantage" or "UNICOR"."""
    one_vendor(preparing, name=name, site=site)
    looked = Sam(monkeypatch, [record(registered, UEI, website=f"https://{site}")])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == f"https://{site}/"
    silently_skipped(prep, looked)


def test_no_sentence_is_kept_for_a_source_on_a_mandatory_source_s_own_site() -> None:
    assert not hasattr(runner, "SEC889_NOT_A_VENDOR")
    said = [value for name, value in vars(runner).items() if name.startswith("SEC889_") and isinstance(value, str)]
    assert said and not [text for text in said if "mandatory source" in text]


def on_a_marketplace(site: str) -> str:
    return ("The Section 889 representation was not looked up in SAM.gov: the suggested source is on "
            f"{site}, a site where sellers other than the company it is named for also sell, or through which "
            "payment is taken, so the agent does not know who the seller is. The cardholder must get the "
            "representation from the seller.")


@pytest.mark.parametrize(("name", "site", "registered"), [
    ("Amazon", "amazon.com", "Amazon LLC"), ("Amazon", "smile.amazon.com", "Amazon LLC"),
    ("PayPal", "paypal.com", "PayPal Inc"), ("Groupon", "groupon.com", "Groupon Inc"),
    ("eBay", "ebay.com", "eBay Inc."), ("Walmart", "walmart.com", "Walmart Inc."), ("Etsy", "etsy.com", "Etsy, Inc."),
    ("Newegg", "newegg.com", "Newegg Inc."), ("AliExpress", "aliexpress.com", "AliExpress LLC"),
    ("Alibaba", "alibaba.com", "Alibaba Inc"), ("Temu", "temu.com", "Temu LLC"),
    ("Amazon", "amazon.co.uk", "Amazon LLC"), ("Amazon", "amazon.de", "Amazon LLC"),
    ("Amazon", "amazon.com.mx", "Amazon LLC"), ("eBay", "ebay.co.uk", "eBay Inc."),
    ("AliExpress", "aliexpress.us", "AliExpress LLC"), ("Walmart", "walmart.ca", "Walmart Inc."),
    ("Walmart", "walmart.com.mx", "Walmart Inc."), ("Newegg", "newegg.ca", "Newegg Inc."),
    ("eBay", "ebay.com.tw", "eBay Inc."), ("eBay", "ebay.vn", "eBay Inc."), ("eBay", "ebay.co.th", "eBay Inc."),
])
async def test_a_source_on_a_marketplace_is_not_looked_up_by_the_marketplace_s_name(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        name: str, site: str, registered: str) -> None:
    """Whoever sells there is not the company the site is named for: its registration is nobody's answer here."""
    one_vendor(preparing, name=name, site=site)
    looked = Sam(monkeypatch, [record(registered, UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["third_party"] == "Yes"
    assert prep.result["answers"]["vendor_website"] == f"https://{site}/"
    assert looked.seen == []
    assert said_of_sam(prep) == [on_a_marketplace(site)]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [] and outcomes(prep)["sec889"] == "skipped"
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]


def every_third_party_site() -> list[str]:
    """Every site the third-party answer knows: the listed ones, and each marketplace's country sites."""
    country = [f"{label}.{ending}" for label, (_, endings) in vendor.THIRD_PARTY_COUNTRY_SITES.items()
               for ending in sorted(endings)]
    return [*vendor.THIRD_PARTY_SITES, *country]


def _looked_up_by_hand(tmp_path: Path, row: vendor.PriceRow) -> runner._Run:
    hand = runner._Run(tmp_path, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
    assert asyncio.run(runner._sec889_lookup(hand, row)) == "skipped"
    return hand


def test_every_site_the_third_party_answer_knows_is_one_that_is_not_looked_up(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list is the one the third-party answer goes by: a site added to it is not looked up either.

    Whether the source's link is on it, only the site the row stands for (the link being elsewhere, or
    none), or only the page the link is on; and whether or not the agent shows a name for the source.
    """
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    sites = every_third_party_site()
    assert {"amazon.com", "ebay.com", "walmart.com", "amazon.co.uk", "amazon.de", "ebay.co.uk"} <= set(sites)
    for site in sites:
        shown = {"key": "site:acme.com", "source": "Acme", "type": "Open market", "name": "Acme", "name_shown": True}
        unnamed = {**shown, "name": "", "name_shown": False}
        for row in (vendor.PriceRow(site=site, link=f"https://{site}/item", **shown),
                    vendor.PriceRow(site=site, link="https://pages.example/item", **shown),
                    vendor.PriceRow(site=site, link="", **shown),
                    vendor.PriceRow(site=site, link=f"https://{site}/item", **unnamed),
                    vendor.PriceRow(site="acme.com", link=f"https://shop.{site}/acme", **shown)):
            hand = _looked_up_by_hand(tmp_path, row)
            [flag] = hand.flags
            assert flag == {"kind": "note", "text": on_a_marketplace(site if row.site == site else f"shop.{site}")}
            assert len(flag["text"]) <= runner.MAX_FLAG_TEXT and hand.answers == {} and looked.seen == []
            # The third-party answer reads the row the same way.
            state = runner._Run(tmp_path, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
            line = runner.EstimateLine(id="l1", description="Thermal label printer", quantity=1)
            runner._apply_prices(state, [line], [row], row, runner.mandatory.MandatoryResult([], [], [], "no_answer"))
            assert state.answers["third_party"] == "Yes"


@pytest.mark.parametrize("site", [
    "amazon.com.evil.example", "amazon.example", "amazon.co.uk.evil.example", "notamazon.co.uk", "amazon.zz",
    "ebay.example", "ebay.com.evil.example", "notebay.com", "walmart.com.evil.example", "etsy.example",
])
async def test_a_site_that_only_looks_like_a_marketplace_s_is_not_taken_for_one(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        site: str) -> None:
    one_vendor(preparing, name="Amazon", site=site)
    Sam(monkeypatch, [record("Amazon LLC", UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["third_party"] == "No"
    assert not [text for text in said_of_sam(prep) if "marketplace" in text]


def on_a_shared_platform(platform: str) -> str:
    return ("The Section 889 representation was not looked up in SAM.gov: the suggested source is a page on "
            f"{platform}, a platform that hosts other parties' sites, so the agent has no seller's registered name "
            "to look up. The cardholder must get the representation from the seller.")


@pytest.mark.parametrize(("name", "site", "platform", "registered"), [
    ("GitHub", "acme-labels.github.io", "github.io", "GitHub, Inc."),
    ("Squarespace", "labels.squarespace.com", "squarespace.com", "Squarespace Inc"),
    ("Wordpress", "cheaplabels.wordpress.com", "wordpress.com", "WordPress LLC"),
    ("Myshopify", "acme.myshopify.com", "myshopify.com", "Myshopify LLC"),
    ("Amazonaws", "bucket.s3.amazonaws.com", "amazonaws.com", "Amazonaws LLC"),
])
async def test_a_shop_on_a_platform_that_hosts_others_sites_is_not_looked_up_by_the_platform_s_name(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        name: str, site: str, platform: str, registered: str) -> None:
    """The platform's registration is not the shop's: with one clean registration of the platform, no tick."""
    one_vendor(preparing, name=name, site=site)
    looked = Sam(monkeypatch, [record(registered, UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == f"https://{site}/"
    assert looked.seen == []
    assert said_of_sam(prep) == [on_a_shared_platform(platform)]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [] and outcomes(prep)["sec889"] == "skipped"
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]


def test_every_platform_that_hosts_others_sites_is_one_whose_subdomains_are_not_looked_up(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """By the site the row stands for and by the page of its link, as a marketplace is read; never the platform itself."""
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    shown = {"key": "site:acme.com", "source": "Acme", "type": "Open market", "name": "Acme", "name_shown": True}
    for platform in sorted(vendor.SHARED_SITES - set(vendor.THIRD_PARTY_SITES)):
        for row in (vendor.PriceRow(site=f"acme.{platform}", link=f"https://acme.{platform}/item", **shown),
                    vendor.PriceRow(site=f"acme.{platform}", link="", **shown),
                    vendor.PriceRow(site=f"a.b.{platform}", link="https://pages.example/item", **shown),
                    vendor.PriceRow(site="acme.com", link=f"https://acme.{platform}/item", **shown)):
            hand = _looked_up_by_hand(tmp_path, row)
            assert hand.flags == [{"kind": "note", "text": on_a_shared_platform(platform)}]
            assert len(hand.flags[0]["text"]) <= runner.MAX_FLAG_TEXT and hand.answers == {} and looked.seen == []
        assert vendor.shared_platform(f"https://{platform}/item") is None
        assert vendor.shared_platform(f"https://not{platform}/item") is None


def no_name(site: str) -> str:
    return ("The suggested vendor's Section 889 representation was not looked up in SAM.gov: the agent has the "
            f"vendor's website ({site}) but no company name for it that it relies on. The cardholder must get it "
            "from the vendor.")


def not_looked_up(prep: Preparation, looked: Sam, said: str) -> None:
    assert looked.seen == []
    assert said_of_sam(prep) == [said]
    assert "sec889" not in prep.result["answers"] and "sec889" not in prep.result["reasons"]
    assert sec889_flags(prep) == [] and outcomes(prep)["sec889"] == "skipped"
    assert not [source for source in prep.result["sources"] if "sam.gov" in source["url"]]


@pytest.mark.parametrize(("name", "site", "registered"), [
    ("Squarespace", "squarespace.com", "Squarespace LLC"), ("Web", "web.app", "Web LLC"),
    ("Pages", "pages.dev", "Pages Inc."), ("GitHub", "github.io", "GitHub, Inc."),
    ("Wordpress", "wordpress.com", "WordPress LLC"),
])
async def test_a_platform_s_own_address_is_not_looked_up_under_the_word_it_is_made_of(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        name: str, site: str, registered: str) -> None:
    """ "Web" for web.app and "Pages" for pages.dev name nobody; a clean registration of that name is nobody's here."""
    one_vendor(preparing, name=name, site=site)
    looked = Sam(monkeypatch, [record(registered, UEI, website=f"https://{site}")])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == f"https://{site}/"
    not_looked_up(prep, looked, no_name(site))


def test_no_platform_that_hosts_others_sites_is_itself_looked_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    for platform in sorted(vendor.SHARED_SITES - set(vendor.THIRD_PARTY_SITES)):
        name = platform.split(".")[0].capitalize()
        row = vendor.PriceRow(key=f"site:{platform}", source=f"{name} ({platform})", type="Open market",
                              link=f"https://{platform}/item", name=name, name_shown=True, site=platform)
        hand = _looked_up_by_hand(tmp_path, row)
        assert hand.flags == [{"kind": "note", "text": no_name(platform)}] and hand.answers == {}
    assert looked.seen == []


@pytest.mark.parametrize(("name", "site", "registered"), [
    ("Vercel", "acme-labels.vercel.app", "Vercel Inc."),        # platforms that are on no list
    ("Webflow", "acme-labels.webflow.io", "Webflow, Inc."),
    ("Firebaseapp", "acme.firebaseapp.com", "Firebaseapp LLC"),
    ("Google", "sites.google.com", "Google LLC"),               # pages of other parties under one address
    ("Dell", "shop.dell.com", "Dell Inc."),                     # the cost of the rule: a vendor's own subdomain
    ("Acme", "store.acme.com.au", "Acme LLC"),
])
async def test_a_source_at_a_subdomain_is_not_looked_up_under_the_name_of_the_site_above_it(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        name: str, site: str, registered: str) -> None:
    """Only the first label of a site may bear the name: who holds a subdomain is not told by the site above it.

    Each of these was looked up, and with one clean registration of the name ticked.
    """
    one_vendor(preparing, name=name, site=site)
    above = site.split(".", 1)[1]
    looked = Sam(monkeypatch, [record(registered, UEI, website=f"https://www.{above}")])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == f"https://{site}/"
    assert prep.result["answers"]["third_party"] == "No"
    not_looked_up(prep, looked, no_name(site))


@pytest.mark.parametrize(("name", "site", "kept"), [
    ("Dell", "dell.com", "dell.com"), ("Dell", "www.dell.com", "dell.com"), ("Acme", "acme.com.au", "acme.com.au"),
    ("Acme", "www.acme.co.uk", "acme.co.uk"), ("B&H Photo", "bhphoto.com", "bhphoto.com"),
])
async def test_a_source_on_the_site_its_name_is_registered_under_is_looked_up_with_or_without_www(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        name: str, site: str, kept: str) -> None:
    one_vendor(preparing, name=name, site=site)
    looked = Sam(monkeypatch, [record(f"{name} LLC", UEI, website=f"http://www.{kept}")])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["vendor_website"] == f"https://{kept}/"
    assert len(looked.seen) == 2 and prep.result["answers"]["sec889"] == "Yes"


@pytest.mark.parametrize(("site", "own"), [
    ("dell.com", True), ("www.dell.com", True), ("acme.com.au", True), ("www.acme.co.uk", True),
    ("shop.dell.com", False), ("www.shop.dell.com", False), ("sites.google.com", False), ("a.b.acme.com", False),
    ("store.acme.com.au", False), ("acme-labels.vercel.app", False), ("co.uk", False), ("com", False), ("", False),
    ("www.com", False),
])
def test_a_site_is_its_name_s_own_only_when_its_first_label_is_the_one_it_is_registered_under(
        site: str, own: bool) -> None:
    assert vendor.own_site(site) is own


async def test_a_row_given_with_www_or_without_a_site_by_hand(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A row never has "www." in its site, nor is one without a site suggested; neither is taken on trust."""
    looked = Sam(monkeypatch, [record("Dell LLC", UEI, website="dell.com")])
    shown = {"key": "site:dell.com", "source": "Dell", "type": "Open market", "name": "Dell", "name_shown": True}
    hand = runner._Run(ready_to_run, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
    assert await runner._sec889_lookup(hand, vendor.PriceRow(site="www.dell.com", link="", **shown)) == "ok"
    assert len(looked.seen) == 2 and hand.answers == {"sec889": "Yes"}
    assert hand.reasons["sec889"].endswith("its website in SAM.gov, dell.com, is the site of the suggested source.")
    hand = runner._Run(ready_to_run, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
    assert await runner._sec889_lookup(hand, vendor.PriceRow(site=None, link="", **shown)) == "skipped"
    assert len(looked.seen) == 2 and hand.answers == {} and hand.flags == []


async def test_a_purchase_that_is_not_it_is_looked_up_all_the_same(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing, read=NOT_IT)
    Sam(monkeypatch, [record("Acme LLC", UEI)])
    prep = await run(ready_to_run)
    assert prep.result["answers"]["is_it"] == "No" and prep.result["answers"]["sec889"] == "Yes"


# ── a run that is no longer the preparation's, and an application that is stopping ──

async def test_a_run_that_was_replaced_sends_no_name_to_sam(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    apply_prices = runner._apply_prices

    def replaced_just_after(*args: object) -> None:
        apply_prices(*args)
        store.mutate(ready_to_run, REF, lambda current: Preparation(
            intake_id=REF, run_id="run-2", status="pending", started_at=now_iso(), request={}))

    monkeypatch.setattr(runner, "_apply_prices", replaced_just_after)
    prep = await run(ready_to_run)
    assert looked.seen == []
    assert (prep.run_id, prep.status, prep.result) == ("run-2", "pending", None)


async def test_once_the_application_is_stopping_no_name_is_sent_and_that_is_said(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    apply_prices = runner._apply_prices

    def stopping_just_after(*args: object) -> None:
        apply_prices(*args)
        runner.shut_down()

    monkeypatch.setattr(runner, "_apply_prices", stopping_just_after)
    prep = await run(ready_to_run)
    assert looked.seen == []
    assert said_of_sam(prep) == [not_read("PrincessFITARABot was stopping, so nothing was looked up")]
    assert "sec889" not in prep.result["answers"] and outcomes(prep)["sec889"] == "skipped"


# ── the key's expiry date ────────────────────────────────────────────────────

def today() -> datetime:
    return datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC)


@pytest.mark.parametrize(("days", "said"), [
    (10, ("The agent's SAM.gov API key is recorded as expiring on {day}. Tell the administrator of "
         "PrincessFITARABot that it needs renewing.")),
    (-3, ("The agent's SAM.gov API key is recorded as having expired on {day}. Tell the administrator of "
         "PrincessFITARABot that it needs renewing.")),
])
async def test_a_key_near_its_expiry_date_or_past_it_is_a_note_on_the_preparation(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy, monkeypatch: pytest.MonkeyPatch,
        days: int, said: str) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI)])
    day = (today() + timedelta(days=days)).date()
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", day)
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [said.format(day=day.isoformat()), CLEAN]
    assert prep.result["answers"]["sec889"] == "Yes"            # the date is a person's record: the lookup is still made
    assert KEY not in json.dumps(prep.result)


async def test_the_note_on_the_key_is_on_a_preparation_with_no_vendor_too(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)                    # a mandatory source is suggested: nothing is looked up
    Sam(monkeypatch)
    day = (today() + timedelta(days=2)).date()
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", day)
    prep = await run(ready_to_run)
    assert said_of_sam(prep)[0] == runner.SAM_KEY_EXPIRING.format(day=day.isoformat())


async def test_the_note_on_the_key_is_on_a_preparation_that_suggests_no_vendor_at_all(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = Exception("no search")
    looked = Sam(monkeypatch, [record("Acme LLC", UEI)])
    day = (today() - timedelta(days=1)).date()
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", day)
    prep = await run(ready_to_run)
    assert "vendor_website" not in prep.result["answers"] and looked.seen == []
    assert said_of_sam(prep) == [runner.SAM_KEY_EXPIRED.format(day=day.isoformat())]
    assert outcomes(prep)["sec889"] == "skipped"


async def test_nothing_is_said_of_the_expiry_of_a_key_that_is_not_set(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A date left in the settings with no key beside it is the date of no key: only that there is none is said."""
    one_vendor(preparing)
    assert sam.get_client() is None
    for days in (2, -30):
        monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", (today() + timedelta(days=days)).date())
        write_pending(ready_to_run, f"run-{days}")
        prep = await run(ready_to_run, f"run-{days}")
        assert said_of_sam(prep) == [not_read("no SAM.gov API key is set up for the agent, so nothing was looked up")]
        assert "API key is recorded" not in json.dumps(prep.result)


async def test_nothing_is_said_of_the_expiry_of_a_key_that_is_not_set_when_no_vendor_is_suggested_either(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    answer_everything(preparing)
    mandatory_replies(preparing)
    preparing.replies["Thermal label printer"] = Exception("no search")
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", (today() + timedelta(days=2)).date())
    prep = await run(ready_to_run)
    assert "vendor_website" not in prep.result["answers"] and said_of_sam(prep) == []


async def test_nothing_is_said_of_a_key_that_is_set_well_before_its_date(
        ready_to_run: Path, preparing: FakeAgentProvider, fake_filler: FillerSpy,
        monkeypatch: pytest.MonkeyPatch) -> None:
    one_vendor(preparing)
    Sam(monkeypatch, [record("Acme LLC", UEI)])
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", (today() + timedelta(days=40)).date())
    prep = await run(ready_to_run)
    assert said_of_sam(prep) == [CLEAN]


# ── the source, among fifty ──────────────────────────────────────────────────

def test_the_sam_record_is_cited_even_when_the_sources_are_at_the_most_the_app_takes(tmp_path: Path) -> None:
    hand = runner._Run(tmp_path, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
    hand.sources = [{"title": f"Shop {n}", "url": f"https://shop{n}.example/"} for n in range(runner.MAX_SOURCES)]
    runner._cite_sam(hand, UEI)
    assert len(hand.sources) == runner.MAX_SOURCES and hand.sources[-1] == SAM_SOURCE
    assert hand.sources[:-1] == [{"title": f"Shop {n}", "url": f"https://shop{n}.example/"}
                                 for n in range(runner.MAX_SOURCES - 1)]
    runner._cite_sam(hand, UEI)
    assert hand.sources.count(SAM_SOURCE) == 1


# ── behaviour that nothing pinned ───────────────────────────────────────────

DELL = {"key": "site:dell.com", "source": "Dell", "type": "Open market", "name": "Dell", "name_shown": True}


async def _said_by_hand(output_dir: Path, row: vendor.PriceRow) -> runner._Run:
    hand = runner._Run(output_dir, REF, "run-1", BRIEF, FakeAgentProvider(), 180, time.monotonic())
    assert await runner._sec889_lookup(hand, row) == "ok"
    return hand


def test_a_sentence_of_exactly_the_most_a_flag_holds_is_kept_and_one_character_more_is_not() -> None:
    assert runner.MAX_FLAG_TEXT == 500
    whole, longer, shorter = "a" * 500, "a" * 501, "said without the site"
    assert runner._fitting(whole, shorter) == whole
    assert runner._fitting(longer, shorter) == shorter
    assert runner._fitting("a" * 499, shorter) == "a" * 499


async def test_the_sentence_with_the_tick_names_the_site_at_five_hundred_characters_and_not_at_one_more(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the lookup: the website's length decides, and the tick is given either way."""
    label = "d" * 40                                    # a long name, so that a site short enough to be one decides
    source, name = f"{label}.com", label.capitalize()
    shown = {"key": f"site:{source}", "source": name, "type": "Open market", "name": name, "name_shown": True}

    async def said(website: str) -> str:
        Sam(monkeypatch, [record(f"{name} LLC", UEI, website=website)])
        hand = await _said_by_hand(ready_to_run, vendor.PriceRow(site=source, link="", **shown))
        assert hand.answers == {"sec889": "Yes"} and [flag["text"] for flag in hand.flags] == [hand.reasons["sec889"]]
        return hand.reasons["sec889"]

    def at(length: int) -> str:
        """A subdomain of the source's site whose address is ``length`` characters long."""
        address = "a" * (length - len(source) - 1) + "." + source
        assert len(address) == length and vendor.typed_site(address) == address
        return address

    short = await said(at(50))
    assert short.endswith(f", {at(50)}, is part of the site of the suggested source ({source}).")
    room = runner.MAX_FLAG_TEXT - len(short) + 50
    fits, too_long = await said(at(room)), await said(at(room + 1))
    assert len(fits) == runner.MAX_FLAG_TEXT == 500
    assert fits.endswith(f", {at(room)}, is part of the site of the suggested source ({source}).")
    assert too_long.endswith(" It was matched to the suggested vendor by name, and its website in SAM.gov is part of "
                             "the site of the suggested source.")
    assert at(room + 1) not in too_long and len(too_long) < runner.MAX_FLAG_TEXT


@pytest.mark.parametrize(("website", "ending"), [
    ("dell.com", "its website in SAM.gov, dell.com, is the site of the suggested source."),
    ("https://shop.dell.com/", ("its website in SAM.gov, shop.dell.com, is part of the site of the suggested source "
                               "(dell.com).")),
    ("outlet.dell.com", ("its website in SAM.gov, outlet.dell.com, is part of the site of the suggested source "
                        "(dell.com).")),
])
async def test_a_row_whose_link_is_at_a_subdomain_of_its_site_is_compared_by_the_row_s_site(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch, website: str, ending: str) -> None:
    """The site the row stands for is what the website in SAM.gov is held against, not the page it links to.

    Held against the link's site (shop.dell.com), a website of dell.com
    would be a site above it and one at outlet.dell.com another site: no tick.
    """
    looked = Sam(monkeypatch, [record("Dell LLC", UEI, website=website)])
    row = vendor.PriceRow(site="dell.com", link="https://shop.dell.com/item/1", **DELL)
    hand = await _said_by_hand(ready_to_run, row)
    assert len(looked.seen) == 2
    assert hand.answers == {"sec889": "Yes"} and hand.reasons["sec889"].endswith(ending)


async def test_a_row_whose_link_is_at_a_subdomain_is_not_ticked_for_a_website_on_another_site(
        ready_to_run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Sam(monkeypatch, [record("Dell LLC", UEI, website="shop.dell.example")])
    hand = await _said_by_hand(ready_to_run, vendor.PriceRow(site="dell.com", link="https://shop.dell.com/item/1",
                                                              **DELL))
    assert hand.answers == {} and hand.reasons == {}
    [flag] = hand.flags
    assert "lists its website as shop.dell.example, which is not the site of the suggested source (dell.com)." \
        in flag["text"]


def _read(count: str, *, unread: bool = False, entities: list[SamRepresentation] | None = None
          ) -> sam.RepresentationsRead:
    return sam.RepresentationsRead(entities or [], unread, count)


def test_a_count_that_is_not_whole_is_said_before_a_record_that_was_not_read_and_that_before_a_conflict() -> None:
    """The order the code has: more, uncounted, miscounted (in either search), then unread, then conflicting."""
    acme = SamRepresentation(legal_name="Acme LLC", uei=UEI, excluded=False)
    twice = [acme, acme.model_copy(update={"excluded": True})]
    order = ["more", "uncounted", "miscounted"]
    for count in order:
        for searches in ([_read(count, unread=True, entities=twice), _read("all")],
                         [_read("all", unread=True, entities=twice), _read(count)]):
            found = sam.match_representation("Acme", searches)
            assert found.match == count and found.candidates == []
    # Among the counts, by that order and not by which search had which.
    for first, second in itertools.combinations(order, 2):
        for searches in ([_read(first), _read(second)], [_read(second), _read(first)]):
            assert sam.match_representation("Acme", searches).match == first
    # With every count whole: a record that was not read, before two that differ.
    for searches in ([_read("all", unread=True, entities=twice), _read("all")],
                     [_read("all", entities=twice), _read("all", unread=True)]):
        assert sam.match_representation("Acme", searches).match == "unread"
    assert sam.match_representation("Acme", [_read("all", entities=twice), _read("all")]).match == "conflicting"
    assert sam.match_representation("Acme", [_read("all", entities=[acme]), _read("all")]).match == "registered"


@pytest.mark.parametrize("typed", [
    "a.b://acme.com", "acme.com://", "://acme.com", "www.acme.com/?next=https://acme.com/", "acme.com/a://b",
    "httpx://acme.com", "http ://acme.com",
])
def test_a_typed_address_with_a_scheme_s_mark_anywhere_but_after_http_or_https_is_not_read(typed: str) -> None:
    """Without "http:" or "https:" at its start nothing is put before it, so "://" inside it is another scheme's."""
    assert vendor.typed_site(typed) is None
    # The same mark after a scheme that is read is part of the path or the query.
    assert vendor.typed_site("https://acme.com/?next=https://other.example/") == "acme.com"
