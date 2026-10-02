"""Tests for turning a search reply into validated price sources."""
import json
from datetime import date

import httpx
import pytest

from app.llm.base import SearchCitation, SearchResult
from app.research import findings
from app.research.findings import ResearchContext, UnreadableReply, build_sources

# conftest replaces findings.resolve_redirect; keep the real one to test it.
real_resolve_redirect = findings.resolve_redirect

TODAY = date(2026, 10, 2)
REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"


def _candidate(**overrides: object) -> dict:
    return {
        "source_name": "CDW",
        "url": "https://www.cdw.com/product/rs-900/123",
        "unit_price": 6100.5,
        "source_type": "commercial_catalog",
        "note": "List price",
        **overrides,
    }


def _result(candidates: list[dict], domains: tuple[str, ...] = ("cdw.com",)) -> SearchResult:
    return SearchResult(
        text=json.dumps(candidates),
        citations=[SearchCitation(domain=d, title=d, uri=REDIRECT) for d in domains],
    )


def _build(result: SearchResult, vendor: str | None = None) -> list:
    context = ResearchContext(vendor_names=[vendor] if vendor else [])
    return build_sources(result, context, today=TODAY)


def test_a_grounded_candidate_becomes_an_agent_source() -> None:
    [source] = _build(_result([_candidate()]))
    assert source.found_by == "agent"
    assert source.name == "CDW"
    assert source.unit_price == 6100.5
    assert source.source_type == "commercial_catalog"
    assert source.as_of_date == "2026-10-02"
    assert source.note == "List price"
    assert source.reference == "https://www.cdw.com/product/rs-900/123"
    assert source.id


def test_reply_wrapped_in_a_code_fence_is_read() -> None:
    result = _result([_candidate()])
    result.text = f"Here you go:\n```json\n{result.text}\n```\n"
    assert len(_build(result)) == 1


@pytest.mark.parametrize("text", ["no json here", "{\"a\": 1}", "[1, 2", ""])
def test_a_reply_that_is_not_a_json_array_is_unreadable(text: str) -> None:
    with pytest.raises(UnreadableReply):
        _build(SearchResult(text=text))


def test_an_empty_array_means_nothing_was_found() -> None:
    assert _build(_result([])) == []


def test_a_candidate_from_a_site_the_search_did_not_return_is_dropped() -> None:
    assert _build(_result([_candidate(url="https://made-up.example.com/x")])) == []


def test_subdomains_of_a_cited_site_count() -> None:
    result = _result([_candidate(url="https://shop.cdw.com/p/1")])
    assert len(_build(result)) == 1


@pytest.mark.parametrize("url", ["ftp://cdw.com/x", "cdw.com/x", "", None, 12])
def test_a_candidate_without_a_web_address_is_dropped(url: object) -> None:
    assert _build(_result([_candidate(url=url)])) == []


@pytest.mark.parametrize("price", [0, -5, 1e12, "free", None])
def test_a_candidate_with_an_unusable_price_is_dropped(price: object) -> None:
    assert _build(_result([_candidate(unit_price=price)])) == []


def test_a_price_written_as_text_is_read() -> None:
    [source] = _build(_result([_candidate(unit_price="$13,276.99")]))
    assert source.unit_price == 13276.99


@pytest.mark.parametrize(
    ("vendor", "candidate"),
    [
        ("CDW Government LLC", _candidate()),
        ("Acme Reseller, Inc.", _candidate(source_name="Acme Reseller")),
    ],
)
def test_the_quoting_vendor_is_never_a_source(vendor: str, candidate: dict) -> None:
    assert _build(_result([candidate]), vendor=vendor) == []


def test_one_source_per_site_and_at_most_three() -> None:
    domains = ("cdw.com", "gsaadvantage.gov", "dell.com", "bhphotovideo.com")
    candidates = [_candidate(url=f"https://{d}/p", source_name=d) for d in domains]
    candidates.insert(1, _candidate(url="https://www.cdw.com/other", source_name="CDW again"))
    sources = _build(_result(candidates, domains))
    assert [s.name for s in sources] == ["cdw.com", "gsaadvantage.gov", "dell.com"]


def test_an_unknown_source_type_becomes_other() -> None:
    [source] = _build(_result([_candidate(source_type="blog")]))
    assert source.source_type == "other"


def test_a_long_note_is_cut() -> None:
    [source] = _build(_result([_candidate(note="x" * 500)]))
    assert len(source.note) == 200


def test_the_resolved_page_is_stored_when_it_is_on_the_same_site(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        findings, "resolve_redirect", lambda uri: "https://www.cdw.com/product/real-page"
    )
    [source] = _build(_result([_candidate()]))
    assert source.reference == "https://www.cdw.com/product/real-page"


def test_a_redirect_to_another_site_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: "https://elsewhere.example/x")
    [source] = _build(_result([_candidate()]))
    assert source.reference == "https://www.cdw.com/product/rs-900/123"


def test_resolve_redirect_reads_the_location_without_following(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    def fake_get(url: str, **kwargs: object) -> httpx.Response:
        calls.append({"url": url, **kwargs})
        return httpx.Response(302, headers={"location": "https://www.cdw.com/p/1"})

    monkeypatch.setattr(httpx, "get", fake_get)
    assert real_resolve_redirect(REDIRECT) == "https://www.cdw.com/p/1"
    assert calls[0]["follow_redirects"] is False


def test_resolve_redirect_only_asks_the_grounding_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("must not be called"))
    assert real_resolve_redirect("https://evil.example.com/redirect") is None


def test_resolve_redirect_gives_up_quietly(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("blocked")

    monkeypatch.setattr(httpx, "get", boom)
    assert real_resolve_redirect(REDIRECT) is None
    monkeypatch.setattr(httpx, "get", lambda url, **k: httpx.Response(200))
    assert real_resolve_redirect(REDIRECT) is None


# --- reading the reply ------------------------------------------------------

def _cite(domain: str, n: int) -> SearchCitation:
    return SearchCitation(domain=domain, title=domain, uri=f"{REDIRECT}{n}")


def test_brackets_in_the_prose_do_not_hide_the_array() -> None:
    result = _result([_candidate()])
    result.text = f"The listing [1] shows the price.\n{result.text}\nSources: [1] cdw.com, [2]"
    assert len(_build(result)) == 1


def test_an_array_inside_an_object_is_read() -> None:
    result = _result([_candidate()])
    result.text = f'{{"results": {result.text}}}'
    assert len(_build(result)) == 1


def test_a_json_fence_is_preferred_over_an_earlier_array() -> None:
    earlier = json.dumps([_candidate(url="https://dell.com/p", source_name="Dell")])
    fenced = json.dumps([_candidate()])
    result = SearchResult(
        text=f"First guess: {earlier}\n```json\n{fenced}\n```\nSee [1].",
        citations=[_cite("cdw.com", 1), _cite("dell.com", 2)],
    )
    assert [s.name for s in _build(result)] == ["CDW"]


def test_an_empty_array_after_prose_means_nothing_was_found() -> None:
    assert _build(SearchResult(text="Nothing reliable came up [1].\n[]")) == []


@pytest.mark.parametrize(
    "text",
    ["see [1] and [2]", "[1, 2]", "[1, {\"a\": 2}]", "```json\n{\"a\": 1}\n```", "[{\"a\": 1}"],
)
def test_a_reply_with_no_array_of_candidates_is_unreadable(text: str) -> None:
    with pytest.raises(UnreadableReply):
        _build(SearchResult(text=text))


def test_one_malformed_candidate_does_not_spoil_the_reply() -> None:
    candidates = [
        _candidate(url="https://[cdw.com/x"),
        _candidate(url="https://dell.com/p", source_name="Dell", source_type=["catalog"]),
        _candidate(url="https://gsaadvantage.gov/p", source_name="GSA", source_type={"a": 1}),
        _candidate(),
    ]
    sources = _build(_result(candidates, ("cdw.com", "dell.com", "gsaadvantage.gov")))
    assert [(s.name, s.source_type) for s in sources] == [
        ("Dell", "other"), ("GSA", "other"), ("CDW", "commercial_catalog"),
    ]


def test_only_the_first_ten_candidates_are_read() -> None:
    junk = [_candidate(url="https://made-up.example.com/x")] * 10
    assert _build(_result([*junk, _candidate()])) == []
    assert len(_build(_result([*junk[:9], _candidate()]))) == 1


# --- web addresses ----------------------------------------------------------

@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example\\@cdw.com/x",
        "https://evil.example\\.cdw.com/x",
        "https://user@cdw.com/x",
        "https://user:secret@cdw.com/x",
        "https://cdw.com/a b",
        "https://cdw.com/a\nb",
        "https://cdw.com/a\tb",
        "https://cdw.com/a\x00b",
        "https://cdw.com/a\x7fb",
    ],
)
def test_a_candidate_with_a_suspect_address_is_dropped(url: str) -> None:
    assert _build(_result([_candidate(url=url)])) == []


@pytest.mark.parametrize("url", ["https://com/x", "https://localhost/x", "https://cdw/x"])
def test_a_host_without_a_dot_is_never_a_cited_site(url: str) -> None:
    assert _build(_result([_candidate(url=url)], ("cdw.com", "localhost", "cdw"))) == []


def test_a_lookalike_site_is_not_the_cited_site() -> None:
    assert _build(_result([_candidate(url="https://notcdw.com/p")])) == []
    assert _build(_result([_candidate(url="https://cdw.com/p")], ("notcdw.com",))) == []
    assert _build(_result([_candidate(url="https://cdw.com.evil.example/p")])) == []


def test_lookalike_sites_are_not_duplicates_of_each_other() -> None:
    candidates = [
        _candidate(url="https://cdw.com/p", source_name="First"),
        _candidate(url="https://notcdw.com/p", source_name="Second"),
    ]
    sources = _build(_result(candidates, ("cdw.com", "notcdw.com")))
    assert [s.name for s in sources] == ["First", "Second"]


def test_a_redirect_to_a_lookalike_site_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: "https://notcdw.com/x")
    [source] = _build(_result([_candidate()]))
    assert source.reference == "https://www.cdw.com/product/rs-900/123"


# --- which page is cited ----------------------------------------------------

def test_with_several_citations_for_a_site_the_models_address_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = {
        f"{REDIRECT}1": "https://www.cdw.com/product/some-other-item",
        f"{REDIRECT}2": "https://www.cdw.com/product/yet-another-item",
    }
    monkeypatch.setattr(findings, "resolve_redirect", pages.get)
    result = _result([_candidate()])
    result.citations = [_cite("cdw.com", 1), _cite("cdw.com", 2)]
    [source] = _build(result)
    assert source.reference == "https://www.cdw.com/product/rs-900/123"


def test_with_several_citations_the_page_matching_the_models_address_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = {
        f"{REDIRECT}1": "https://www.cdw.com/product/some-other-item",
        # The same page as the candidate's url, as the search reported it.
        f"{REDIRECT}2": "https://cdw.com/product/rs-900/123/",
    }
    monkeypatch.setattr(findings, "resolve_redirect", pages.get)
    result = _result([_candidate()])
    result.citations = [_cite("cdw.com", 1), _cite("cdw.com", 2)]
    [source] = _build(result)
    assert source.reference == "https://cdw.com/product/rs-900/123/"


def test_at_most_three_citations_are_resolved_for_a_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked_up: list[str] = []
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: looked_up.append(uri))
    result = _result([_candidate()])
    result.citations = [_cite("cdw.com", n) for n in range(5)]
    [source] = _build(result)
    assert len(looked_up) == 3
    assert source.reference == "https://www.cdw.com/product/rs-900/123"


def test_no_redirect_is_looked_up_for_a_candidate_that_is_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked_up: list[str] = []
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: looked_up.append(uri))
    dropped = [
        _candidate(unit_price=1e12),
        _candidate(unit_price=0),
        _candidate(source_name="Acme Reseller"),
        _candidate(url="https://made-up.example.com/x"),
    ]
    assert _build(_result(dropped), vendor="Acme Reseller, Inc.") == []
    assert looked_up == []

    # A second price from a site already used is dropped before any lookup too.
    kept = _build(_result([_candidate(), _candidate(url="https://www.cdw.com/other")]))
    assert len(kept) == 1
    assert len(looked_up) == 1


# --- the redirect lookup ----------------------------------------------------

@pytest.mark.parametrize(
    "uri",
    [
        "https://evil.google.com/grounding-api-redirect/abc",
        "https://cloud.google.com/grounding-api-redirect/abc",
        "https://vertexaisearch.cloud.google.com.evil.example/x",
        "https://evil.example/vertexaisearch.cloud.google.com",
        "https://vertexaisearch.cloud.google.com@evil.example/x",
        "https://evil.example\\@vertexaisearch.cloud.google.com/x",
        "https://user@vertexaisearch.cloud.google.com/x",
        "https://vertexaisearch.cloud.google.com:8443/x",
        "http://vertexaisearch.cloud.google.com/grounding-api-redirect/abc",
        "https://[vertexaisearch.cloud.google.com/x",
        "",
    ],
)
def test_resolve_redirect_contacts_only_the_grounding_host_over_https(
    uri: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    contacted: list[str] = []

    def fake_get(url: str, **kwargs: object) -> httpx.Response:
        contacted.append(url)
        return httpx.Response(302, headers={"location": "https://www.cdw.com/p/1"})

    monkeypatch.setattr(httpx, "get", fake_get)
    assert real_resolve_redirect(uri) is None
    assert contacted == []


@pytest.mark.parametrize("error", [httpx.InvalidURL("bad"), ValueError("bad"), httpx.ReadTimeout("slow")])
def test_resolve_redirect_survives_a_bad_address_or_reply(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(url: str, **kwargs: object) -> httpx.Response:
        raise error

    monkeypatch.setattr(httpx, "get", boom)
    assert real_resolve_redirect(REDIRECT) is None


# --- the quoting vendor -----------------------------------------------------

@pytest.mark.parametrize(
    ("vendor", "url", "source_name"),
    [
        ("VWR International, LLC", "https://us.vwr.com/store/item/1", "Lab Catalog"),
        ("Insight Public Sector, Inc.", "https://ips.insight.com/p/1", "Online Catalog"),
        ("Amazon Web Services, Inc.", "https://aws.amazon.com/marketplace/p/1", "Marketplace"),
        ("CDW Government LLC", "https://www.cdw.com/product/1", "Some Catalog"),
        # The site runs two of the vendor's words together, or adds to its name.
        ("Thermo Fisher Scientific Inc.", "https://www.thermofisher.com/p/1", "Online Catalog"),
        ("Dell", "https://www.delltechnologies.com/p/1", "Online Catalog"),
        # The source's first word is the vendor's, on a site that does not name it.
        ("Insight Public Sector, Inc.", "https://www.cdw.com/product/1", "Insight Enterprises"),
    ],
)
def test_the_vendor_is_recognised_by_any_part_of_its_site_or_name(
    vendor: str, url: str, source_name: str
) -> None:
    domain = url.split("/")[2].removeprefix("www.")
    result = _result([_candidate(url=url, source_name=source_name)], (domain,))
    assert len(_build(result)) == 1
    assert _build(result, vendor=vendor) == []


def test_an_unrelated_vendor_does_not_exclude_a_source() -> None:
    assert len(_build(_result([_candidate()]), vendor="Acme Reseller")) == 1
    result = _result([_candidate(url="https://us.vwr.com/p/1", source_name="VWR")], ("vwr.com",))
    assert len(_build(result, vendor="Acme Reseller")) == 1


def test_every_linked_vendor_is_excluded() -> None:
    candidates = [
        _candidate(),
        _candidate(url="https://www.dell.com/p", source_name="Dell"),
        _candidate(url="https://gsaadvantage.gov/p", source_name="GSA Advantage"),
    ]
    context = ResearchContext(vendor_names=["CDW Government LLC", "Dell Marketing L.P."])
    sources = build_sources(
        _result(candidates, ("cdw.com", "dell.com", "gsaadvantage.gov")), context, today=TODAY
    )
    assert [s.name for s in sources] == ["GSA Advantage"]
