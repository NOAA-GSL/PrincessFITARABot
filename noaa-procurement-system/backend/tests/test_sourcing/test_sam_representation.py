"""The Section 889 representation (FAR 52.204-26) read from a SAM registration, and the key's expiry date."""
import logging
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.sourcing import sam

KEY = "secret-key-123"
# As SAM.gov answered on 2026-12-09 (see the plan): the provision, its two answers, and links that
# carry a placeholder for the key, which nothing here passes on.
PDF_LINKS = {"farPDF": "https://api.sam.gov/SAM/file-download?api_key=REPLACE_WITH_API_KEY&pdfType=1"}


def answers(provides: object = "No", uses: object = "No") -> list[dict]:
    return [{"provisionId": "FAR 52.204-26", "listOfAnswers": [
        {"section": "52.204-26.c.1", "questionText": "Does it provide them?", "answerText": provides},
        {"section": "52.204-26.c.2", "questionText": "Does it use them?", "answerText": uses},
    ]}]


def record(name: str, uei: str, *, far: object = None, excluded: object = "N", dba: str | None = None) -> dict:
    return {
        "entityRegistration": {
            "legalBusinessName": name, "dbaName": dba, "ueiSAM": uei, "registrationStatus": "Active",
            "registrationExpirationDate": "2027-03-01", "exclusionStatusFlag": excluded,
        },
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
        {"legalBusinessName": "acme", "registrationStatus": "A", "includeSections": "entityRegistration,repsAndCerts"},
        {"dbaName": "acme", "registrationStatus": "A", "includeSections": "entityRegistration,repsAndCerts"},
    ]
    assert all(request.headers["x-api-key"] == KEY and KEY not in str(request.url) for request in seen)
    seen.clear()
    await client.lookup("Acme")
    assert [request.url.params["includeSections"] for request in seen] == ["entityRegistration,assertions"] * 2


async def test_a_sourcing_lookup_reads_no_representation_and_stores_none() -> None:
    finding = await client_for([record("Acme LLC", "ACME00000001", far=answers("Yes", "Yes"), excluded="Y")]).lookup("Acme")
    assert set(finding.candidates[0].model_dump()) == {
        "legal_name", "dba_name", "uei", "registration_status", "expiration_date", "small_naics"}


async def test_the_two_lookups_are_cached_apart() -> None:
    seen: list[httpx.Request] = []
    client = client_for([record("Acme LLC", "ACME00000001")], seen=seen)
    first = await client.lookup_representation("Acme")
    assert len(seen) == 2
    assert await client.lookup_representation("ACME, LLC") is first and len(seen) == 2
    plain = await client.lookup("Acme")
    assert len(seen) == 4 and not hasattr(plain.candidates[0], "excluded")
    assert await client.lookup_representation("Acme") is first and len(seen) == 4


async def test_a_lookup_that_failed_is_not_cached_and_says_no_more_than_the_sourcing_lookup(
        caplog: pytest.LogCaptureFixture) -> None:
    replies = iter([httpx.Response(429, text=f"slow down {KEY}"), httpx.Response(200, json={"entityData": []}),
                    httpx.Response(200, json={"entityData": []})])
    client = sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies))))
    with caplog.at_level(logging.DEBUG), pytest.raises(sam.SamError) as raised:
        await client.lookup_representation("Acme")
    assert raised.value.note == sam.LIMIT_REACHED and KEY not in str(raised.value) and KEY not in caplog.text
    assert (await client.lookup_representation("Acme")).match == "not_found"


async def test_a_name_of_no_letters_or_digits_asks_nothing() -> None:
    seen: list[httpx.Request] = []
    assert (await client_for([], seen=seen).lookup_representation("&")).match == "not_found"
    assert seen == []


async def test_nothing_of_the_links_sam_returns_is_kept() -> None:
    finding = await client_for([record("Acme LLC", "ACME00000001")]).lookup_representation("Acme")
    assert "api_key" not in finding.model_dump_json() and "file-download" not in finding.model_dump_json()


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


def test_past_its_expiry_the_key_is_said_to_have_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    expires(monkeypatch, date(2026, 12, 9))
    assert sam.key_expiry(date(2026, 12, 10)) == sam.KeyExpiry(date(2026, 12, 9), True)
    expires(monkeypatch, date(2020, 1, 1))
    assert sam.key_expiry(date(2026, 12, 10)).sentence == (
        "The SAM.gov API key is recorded as having expired on 2020-01-01 (SAM_API_KEY_EXPIRES): it needs renewing.")
