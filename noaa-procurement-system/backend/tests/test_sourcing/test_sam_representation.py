"""The Section 889 representation (FAR 52.204-26) read from a SAM registration, and the key's expiry date."""
import logging
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.sourcing import sam

KEY = "secret-key-123"
# What the lookup of a representation asks SAM.gov to send: the registration, the core data (for the entity's
# website) and the representations.
SECTIONS = "entityRegistration,coreData,repsAndCerts"
# As SAM.gov answered on 2026-12-09 (see the plan): the provision, its two answers, and links that
# carry a placeholder for the key, which nothing here passes on.
PDF_LINKS = {"farPDF": "https://api.sam.gov/SAM/file-download?api_key=REPLACE_WITH_API_KEY&pdfType=1"}


def answers(provides: object = "No", uses: object = "No") -> list[dict]:
    return [{"provisionId": "FAR 52.204-26", "listOfAnswers": [
        {"section": "52.204-26.c.1", "questionText": "Does it provide them?", "answerText": provides},
        {"section": "52.204-26.c.2", "questionText": "Does it use them?", "answerText": uses},
    ]}]


# Said for ``website`` to leave the whole of ``coreData`` out of a record.
NO_CORE_DATA = object()
# What else stands under ``coreData`` in an answer (shaped as SAM.gov answered on 2026-12-11; made up): never read.
ADDRESS = {"addressLine1": "17 Quillfeather Row", "city": "Testville", "stateOrProvinceCode": "CO", "zipCode": "80000"}


def record(name: str, uei: str, *, far: object = None, excluded: object = "N", dba: str | None = None,
           website: object = "http://www.acme.com") -> dict:
    """One registration as SAM.gov sends it. Its website is Acme's unless another is given."""
    core = {} if website is NO_CORE_DATA else {"coreData": {
        "entityInformation": {"entityURL": website, "entityDivisionName": None, "entityDivisionNumber": None,
                              "entityStartDate": "2001-05-27", "fiscalYearEndCloseDate": "12/30",
                              "submissionDate": "2026-11-02"},
        "physicalAddress": dict(ADDRESS), "mailingAddress": dict(ADDRESS),
    }}
    return {
        "entityRegistration": {
            "legalBusinessName": name, "dbaName": dba, "ueiSAM": uei, "registrationStatus": "Active",
            "registrationExpirationDate": "2027-03-01", "exclusionStatusFlag": excluded,
        },
        **core,
        "repsAndCerts": {
            "certifications": {"fARResponses": [
                {"provisionId": "FAR 52.212-3", "listOfAnswers": [{"section": "52.212-3.b", "answerText": "Yes"}]},
                *(answers() if far is None else far),
            ]},
            "pdfLinks": PDF_LINKS,
        },
    }


def client_for(legal: list[dict], dba: list[dict] | None = None, seen: list | None = None) -> sam.SamClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        found = legal if "legalBusinessName" in request.url.params else (dba or [])
        return httpx.Response(200, json={"totalRecords": len(found), "entityData": found})
    return sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_both_answers_and_the_exclusion_flag_are_read_from_the_one_registration() -> None:
    finding = await client_for([record("Acme Supply LLC", "ACME00000001")]).lookup_representation("Acme Supply")
    assert finding.match == "registered"
    [entity] = finding.candidates
    assert (entity.legal_name, entity.uei, entity.expiration_date) == ("Acme Supply LLC", "ACME00000001", "2027-03-01")
    assert (entity.provides_covered_telecom, entity.uses_covered_telecom, entity.excluded) == (False, False, False)


@pytest.mark.parametrize(("provides", "uses", "read"), [
    ("Yes", "No", (True, False)), ("No", "Yes", (False, True)), ("YES", " no ", (True, False)),
    ("Maybe", "No", (None, False)), (None, "No", (None, False)), (True, "No", (None, False)), ("", "", (None, None)),
])
async def test_an_answer_is_yes_no_or_not_read(provides: object, uses: object, read: tuple) -> None:
    found = [record("Acme LLC", "ACME00000001", far=answers(provides, uses))]
    [entity] = (await client_for(found).lookup_representation("Acme")).candidates
    assert (entity.provides_covered_telecom, entity.uses_covered_telecom) == read


@pytest.mark.parametrize("far", [
    [],
    [{"provisionId": "FAR 52.204-26"}],
    [{"provisionId": "FAR 52.204-26", "listOfAnswers": "none"}],
    [{"provisionId": "FAR 52.204-24", "listOfAnswers": answers("No", "No")[0]["listOfAnswers"]}],
    ["junk", None],
], ids=["no provision", "no answers", "answers that are no list", "another provision", "junk"])
async def test_a_registration_without_the_provision_has_neither_answer(far: list) -> None:
    [entity] = (await client_for([record("Acme LLC", "ACME00000001", far=far)]).lookup_representation("Acme")).candidates
    assert (entity.provides_covered_telecom, entity.uses_covered_telecom) == (None, None)


async def test_a_registration_with_no_representations_at_all_has_neither_answer() -> None:
    bare = record("Acme LLC", "ACME00000001")
    for missing in ({}, None, "junk", {"certifications": None}, {"certifications": {"fARResponses": "junk"}}):
        bare["repsAndCerts"] = missing
        [entity] = (await client_for([bare]).lookup_representation("Acme")).candidates
        assert (entity.provides_covered_telecom, entity.uses_covered_telecom) == (None, None)


async def test_an_answer_given_twice_differently_is_not_read() -> None:
    twice = answers("No", "No") + answers("Yes", "No")
    [entity] = (await client_for([record("Acme LLC", "ACME00000001", far=twice)]).lookup_representation("Acme")).candidates
    assert (entity.provides_covered_telecom, entity.uses_covered_telecom) == (None, False)


@pytest.mark.parametrize(("flag", "excluded"), [("Y", True), ("N", False), (" y ", True), ("", None), (None, None),
                                                ("D", None), (1, None)])
async def test_the_exclusion_flag_is_yes_no_or_not_read(flag: object, excluded: bool | None) -> None:
    [entity] = (await client_for([record("Acme LLC", "ACME00000001", excluded=flag)]).lookup_representation("Acme")).candidates
    assert entity.excluded is excluded


async def test_the_matching_is_the_sourcing_lookups_own() -> None:
    """Exactly one legal-name match, and no other registration that could equally be the company."""
    one, other = record("Acme LLC", "ACME00000001"), record("ACME Inc.", "ACME00000002")
    assert (await client_for([one, other]).lookup_representation("Acme")).match == "ambiguous"
    assert (await client_for([record("Acme Parts LLC", "ACME00000003")]).lookup_representation("Acme")).match == "ambiguous"
    traded = record("Zeta Holdings LLC", "ZETA00000001", dba="Acme")
    assert (await client_for([], [traded]).lookup_representation("Acme")).match == "ambiguous"
    assert (await client_for([one], [traded]).lookup_representation("Acme")).match == "ambiguous"
    assert (await client_for([]).lookup_representation("Acme")).match == "not_found"
    assert (await client_for([one], [one]).lookup_representation("ACME, L.L.C.")).match == "registered"


async def test_only_this_lookup_asks_for_the_representations() -> None:
    seen: list[httpx.Request] = []
    client = client_for([record("Acme LLC", "ACME00000001")], seen=seen)
    await client.lookup_representation("Acme, LLC")
    assert [dict(request.url.params) for request in seen] == [
        {"legalBusinessName": "acme", "registrationStatus": "A", "includeSections": SECTIONS},
        {"dbaName": "acme", "registrationStatus": "A", "includeSections": SECTIONS},
    ]
    assert all(request.headers["x-api-key"] == KEY and KEY not in str(request.url) for request in seen)
    seen.clear()
    await client.lookup("Acme")
    assert [request.url.params["includeSections"] for request in seen] == ["entityRegistration,assertions"] * 2


async def test_a_sourcing_lookup_reads_no_representation_and_stores_none() -> None:
    finding = await client_for([record("Acme LLC", "ACME00000001", far=answers("Yes", "Yes"), excluded="Y")]).lookup("Acme")
    assert set(finding.candidates[0].model_dump()) == {
        "legal_name", "dba_name", "uei", "registration_status", "expiration_date", "small_naics"}


async def test_a_representation_is_never_answered_from_a_cache_and_the_sourcing_lookup_still_is() -> None:
    """What a registration says today is what a tick rests on: it is read each time it is asked for."""
    seen: list[httpx.Request] = []
    client = client_for([record("Acme LLC", "ACME00000001")], seen=seen)
    first = await client.lookup_representation("Acme")
    assert len(seen) == 2
    again = await client.lookup_representation("ACME, LLC")
    assert again == first and again is not first and len(seen) == 4
    plain = await client.lookup("Acme")
    assert len(seen) == 6 and not hasattr(plain.candidates[0], "excluded")
    assert await client.lookup("Acme") is plain and len(seen) == 6
    await client.lookup_representation("Acme")
    assert len(seen) == 8


async def test_a_registration_excluded_after_a_first_lookup_is_read_as_excluded_by_the_next() -> None:
    found = [record("Acme LLC", "ACME00000001")]
    client = client_for(found)
    assert (await client.lookup_representation("Acme")).candidates[0].excluded is False
    found[0]["entityRegistration"]["exclusionStatusFlag"] = "Y"
    assert (await client.lookup_representation("Acme")).candidates[0].excluded is True


async def test_a_lookup_that_failed_is_not_cached_and_says_no_more_than_the_sourcing_lookup(
        caplog: pytest.LogCaptureFixture) -> None:
    none = {"totalRecords": 0, "entityData": []}
    replies = iter([httpx.Response(429, text=f"slow down {KEY}"), httpx.Response(200, json=none),
                    httpx.Response(200, json=none)])
    client = sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies))))
    with caplog.at_level(logging.DEBUG), pytest.raises(sam.SamError) as raised:
        await client.lookup_representation("Acme")
    assert raised.value.note == sam.LIMIT_REACHED and KEY not in str(raised.value) and KEY not in caplog.text
    assert (await client.lookup_representation("Acme")).match == "not_found"


# ── whether every registration SAM holds under the name was read ─────────────

def answering(legal: object, dba: object = None) -> sam.SamClient:
    """A client whose two searches are answered with these bodies, whatever they are."""
    none = {"totalRecords": 0, "entityData": []}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=legal if "legalBusinessName" in request.url.params else
                              none if dba is None else dba)
    return sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_more_registrations_than_the_answer_holds_is_a_finding_of_its_own_with_no_candidate() -> None:
    """SAM says 25 match and sends some: another registration of the very name may be among the rest."""
    page = [record("Acme LLC", "ACME00000001")] + [record(f"Acme Parts {n} LLC", f"ACMEPARTS{n:03d}") for n in range(9)]
    one = {"totalRecords": 1, "entityData": [record("Acme LLC", "ACME00000001")]}
    for legal, dba in (({"totalRecords": 25, "entityData": page}, None),
                       ({"totalRecords": 2, "entityData": one["entityData"]}, None),
                       (one, {"totalRecords": 1, "entityData": []}),
                       (one, {"totalRecords": 11, "entityData": page})):
        finding = await answering(legal, dba).lookup_representation("Acme")
        assert (finding.match, finding.candidates) == ("more", [])
    assert (await answering(one).lookup_representation("Acme")).match == "registered"


@pytest.mark.parametrize("total", [None, "1", 1.0, True, -1, [1], {}], ids=repr)
async def test_a_count_that_is_missing_or_no_count_is_a_finding_of_its_own_with_no_candidate(total: object) -> None:
    """Without SAM's own count nothing says that the registrations sent are all there are. True is no count."""
    found = {"totalRecords": total, "entityData": [record("Acme LLC", "ACME00000001")]}
    good = {"totalRecords": 1, "entityData": found["entityData"]}
    for legal, dba in ((found, None), (good, {"totalRecords": total, "entityData": []})):
        finding = await answering(legal, dba).lookup_representation("Acme")
        assert (finding.match, finding.candidates) == ("uncounted", [])
    without = {"entityData": [record("Acme LLC", "ACME00000001")]}
    assert (await answering(without).lookup_representation("Acme")).match == "uncounted"
    assert (await answering(good, {"entityData": []}).lookup_representation("Acme")).match == "uncounted"


def unreadable_records() -> list[object]:
    number_for_a_date = record("ACME Inc.", "ACME00000002", far=answers("Yes", "Yes"))
    number_for_a_date["entityRegistration"]["registrationExpirationDate"] = 20270301
    no_identifier = record("ACME Inc.", "ACME00000002")
    del no_identifier["entityRegistration"]["ueiSAM"]
    no_name = record("ACME Inc.", "ACME00000002")
    no_name["entityRegistration"]["legalBusinessName"] = None
    return [number_for_a_date, no_identifier, no_name, {"entityRegistration": "junk"}, "junk", None]


@pytest.mark.parametrize("unreadable", unreadable_records(),
                         ids=["a number for a date", "no identifier", "no name", "no registration", "text", "nothing"])
async def test_a_record_that_cannot_be_read_is_a_finding_of_its_own_with_no_candidate(unreadable: object) -> None:
    """It may be a second registration of the very name: the one beside it is not taken as the only one."""
    one = record("Acme LLC", "ACME00000001")
    for legal, dba in (([one, unreadable], []), ([one], [unreadable]), ([unreadable], [])):
        finding = await client_for(legal, dba).lookup_representation("Acme")
        assert (finding.match, finding.candidates) == ("unread", [])


@pytest.mark.parametrize("body", [
    {"error": {"code": "INTERNAL", "message": "try later"}}, {"totalRecords": 0}, {"totalRecords": 0, "entityData": None},
    {"totalRecords": 1, "entityData": {"entityRegistration": {}}}, {"totalRecords": 0, "entityData": ""}, [], "text",
], ids=["an error", "no list", "null", "an object", "text for a list", "a list", "text"])
async def test_an_answer_that_holds_no_list_of_registrations_is_not_read_as_none_registered(
        body: object, caplog: pytest.LogCaptureFixture) -> None:
    """HTTP 200 and JSON, but no list under entityData: whether anything is registered is not known."""
    one = {"totalRecords": 1, "entityData": [record("Acme LLC", "ACME00000001")]}
    for legal, dba in ((body, None), (one, body)):
        with caplog.at_level(logging.DEBUG), pytest.raises(sam.SamError) as raised:
            await answering(legal, dba).lookup_representation("Acme")
        assert raised.value.note == sam.UNREACHABLE
    assert "Acme" not in caplog.text and "try later" not in caplog.text


async def test_the_sourcing_lookup_reads_such_answers_as_it_did() -> None:
    """Only the representation lookup asks for SAM's count and a list: the sourcing checks are as they were."""
    found = [record("Acme LLC", "ACME00000001")]
    assert (await answering({"totalRecords": 25, "entityData": found}).lookup("Acme")).match == "registered"
    assert (await answering({"entityData": found}, {"entityData": []}).lookup("Acme")).match == "registered"
    assert (await answering({"entityData": [*found, "junk"]}, {}).lookup("Acme")).match == "registered"
    assert (await answering({"error": "try later"}, {}).lookup("Acme")).match == "not_found"


async def test_a_404_is_an_answer_of_its_own_to_this_lookup_and_a_refused_key_to_the_sourcing_lookup(
        caplog: pytest.LogCaptureFixture) -> None:
    client = sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(404, text=f"no such page {KEY}"))))
    with caplog.at_level(logging.DEBUG), pytest.raises(sam.SamError) as raised:
        await client.lookup_representation("Acme")
    assert raised.value.note == sam.NO_SUCH_ADDRESS == "SAM answered HTTP 404."
    with caplog.at_level(logging.DEBUG), pytest.raises(sam.SamError) as raised:
        await client.lookup("Acme")
    assert raised.value.note == sam.KEY_REFUSED
    assert KEY not in caplog.text
    for status in (401, 403):
        refusing = sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request, status=status: httpx.Response(status))))
        with pytest.raises(sam.SamError) as raised:
            await refusing.lookup_representation("Acme")
        assert raised.value.note == sam.KEY_REFUSED


async def test_a_name_of_no_letters_or_digits_asks_nothing() -> None:
    seen: list[httpx.Request] = []
    assert (await client_for([], seen=seen).lookup_representation("&")).match == "not_found"
    assert seen == []


async def test_nothing_of_the_links_sam_returns_is_kept() -> None:
    finding = await client_for([record("Acme LLC", "ACME00000001")]).lookup_representation("Acme")
    assert "api_key" not in finding.model_dump_json() and "file-download" not in finding.model_dump_json()


async def test_of_the_core_data_only_the_website_is_kept_as_sam_gives_it() -> None:
    finding = await client_for([record("Acme LLC", "ACME00000001", website="HTTP://WWW.Acme.com/a")]
                               ).lookup_representation("Acme")
    [entity] = finding.candidates
    assert entity.website == "HTTP://WWW.Acme.com/a"
    assert set(entity.model_dump()) == {
        "legal_name", "dba_name", "uei", "registration_status", "expiration_date", "small_naics",
        "provides_covered_telecom", "uses_covered_telecom", "excluded", "website"}
    for part in ("Quillfeather", "Testville", "2001-05-27", "12/30", "2026-11-02"):
        assert part not in finding.model_dump_json()


@pytest.mark.parametrize("website", [None, "", "   ", 42, True, ["http://www.acme.com"], {"url": "http://www.acme.com"}],
                         ids=repr)
async def test_a_website_that_is_no_text_is_none(website: object) -> None:
    [entity] = (await client_for([record("Acme LLC", "ACME00000001", website=website)]
                                 ).lookup_representation("Acme")).candidates
    assert entity.website is None


async def test_a_registration_without_core_data_or_with_junk_for_it_has_no_website() -> None:
    bare = record("Acme LLC", "ACME00000001", website=NO_CORE_DATA)
    [entity] = (await client_for([bare]).lookup_representation("Acme")).candidates
    assert entity.website is None
    for junk in (None, "junk", [], {"entityInformation": None}, {"entityInformation": "junk"},
                 {"entityInformation": ["http://www.acme.com"]}, {"entityInformation": {}}):
        bare["coreData"] = junk
        finding = await client_for([bare]).lookup_representation("Acme")
        assert finding.match == "registered" and finding.candidates[0].website is None


async def test_two_records_of_one_identifier_with_different_websites_do_not_say_the_same() -> None:
    one, other = record("Acme LLC", "ACME00000001"), record("Acme LLC", "ACME00000001", website="http://acme.example")
    assert (await client_for([one, other]).lookup_representation("Acme")).match == "conflicting"
    assert (await client_for([one], [other]).lookup_representation("Acme")).match == "conflicting"


# ── the key's expiry date ────────────────────────────────────────────────────

def expires(monkeypatch: pytest.MonkeyPatch, day: date | None) -> None:
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", day)


def test_no_expiry_date_is_set_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SAM_API_KEY_EXPIRES", raising=False)
    assert Settings(_env_file=None).SAM_API_KEY_EXPIRES is None
    assert Settings(_env_file=None, SAM_API_KEY_EXPIRES="").SAM_API_KEY_EXPIRES is None
    assert Settings(_env_file=None, SAM_API_KEY_EXPIRES="  ").SAM_API_KEY_EXPIRES is None


def test_the_expiry_date_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAM_API_KEY_EXPIRES", " 2027-03-09 ")
    assert Settings(_env_file=None).SAM_API_KEY_EXPIRES == date(2027, 3, 9)


@pytest.mark.parametrize("written", ["soon", "03/09/2027", "2027-3-9", "20270309", "2027-02-30", "2027-03-09T00:00:00",
                                     "1800000000"])
def test_an_expiry_date_that_cannot_be_read_stops_the_application_with_a_sentence(
        monkeypatch: pytest.MonkeyPatch, written: str) -> None:
    monkeypatch.delenv("SAM_API_KEY_EXPIRES", raising=False)
    with pytest.raises(ValidationError) as refused:
        Settings(_env_file=None, SAM_API_KEY_EXPIRES=written)
    assert "SAM_API_KEY_EXPIRES" in str(refused.value)
    assert "must be a date written as YYYY-MM-DD, for example 2027-03-31, or be left unset" in str(refused.value)


def test_nothing_is_said_of_the_key_without_an_expiry_date_or_well_before_it(monkeypatch: pytest.MonkeyPatch) -> None:
    today = date(2026, 12, 10)
    expires(monkeypatch, None)
    assert sam.key_expiry(today) is None
    expires(monkeypatch, date(2026, 12, 25))            # fifteen days off
    assert sam.key_expiry(today) is None


@pytest.mark.parametrize("day", [date(2026, 12, 24), date(2026, 12, 11), date(2026, 12, 10)],
                         ids=["fourteen days off", "tomorrow", "today"])
def test_within_fourteen_days_of_its_expiry_the_key_is_said_to_need_renewing(monkeypatch: pytest.MonkeyPatch,
                                                                              day: date) -> None:
    expires(monkeypatch, day)
    assert sam.key_expiry(date(2026, 12, 10)) == sam.KeyExpiry(day, False)
    assert sam.KeyExpiry(date(2026, 12, 24), False).sentence == (
        "The SAM.gov API key is recorded as expiring on 2026-12-24 (SAM_API_KEY_EXPIRES): it needs renewing.")


def test_today_is_the_date_by_utc_and_what_the_key_s_date_is_compared_with(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime
    before = datetime.now(UTC).date()
    assert before <= sam.today() <= datetime.now(UTC).date()
    expires(monkeypatch, date(2031, 5, 20))
    monkeypatch.setattr(sam, "today", lambda: date(2031, 5, 21))
    assert sam.key_expiry() == sam.KeyExpiry(date(2031, 5, 20), True)
    monkeypatch.setattr(sam, "today", lambda: date(2031, 5, 6))
    assert sam.key_expiry() == sam.KeyExpiry(date(2031, 5, 20), False)
    monkeypatch.setattr(sam, "today", lambda: date(2031, 5, 5))
    assert sam.key_expiry() is None


def test_today_is_the_day_it_is_by_utc_when_the_machine_s_own_day_is_another(monkeypatch: pytest.MonkeyPatch) -> None:
    """Half past midnight by UTC is still the evening before in Colorado: the day is UTC's, wherever the machine is."""
    from datetime import UTC, datetime, timedelta, timezone

    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:  # type: ignore[override]
            at = datetime(2031, 5, 21, 0, 30, tzinfo=UTC)
            return at.astimezone(tz) if tz is not None else at.astimezone(timezone(timedelta(hours=-6))).replace(tzinfo=None)

    monkeypatch.setattr(sam, "datetime", Clock)
    assert Clock.now().date() == date(2031, 5, 20)
    assert sam.today() == date(2031, 5, 21)


def test_past_its_expiry_the_key_is_said_to_have_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    expires(monkeypatch, date(2026, 12, 9))
    assert sam.key_expiry(date(2026, 12, 10)) == sam.KeyExpiry(date(2026, 12, 9), True)
    expires(monkeypatch, date(2020, 1, 1))
    assert sam.key_expiry(date(2026, 12, 10)).sentence == (
        "The SAM.gov API key is recorded as having expired on 2020-01-01 (SAM_API_KEY_EXPIRES): it needs renewing.")


@pytest.mark.parametrize("total", [0, 1], ids=["none beside one record", "one beside two records"])
async def test_a_count_below_the_records_that_came_with_it_counts_nothing(total: int) -> None:
    """ "all" is what SAM's count says when it is the number of records sent, and only then.

    A count below them is a count that was given and read: it is a finding of its own ("miscounted"),
    not that of a count that was missing or no count.
    """
    sent = [record("Acme LLC", "ACME00000001"), record("Acme Parts LLC", "ACMEPARTS001")][:total + 1]
    finding = await answering({"totalRecords": total, "entityData": sent}).lookup_representation("Acme")
    assert finding.match == "miscounted" and finding.candidates == []
    assert sam.read_representations({"totalRecords": total, "entityData": sent}).count == "miscounted"
    assert sam.read_representations({"totalRecords": len(sent), "entityData": sent}).count == "all"
    assert sam.read_representations({"totalRecords": len(sent) + 1, "entityData": sent}).count == "more"
    # The trading names alike.
    one = {"totalRecords": 1, "entityData": [record("Acme LLC", "ACME00000001")]}
    finding = await answering(one, {"totalRecords": 0, "entityData": [record("Acme LLC", "ACME00000001")]}
                              ).lookup_representation("Acme")
    assert finding.match == "miscounted" and finding.candidates == []
    # A count that could not be read for one search is said before one that is too small for the other.
    finding = await answering({"totalRecords": 0, "entityData": [record("Acme LLC", "ACME00000001")]},
                              {"entityData": []}).lookup_representation("Acme")
    assert finding.match == "uncounted"


@pytest.mark.parametrize("other", [
    record("Acme LLC", "ACME00000001", excluded="Y"), record("Acme LLC", "ACME00000001", far=answers("Yes", "No")),
    record("Acme Holdings LLC", "ACME00000001"),
], ids=["excluded in one", "a yes in one", "another name"])
async def test_two_records_of_one_identifier_that_do_not_say_the_same_are_a_finding_of_their_own(other: dict) -> None:
    """Neither order makes the later one the registration: both were read, they conflict, and there is no candidate."""
    clean = record("Acme LLC", "ACME00000001")
    for sent in ([other, clean], [clean, other]):
        finding = await client_for(sent).lookup_representation("Acme")
        assert finding.match == "conflicting" and finding.candidates == []
    # One in each of the two searches alike.
    finding = await client_for([clean], [other]).lookup_representation("Acme")
    assert finding.match == "conflicting" and finding.candidates == []
    # A record that could not be read at all is said first: that is what is known of the answer as a whole.
    finding = await client_for([clean, other, "junk"]).lookup_representation("Acme")
    assert finding.match == "unread" and finding.candidates == []


async def test_one_registration_sent_twice_and_alike_is_the_one_registration() -> None:
    """By its legal name and again by its trading name: the same record, read once."""
    same = record("Acme LLC", "ACME00000001", dba="Acme")
    finding = await client_for([same], [same]).lookup_representation("Acme")
    assert finding.match == "registered" and [found.uei for found in finding.candidates] == ["ACME00000001"]
