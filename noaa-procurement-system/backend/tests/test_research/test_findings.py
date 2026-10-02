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
    return build_sources(result, ResearchContext(vendor_name=vendor), today=TODAY)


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
