"""SAM Entity API client: matching, parsing, errors, key hygiene."""
import logging

import httpx
import pytest

from app.sourcing import sam

KEY = "secret-key-123"


def _record(name, uei, dba=None, naics=()):
    return {
        "entityRegistration": {
            "legalBusinessName": name, "dbaName": dba, "ueiSAM": uei,
            "registrationStatus": "Active", "registrationExpirationDate": "2027-03-01",
        },
        "assertions": {"goodsAndServices": {"naicsList": [
            {"naicsCode": code, "sbaSmallBusiness": small} for code, small in naics
        ]}},
    }


def _client(handler):
    return sam.SamClient(KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _by_name(records_by_param):
    """A handler answering legalBusinessName / dbaName queries from a dict."""
    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        for param in ("legalBusinessName", "dbaName"):
            if param in params:
                return httpx.Response(200, json={"totalRecords": 0, "entityData": records_by_param.get(param, [])})
        return httpx.Response(400)
    return handler


@pytest.mark.parametrize("raw,expected", [
    ("APC, Inc.", "apc"), ("Schneider Electric IT Corporation", "schneider electric it"),
    ("ACME LLC", "acme"), ("  Dell   Technologies Co ", "dell technologies"), ("L.L.Bean", "l l bean"),
    ("Société Générale", "societe generale"), ("Acme Corp L.L.C.", "acme"),
    ("Acme LP", "acme"), ("Acme LLP", "acme"), ("Acme PLLC", "acme"), ("Acme PLC", "acme"),
    ("Acme GmbH", "acme"), ("Acme AG", "acme"), ("Acme SA", "acme"),
    ("Inc", "inc"), ("L.L.C.", "l l c"),
])
def test_normalise(raw, expected):
    assert sam.normalise(raw) == expected


async def test_one_exact_match_is_registered():
    client = _client(_by_name({"legalBusinessName": [
        _record("APC Inc", "UEI000000001", naics=[("335999", "Y"), ("423430", "N")]),
        _record("APC Logistics LLC", "UEI000000002"),
    ]}))
    finding = await client.lookup("APC")
    assert finding.match == "registered"
    assert [e.uei for e in finding.candidates] == ["UEI000000001"]
    assert finding.candidates[0].small_naics == ["335999"]
    assert finding.candidates[0].expiration_date == "2027-03-01"


async def test_a_dba_only_match_is_ambiguous():
    client = _client(_by_name({"dbaName": [_record("Zeta Holdings LLC", "UEI000000003", dba="Zeta")]}))
    finding = await client.lookup("Zeta")
    assert finding.match == "ambiguous" and finding.candidates[0].dba_name == "Zeta"


async def test_a_legal_match_and_another_entitys_dba_match_are_ambiguous_legal_first():
    records = [_record("Action Pour la Paix", "UEI000000081", dba="APC"), _record("APC Inc", "UEI000000082")]
    finding = await _client(_by_name({"legalBusinessName": records})).lookup("APC")
    assert finding.match == "ambiguous"
    assert [e.uei for e in finding.candidates] == ["UEI000000082", "UEI000000081"]


async def test_exact_matches_come_before_ranked_partials():
    records = [_record(f"Apc Part {i} LLC", f"UEI00000009{i}") for i in range(4)]
    records.append(_record("Other Co", "UEI000000099", dba="APC"))
    finding = await _client(_by_name({"legalBusinessName": records})).lookup("APC")
    assert finding.match == "ambiguous" and finding.candidates[0].uei == "UEI000000099"
    assert len(finding.candidates) == 3


async def test_partial_matches_only_are_ambiguous_top_three():
    records = [_record(f"Acme Part {i} LLC", f"UEI00000001{i}") for i in range(5)]
    finding = await _client(_by_name({"legalBusinessName": records})).lookup("Acme")
    assert finding.match == "ambiguous" and len(finding.candidates) == 3


async def test_two_exact_matches_are_ambiguous():
    records = [_record("Acme LLC", "UEI000000021"), _record("ACME Inc.", "UEI000000022")]
    finding = await _client(_by_name({"legalBusinessName": records})).lookup("Acme")
    assert finding.match == "ambiguous" and len(finding.candidates) == 2


async def test_the_same_entity_from_both_queries_counts_once():
    record = _record("Acme LLC", "UEI000000031", dba="Acme")
    finding = await _client(_by_name({"legalBusinessName": [record], "dbaName": [record]})).lookup("Acme")
    assert finding.match == "registered"


async def test_nothing_is_not_found():
    assert (await _client(_by_name({})).lookup("Zxqv")).match == "not_found"


async def test_records_without_uei_or_name_are_ignored():
    finding = await _client(_by_name({"legalBusinessName": [{"entityRegistration": {}}, "junk"]})).lookup("X")
    assert finding.match == "not_found"


async def test_queries_ask_for_active_registrations_and_pass_the_key():
    seen, headers = [], []

    def handler(request):
        seen.append(request.url.params)
        return httpx.Response(200, json={"entityData": []})

    def recording(request):
        headers.append(request.headers.get("x-api-key"))
        return handler(request)

    await _client(recording).lookup("Acme")
    assert headers == [KEY, KEY]
    assert all(p["registrationStatus"] == "A" and "api_key" not in p for p in seen)
    assert {next(k for k in ("legalBusinessName", "dbaName") if k in p) for p in seen} == {"legalBusinessName", "dbaName"}


async def test_the_search_term_is_the_cleaned_name():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"entityData": []})

    await _client(handler).lookup("Schneider Electric, Inc.")
    assert {p.get("legalBusinessName") or p.get("dbaName") for p in seen} == {"schneider electric"}


@pytest.mark.parametrize("status,note", [
    (401, sam.KEY_REFUSED), (403, sam.KEY_REFUSED), (404, sam.KEY_REFUSED), (429, sam.LIMIT_REACHED), (500, sam.UNREACHABLE),
])
async def test_http_errors_become_sam_errors(status, note):
    client = _client(lambda request: httpx.Response(status, text=f"bad {KEY}"))
    with pytest.raises(sam.SamError) as raised:
        await client.lookup("Acme")
    assert raised.value.note == note


async def test_a_connection_error_is_unreachable():
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(sam.SamError) as raised:
        await _client(handler).lookup("Acme")
    assert raised.value.note == sam.UNREACHABLE


async def test_the_key_never_reaches_the_log_or_the_error(caplog):
    caplog.set_level(logging.DEBUG)
    client = _client(lambda request: httpx.Response(500, text="oops"))
    with pytest.raises(sam.SamError) as raised:
        await client.lookup("Acme")
    assert KEY not in caplog.text and KEY not in str(raised.value)


async def test_results_are_cached_per_normalised_name():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"entityData": [_record("Acme LLC", "UEI000000041")]})

    client = _client(handler)
    await client.lookup("Acme")
    await client.lookup("ACME, LLC")
    assert len(calls) == 2  # two queries for the first lookup, none for the second


async def test_errors_are_not_cached():
    responses = iter([httpx.Response(500), httpx.Response(200, json={"entityData": []}),
                      httpx.Response(200, json={"entityData": []})])
    client = _client(lambda request: next(responses))
    with pytest.raises(sam.SamError):
        await client.lookup("Acme")
    assert (await client.lookup("Acme")).match == "not_found"


def test_configured_client_needs_a_key(monkeypatch):
    # The autouse fixture replaces get_client; configured_client is the real one.
    from app.config import get_settings

    monkeypatch.setattr(sam, "_client", None)
    monkeypatch.setattr(get_settings(), "SAM_API_KEY", None)
    assert sam.configured_client() is None
    monkeypatch.setattr(get_settings(), "SAM_API_KEY", KEY)
    assert isinstance(sam.configured_client(), sam.SamClient)


def test_a_blank_target_matches_nothing():
    no_dba = sam.SamEntity(legal_name="Acme LLC", uei="UEI000000051")
    assert sam.match("", [no_dba]).match == "not_found"
    assert sam.match("&", [no_dba]).match == "not_found"


async def test_a_blank_name_makes_no_request_and_is_not_cached():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"entityData": []})

    client = _client(handler)
    assert (await client.lookup("&")).match == "not_found"
    assert calls == [] and client._cache == {}


async def test_without_an_injected_client_lookup_opens_its_own(monkeypatch):
    real = httpx.AsyncClient
    opened = []

    def factory(**kwargs):
        opened.append(1)
        return real(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"entityData": []})), **kwargs)

    monkeypatch.setattr(sam.httpx, "AsyncClient", factory)
    client = sam.SamClient(KEY)
    assert client._http is None
    assert (await client.lookup("Acme")).match == "not_found"
    assert opened == [1]


@pytest.mark.parametrize("error", [httpx.InvalidURL("x"), RuntimeError(f"bad {KEY}")])
async def test_unexpected_exceptions_become_unreachable(error, caplog):
    def handler(request):
        raise error

    caplog.set_level(logging.DEBUG)
    with pytest.raises(sam.SamError) as raised:
        await _client(handler).lookup("Acme")
    assert raised.value.note == sam.UNREACHABLE
    assert KEY not in caplog.text


def test_the_httpx_request_log_is_redacted(caplog, monkeypatch):
    # The application logs httpx's warnings only (app.main): the filter is tried on a record it would not make.
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.INFO, logger="httpx")
    monkeypatch.setattr(logging.getLogger("httpx"), "propagate", True)
    logging.getLogger("httpx").info('HTTP Request: GET https://x/y?api_key=%s&q=1 "200 OK"', KEY)
    assert "api_key=REDACTED&q=1" in caplog.text
    assert KEY not in caplog.text

async def test_partial_candidates_are_ranked_before_the_top_three():
    records = [_record(f"Acme Part {i} LLC", f"UEI00000006{i}") for i in range(4)]
    records.append(_record("Acme Corporation of America", "UEI000000069"))
    finding = await _client(_by_name({"legalBusinessName": records})).lookup("Acme America")
    assert "UEI000000069" in [e.uei for e in finding.candidates]
    assert finding.match == "ambiguous" and len(finding.candidates) == 3


async def test_the_cache_is_capped(monkeypatch):
    monkeypatch.setattr(sam, "MAX_CACHE_ENTRIES", 3)
    client = _client(_by_name({}))
    for n in ("aa", "bb", "cc", "dd"):
        await client.lookup(n)
    assert list(client._cache) == ["bb", "cc", "dd"]


async def test_one_malformed_record_does_not_fail_the_lookup():
    bad = _record("Bad LLC", "UEI000000071")
    bad["entityRegistration"]["registrationStatus"] = {"not": "a string"}
    finding = await _client(_by_name({"legalBusinessName": [bad, _record("Acme LLC", "UEI000000072")]})).lookup("Acme")
    assert finding.match == "registered" and finding.candidates[0].uei == "UEI000000072"


async def test_unexpected_exceptions_are_logged_at_error_but_outages_are_not(caplog):
    def broken(request):
        raise RuntimeError("bug")

    def outage(request):
        raise httpx.ConnectError("down", request=request)

    for handler, level in ((broken, "ERROR"), (outage, "WARNING")):
        caplog.clear()
        with pytest.raises(sam.SamError):
            await _client(handler).lookup("Acme")
        assert [r.levelname for r in caplog.records if r.name == "app.sourcing.sam"] == [level]


async def test_a_fresh_lookup_skips_the_cache_and_refreshes_it():
    answers = iter([[], [], [_record("Acme LLC", "UEI000000041")], []])

    def handler(request):
        return httpx.Response(200, json={"entityData": next(answers)})

    client = _client(handler)
    assert (await client.lookup("Acme")).match == "not_found"
    assert (await client.lookup("Acme")).match == "not_found"  # cached
    assert (await client.lookup("Acme", fresh=True)).match == "registered"
    assert (await client.lookup("Acme")).match == "registered"  # the cache now holds the fresh answer
