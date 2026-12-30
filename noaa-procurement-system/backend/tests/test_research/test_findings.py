"""Tests for turning a search reply into validated price sources."""
import logging
from datetime import date

import httpx
import pytest

from app.llm.base import SearchCitation, SearchResult, SearchSupport
from app.models.estimate import EstimateLine
from app.research import findings
from app.research.findings import ResearchContext, UnreadableReply, build_sources

# conftest replaces findings.resolve_redirect; keep the real one to test it.
real_resolve_redirect = findings.resolve_redirect

TODAY = date(2026, 10, 2)
REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
LINE = EstimateLine(id="l1", description="Smart-UPS 1500VA LCD 120V", part_number="SMT1500C")


def _cite(domain: str, n: int = 0) -> SearchCitation:
    # As Vertex reports a page: the title is the domain, the uri a redirect.
    return SearchCitation(domain=domain, title=domain, uri=f"{REDIRECT}{n}")


def _sentence(site: str, price: str) -> str:
    return f"{site} lists it at {price} per unit."


def _result(*found: tuple[str, str, str]) -> SearchResult:
    """A reply of one fully attributed sentence per (site name, price, domain)."""
    sentences = [_sentence(site, price) for site, price, _ in found]
    return SearchResult(
        text="\n".join(sentences),
        citations=[_cite(domain, n) for n, (_, _, domain) in enumerate(found)],
        supports=[SearchSupport(text, [n]) for n, text in enumerate(sentences)],
    )


def _real_result() -> SearchResult:
    """A reply Vertex gave for an APC SMT1500C, with its grounding as returned."""
    return SearchResult(
        text=(
            "Creation Networks lists it at $1095.00 per unit.\n"
            "B&H Photo Video lists it at $679.00 per unit.\n"
            "Matrix Solutions Inc. lists it at $729.29 per unit."
        ),
        citations=[
            _cite("creationnetworks.net", 0),
            _cite("matrixsolutionsinc.com", 1),
            _cite("bhphotovideo.com", 2),
        ],
        supports=[
            # Attributed to two pages; only one is the site the sentence names.
            SearchSupport("Creation Networks lists it at $1095.00 per unit.", [0, 1]),
            SearchSupport("B&H Photo Video lists it at $679.00 per unit.", [2]),
            # A partial segment: the site name is not part of it.
            SearchSupport("lists it at $729.29 per unit.", [1]),
        ],
    )


def _build(
    result: SearchResult, vendor: str | None = None, line: EstimateLine = LINE
) -> list:
    context = ResearchContext(vendor_names=[vendor] if vendor else [])
    return build_sources(result, context, line=line, today=TODAY)


# --- a real reply -----------------------------------------------------------

def test_a_real_reply_becomes_agent_sources_cited_to_the_attributed_sites() -> None:
    sources = _build(_real_result())
    assert [(s.name, s.unit_price, s.reference) for s in sources] == [
        ("Creation Networks", 1095.0, "https://creationnetworks.net/"),
        ("B&H Photo Video", 679.0, "https://bhphotovideo.com/"),
        ("Matrix Solutions Inc.", 729.29, "https://matrixsolutionsinc.com/"),
    ]
    for source in sources:
        assert source.found_by == "agent"
        assert source.source_type == "commercial_catalog"
        assert source.as_of_date == "2026-10-02"
        assert source.note is None
        assert source.id


def test_a_real_reply_is_cited_to_the_pages_the_search_returned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = {
        f"{REDIRECT}0": "https://www.creationnetworks.net/apc-smt1500c/",
        f"{REDIRECT}1": (
            "https://matrixsolutionsinc.com/"
            "apc-smt1500c-smart-ups-1500va-lcd-120v-with-smartconnect/"
        ),
        f"{REDIRECT}2": "https://www.bhphotovideo.com/c/product/1500/apc_smt1500c.html",
    }
    monkeypatch.setattr(findings, "resolve_redirect", pages.get)
    sources = _build(_real_result())
    assert [s.reference for s in sources] == [
        pages[f"{REDIRECT}0"], pages[f"{REDIRECT}2"], pages[f"{REDIRECT}1"],
    ]


# --- reading the reply ------------------------------------------------------

@pytest.mark.parametrize(
    ("line", "price"),
    [
        ("CDW lists it at $1095.00 per unit.", 1095.0),
        ("   CDW lists it at $1095.00 per unit.  ", 1095.0),
        ("CDW lists it at $1095.00 per unit", 1095.0),
        ("CDW lists it at $1,095.00 per unit.", 1095.0),
        ("CDW lists it at $1095 per unit.", 1095.0),
        ("CDW lists it at $ 1,095.00 per unit.", 1095.0),
        ("CDW lists it at $1,234,567.89 per unit.", 1234567.89),
        ("- CDW lists it at $1095.00 per unit.", 1095.0),
        ("* CDW lists it at $1095.00 per unit.", 1095.0),
        ("1. CDW lists it at $1095.00 per unit.", 1095.0),
    ],
)
def test_a_sentence_is_read_however_it_is_dressed(line: str, price: float) -> None:
    result = SearchResult(
        text=line, citations=[_cite("cdw.com")], supports=[SearchSupport(line, [0])],
    )
    [source] = _build(result)
    assert (source.name, source.unit_price) == ("CDW", price)


def test_lines_that_are_not_price_sentences_are_ignored() -> None:
    result = _result(("CDW", "$6100.50", "cdw.com"))
    result.text = f"Here is what I found:\r\n\r\n{result.text}\r\nPrices checked today."
    assert [s.unit_price for s in _build(result)] == [6100.5]


@pytest.mark.parametrize(
    "text",
    ["No reliable price found.", "no reliable price found", "  \n", "",
     "I searched several catalogs. No reliable price was found for this item."],
)
def test_a_reply_that_reports_nothing_found_gives_no_sources(text: str) -> None:
    assert _build(SearchResult(text=text)) == []


@pytest.mark.parametrize(
    "text",
    [
        "I could not complete the search.",
        "[]",
        '[{"source_name": "CDW", "url": "https://www.cdw.com/p/1", "unit_price": 6100}]',
        "CDW has it for $1095.00.",
        # Two sentences run together are not one source with a long name.
        "CDW lists it at $5.00 per unit. Dell lists it at $6.00 per unit.",
    ],
)
def test_a_reply_with_no_price_sentence_and_no_answer_is_unreadable(text: str) -> None:
    result = SearchResult(
        text=text, citations=[_cite("cdw.com")], supports=[SearchSupport(text, [0])],
    )
    with pytest.raises(UnreadableReply):
        _build(result)


def test_only_the_first_ten_sentences_are_read() -> None:
    unattributed = [_sentence(f"Shop {n}", "$5.00") for n in range(10)]
    last = _sentence("CDW", "$6100.50")
    eleven = SearchResult(
        text="\n".join([*unattributed, last]),
        citations=[_cite("cdw.com")], supports=[SearchSupport(last, [0])],
    )
    assert _build(eleven) == []
    ten = SearchResult(
        text="\n".join([*unattributed[:9], last]),
        citations=[_cite("cdw.com")], supports=[SearchSupport(last, [0])],
    )
    assert len(_build(ten)) == 1


# --- which page a sentence is attributed to ---------------------------------

def test_a_sentence_the_search_did_not_attribute_is_dropped() -> None:
    result = _result(("CDW", "$6100.50", "cdw.com"), ("Dell", "$5900.00", "dell.com"))
    result.supports = result.supports[:1]
    assert [s.name for s in _build(result)] == ["CDW"]


def test_a_reply_with_no_supports_at_all_gives_no_sources() -> None:
    # What comes back when the grounding is empty: every sentence is unattributed.
    result = _result(("CDW", "$6100.50", "cdw.com"))
    result.supports = []
    assert _build(result) == []


def test_a_support_must_carry_the_sentences_price() -> None:
    # Part of the sentence, but not the part that states the price.
    result = _result(("CDW", "$6100.50", "cdw.com"))
    result.supports = [SearchSupport("CDW lists it", [0])]
    assert _build(result) == []


def test_a_support_for_another_sentence_with_the_same_price_does_not_count() -> None:
    cdw, dell = _sentence("CDW", "$679.00"), _sentence("Dell", "$679.00")
    result = SearchResult(
        text=f"{cdw}\n{dell}",
        citations=[_cite("dell.com")],
        supports=[SearchSupport(dell, [0])],
    )
    assert [s.name for s in _build(result)] == ["Dell"]


def test_a_support_spanning_the_sentence_and_more_counts() -> None:
    result = _result(("CDW", "$6100.50", "cdw.com"))
    result.supports = [SearchSupport(f"Here is what I found:\n{result.text}\n", [0])]
    assert len(_build(result)) == 1


def test_with_several_pages_the_one_the_sentence_names_is_used() -> None:
    [first, *_] = _build(_real_result())
    assert (first.name, first.reference) == ("Creation Networks", "https://creationnetworks.net/")


def test_with_several_pages_and_none_named_by_the_sentence_it_is_dropped() -> None:
    result = _result(("Tech Outlet", "$6100.50", "cdw.com"))
    result.citations.append(_cite("dell.com", 1))
    result.supports = [SearchSupport(result.text, [0, 1])]
    assert _build(result) == []


def test_with_several_pages_named_by_the_sentence_it_is_dropped() -> None:
    result = _result(("CDW", "$6100.50", "cdw.com"))
    result.citations.append(_cite("cdwg.com", 1))
    result.supports = [SearchSupport(result.text, [0, 1])]
    assert _build(result) == []


def test_pages_gathered_from_several_supports_are_weighed_together() -> None:
    result = _result(("Tech Outlet", "$6100.50", "cdw.com"))
    result.citations.append(_cite("dell.com", 1))
    result.supports = [
        SearchSupport(result.text, [0]),
        SearchSupport("lists it at $6100.50 per unit.", [1, 0]),
    ]
    assert _build(result) == []


def test_two_pages_of_one_site_are_one_site() -> None:
    result = _result(("Tech Outlet", "$6100.50", "cdw.com"))
    result.citations.append(_cite("www.cdw.com", 1))
    result.supports = [SearchSupport(result.text, [0, 1])]
    [source] = _build(result)
    assert source.reference == "https://cdw.com/"


def test_a_citation_with_no_domain_attributes_nothing() -> None:
    result = _result(("Tech Outlet", "$6100.50", ""))
    assert _build(result) == []

    # Next to a real page it is ignored, leaving that page as the only one.
    result.citations.append(_cite("cdw.com", 1))
    result.supports = [SearchSupport(result.text, [0, 1])]
    [source] = _build(result)
    assert source.reference == "https://cdw.com/"


def test_indices_outside_the_citations_are_ignored() -> None:
    result = _result(("Tech Outlet", "$6100.50", "cdw.com"))
    result.supports = [SearchSupport(result.text, [7, -1])]
    assert _build(result) == []
    result.supports = [SearchSupport(result.text, [7, 0, -1, 0])]
    assert len(_build(result)) == 1


@pytest.mark.parametrize(
    "domain",
    ["cdw", "localhost", "evil.example\\@cdw.com", "user@cdw.com", "cdw .com", "cdw.com\n", "[cdw.com",
     "cdw.com/p/1", "cdw.com:8443", "cdw.com?x=1"],
)
def test_a_citation_whose_domain_is_not_a_plain_host_attributes_nothing(domain: str) -> None:
    assert _build(_result(("CDW", "$6100.50", domain))) == []


# --- the source that is kept ------------------------------------------------

@pytest.mark.parametrize("price", ["$0", "$0.00", "$0.001", "$1000000000.01", "$" + "9" * 400])
def test_a_price_outside_the_bounds_is_dropped_and_the_rest_kept(price: str) -> None:
    result = _result(("Dell", price, "dell.com"), ("CDW", "$6100.50", "cdw.com"))
    assert [s.name for s in _build(result)] == ["CDW"]


def test_one_source_per_site_and_at_most_three() -> None:
    result = _result(
        ("CDW", "$6100.50", "cdw.com"),
        ("CDW Outlet", "$5000.00", "www.cdw.com"),
        ("GSA Advantage", "$5900.00", "gsaadvantage.gov"),
        ("Dell", "$6000.00", "dell.com"),
        ("B&H Photo Video", "$6200.00", "bhphotovideo.com"),
    )
    assert [s.name for s in _build(result)] == ["CDW", "GSA Advantage", "Dell"]


def test_lookalike_sites_are_different_sites() -> None:
    result = _result(("First", "$5.00", "cdw.com"), ("Second", "$6.00", "notcdw.com"))
    assert [s.name for s in _build(result)] == ["First", "Second"]


def test_a_long_site_name_is_cut() -> None:
    [source] = _build(_result(("C" * 300, "$5.00", "cdw.com")))
    assert len(source.name) == 120


@pytest.mark.parametrize(
    ("domain", "source_type"),
    [
        ("gsaadvantage.gov", "gsa_advantage"),
        ("www.gsaadvantage.gov", "gsa_advantage"),
        ("gsa.gov", "gsa_advantage"),
        ("buy.gsa.gov", "gsa_advantage"),
        ("notgsa.gov", "commercial_catalog"),
        ("gsa.gov.example.com", "commercial_catalog"),
        ("gsaadvantage.gov.example.com", "commercial_catalog"),
        ("cdw.com", "commercial_catalog"),
    ],
)
def test_a_gsa_site_is_a_gsa_source(domain: str, source_type: str) -> None:
    [source] = _build(_result(("Some Site", "$5.00", domain)))
    assert source.source_type == source_type


@pytest.mark.parametrize(
    ("manufacturer", "domain", "source_type"),
    [
        ("APC", "apc.com", "manufacturer_list"),
        ("APC by Schneider Electric", "www.apc.com", "manufacturer_list"),
        ("Dell Inc.", "store.dell.com", "manufacturer_list"),
        ("Dell", "delltechnologies.com", "manufacturer_list"),
        ("APC", "cdw.com", "commercial_catalog"),
        # Too short to tell a manufacturer from a coincidence.
        ("HP", "hp.com", "commercial_catalog"),
        (None, "apc.com", "commercial_catalog"),
        # GSA wins: a schedule listing is not the manufacturer's own list price.
        ("GSA", "gsa.gov", "gsa_advantage"),
    ],
)
def test_the_manufacturers_own_site_is_a_manufacturer_source(
    manufacturer: str | None, domain: str, source_type: str
) -> None:
    line = EstimateLine(id="l1", description="Smart-UPS", manufacturer=manufacturer)
    [source] = _build(_result(("Some Site", "$5.00", domain)), line=line)
    assert source.source_type == source_type


# --- the quoting vendor -----------------------------------------------------

@pytest.mark.parametrize(
    ("vendor", "domain", "site_name"),
    [
        ("CDW Government LLC", "cdw.com", "CDW"),
        ("Acme Reseller, Inc.", "example-shop.com", "Acme Reseller"),
        ("VWR International, LLC", "us.vwr.com", "Lab Catalog"),
        ("Insight Public Sector, Inc.", "ips.insight.com", "Online Catalog"),
        ("Amazon Web Services, Inc.", "aws.amazon.com", "Marketplace"),
        ("CDW Government LLC", "www.cdw.com", "Some Catalog"),
        # The site runs two of the vendor's words together, or adds to its name.
        ("Thermo Fisher Scientific Inc.", "www.thermofisher.com", "Online Catalog"),
        ("Dell", "www.delltechnologies.com", "Online Catalog"),
        # Only the site name gives the vendor away, written differently from the quote.
        ("Thermo Fisher Scientific Inc.", "example-shop.com", "ThermoFisher"),
        ("Dell", "example-shop.com", "DellTechnologies Outlet"),
        # The site name's first word is the vendor's, on a site that does not name it.
        ("Insight Public Sector, Inc.", "www.cdw.com", "Insight Enterprises"),
    ],
)
def test_the_quoting_vendor_is_never_a_source(vendor: str, domain: str, site_name: str) -> None:
    result = _result((site_name, "$5.00", domain))
    assert len(_build(result)) == 1
    assert _build(result, vendor=vendor) == []


def test_an_unrelated_vendor_does_not_exclude_a_source() -> None:
    assert len(_build(_result(("CDW", "$5.00", "cdw.com")), vendor="Acme Reseller")) == 1
    assert len(_build(_result(("VWR", "$5.00", "us.vwr.com")), vendor="Acme Reseller")) == 1


def test_every_linked_vendor_is_excluded() -> None:
    result = _result(
        ("CDW", "$5.00", "cdw.com"),
        ("Dell", "$6.00", "www.dell.com"),
        ("GSA Advantage", "$7.00", "gsaadvantage.gov"),
    )
    context = ResearchContext(vendor_names=["CDW Government LLC", "Dell Marketing L.P."])
    sources = build_sources(result, context, line=LINE, today=TODAY)
    assert [s.name for s in sources] == ["GSA Advantage"]


# --- the stored reference ---------------------------------------------------

@pytest.mark.parametrize(
    "page",
    ["https://www.cdw.com/product/rs-900/123", "http://shop.cdw.com/p/1", "https://cdw.com/"],
)
def test_the_resolved_page_is_stored_when_it_is_on_the_cited_site(
    page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: page)
    [source] = _build(_result(("CDW", "$5.00", "cdw.com")))
    assert source.reference == page


@pytest.mark.parametrize(
    "page",
    [
        None,
        "https://elsewhere.example/x",
        "https://notcdw.com/x",
        "https://cdw.com.evil.example/x",
        "ftp://cdw.com/x",
        "https://evil.example\\@cdw.com/x",
        "https://user@cdw.com/x",
        "https://cdw.com/a b",
        "https://cdw.com/a\nb",
        "https://cdw.com/a\x00b",
        "https://[cdw.com/x",
        "https://com/x",
    ],
)
def test_the_sites_front_page_is_stored_when_the_lookup_gives_nothing_usable(
    page: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: page)
    [source] = _build(_result(("CDW", "$5.00", "WWW.cdw.com")))
    assert source.reference == "https://www.cdw.com/"


def test_a_citation_with_no_redirect_is_cited_to_the_sites_front_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked_up: list[str] = []
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: looked_up.append(uri))
    result = _result(("CDW", "$5.00", "cdw.com"))
    result.citations[0].uri = None
    [source] = _build(result)
    assert source.reference == "https://cdw.com/"
    assert looked_up == []


def test_no_redirect_is_looked_up_for_a_sentence_that_is_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked_up: list[str] = []
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: looked_up.append(uri))
    dropped = _result(
        ("CDW", "$1000000000000", "cdw.com"),
        ("Dell", "$0", "dell.com"),
        ("Acme Reseller", "$5.00", "acmereseller.com"),
        ("Unattributed", "$5.00", "example.com"),
    )
    dropped.supports = dropped.supports[:3]
    assert _build(dropped, vendor="Acme Reseller, Inc.") == []
    assert looked_up == []

    # A second price from a site already used is dropped before any lookup too.
    kept = _build(_result(("CDW", "$5.00", "cdw.com"), ("CDW again", "$6.00", "www.cdw.com")))
    assert len(kept) == 1
    assert len(looked_up) == 1


# --- the redirect lookup ----------------------------------------------------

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


@pytest.mark.parametrize(
    "uri",
    [
        "https://evil.example.com/redirect",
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


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("blocked"), httpx.ReadTimeout("slow"), httpx.InvalidURL("bad"),
     ValueError("bad")],
)
def test_resolve_redirect_gives_up_quietly(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(url: str, **kwargs: object) -> httpx.Response:
        raise error

    monkeypatch.setattr(httpx, "get", boom)
    assert real_resolve_redirect(REDIRECT) is None


def test_resolve_redirect_needs_a_redirect_to_a_web_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(httpx, "get", lambda url, **k: httpx.Response(200))
    assert real_resolve_redirect(REDIRECT) is None
    monkeypatch.setattr(
        httpx, "get", lambda url, **k: httpx.Response(302, headers={"location": "/local"})
    )
    assert real_resolve_redirect(REDIRECT) is None


def test_a_caller_can_refuse_a_sentence_attributed_to_more_than_one_site() -> None:
    # For a caller to whom the site is the whole point (the mandatory-source check).
    result = _real_result()
    assert [s.name for s in _build(result)] == ["Creation Networks", "B&H Photo Video", "Matrix Solutions Inc."]
    sources = findings.build_sources(result, ResearchContext(), line=LINE, single_site=True)
    assert [s.name for s in sources] == ["B&H Photo Video", "Matrix Solutions Inc."]


# --- what is logged ---------------------------------------------------------

def test_a_dropped_price_is_logged_without_the_models_text(caplog) -> None:
    # The site name is the model's own text and can repeat what the item or a page said.
    name = "Secret Shop quoting the request"
    unattributed = _result((name, "$5.00", "example.com"))
    unattributed.supports = []
    two_sites = _result((name, "$6.00", "example.com"))
    two_sites.citations.append(_cite("other.example", 1))
    two_sites.supports[0].citation_indices = [0, 1]
    with caplog.at_level("DEBUG", logger="app.research.findings"):
        assert _build(unattributed) == [] and _build(two_sites) == []
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 2 and all("Dropped a price" in m for m in messages), messages
    assert all(f"{len(name)} characters" in m for m in messages), messages
    assert "2 sites" in messages[1]
    assert "Secret" not in caplog.text and "request" not in caplog.text


# ── the name of a site is the model's text ──────────────────────────────────

@pytest.mark.parametrize("unseen", ["\ufe0f", "\u200b\u202e", "\x00\x1b", "<<< >>>", "\u3164 \u2800"])
def test_a_price_whose_site_name_is_nothing_that_can_be_seen_is_kept_under_the_site_s_domain(
    unseen: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The search vouches for the page, not for the name: a name of nothing is no reason to lose the price."""
    with caplog.at_level(logging.DEBUG):
        [source] = build_sources(_result((unseen, "$300.00", "www.acme.com")), ResearchContext(), line=LINE, today=TODAY)
    assert (source.name, source.unit_price, source.reference) == ("acme.com", 300.0, "https://www.acme.com/")
    assert "Dropped" not in caplog.text


def test_a_price_that_cannot_be_kept_is_dropped_with_a_word_in_the_log_that_holds_no_name(
    caplog: pytest.LogCaptureFixture
) -> None:
    """A price of nothing is no price, under whatever name: said by the name's length and the kind of fault."""
    result = _result(("\ufe0f", "$0.00", "acme.com"), ("Zebrafinch Supplies", "$0.00", "zebrafinch.com"),
                     ("CDW", "$310.00", "cdw.com"))
    with caplog.at_level(logging.DEBUG):
        sources = build_sources(result, ResearchContext(), line=LINE, today=TODAY)
    assert [(s.name, s.unit_price) for s in sources] == [("CDW", 310.0)]
    dropped = [record.getMessage() for record in caplog.records if record.getMessage().startswith("Dropped")]
    assert dropped == [
        ("Dropped a price from a site named in 1 characters: it could not be kept as a source "
        "(ValidationError [(('unit_price',), 'greater_than_equal')])"),
        ("Dropped a price from a site named in 19 characters: it could not be kept as a source "
        "(ValidationError [(('unit_price',), 'greater_than_equal')])"),
    ]
    assert "zebrafinch" not in caplog.text.lower() and "acme" not in caplog.text.lower()


def test_a_price_with_no_name_and_no_site_to_know_it_by_is_dropped_and_logged_by_the_name_s_length(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A site the search gives is a plain host, so this does not come about; were it to, nothing is kept nameless."""
    monkeypatch.setattr(findings, "_cited_site",
                        lambda sentence, result, single_site=False: findings._Site("\u200b", result.citations[0]))
    with caplog.at_level(logging.DEBUG):
        assert build_sources(_result(("\ufe0f\ufe0f", "$300.00", "acme.com")), ResearchContext(), line=LINE, today=TODAY) == []
    assert [record.getMessage() for record in caplog.records if record.getMessage().startswith("Dropped")] == [
        ("Dropped a price from a site named in 2 characters: it could not be kept as a source "
        "(ValidationError [(('name',), 'string_too_short')])")]


def test_a_fraction_and_a_superscript_in_a_site_name_stay_as_the_model_wrote_them() -> None:
    """The name is stored and shown to people: "½" is not made "1/2", nor "m²" "m2"."""
    [source] = build_sources(_result(("Half\u200b ½ Price m² Store", "$300.00", "halfprice.com")),
                             ResearchContext(), line=LINE, today=TODAY)
    assert source.name == "Half ½ Price m² Store"


# --- a sentence that names the product it prices ----------------------------

DESCRIBED = EstimateLine(id="l1", description="Hot tub hammock")


def _naming(*found: tuple[str, str, str, str]) -> SearchResult:
    """A reply of one fully attributed sentence per (site name, product, price, domain)."""
    sentences = [f"{site} lists {product} at {price} per unit." for site, product, price, _ in found]
    return SearchResult(
        text="\n".join(sentences),
        citations=[_cite(domain, n) for n, (*_, domain) in enumerate(found)],
        supports=[SearchSupport(text, [n]) for n, text in enumerate(sentences)],
    )


def _build_naming(result: SearchResult) -> list:
    return build_sources(result, ResearchContext(), line=DESCRIBED, today=TODAY, naming=True)


def test_a_sentence_that_names_its_product_is_read_and_the_product_kept() -> None:
    sources = _build_naming(_naming(
        ("Cleartub.com", "Zero Gravity Spa Hammock, SWIM Series", "$478.00", "cleartub.com"),
        ("eBay", "Portable Outdoor Camping Hiking Water Hydro HOT TUB Hammock", "$1,299", "ebay.com"),
    ))
    assert [(s.name, s.unit_price, s.priced_product, s.reference) for s in sources] == [
        ("Cleartub.com", 478.0, "Zero Gravity Spa Hammock, SWIM Series", "https://cleartub.com/"),
        ("eBay", 1299.0, "Portable Outdoor Camping Hiking Water Hydro HOT TUB Hammock", "https://ebay.com/"),
    ]


@pytest.mark.parametrize(("written", "kept"), [
    ("the Hydro Hammock Watui", "Hydro Hammock Watui"),
    ("The Watui", "Watui"),
    ('the "Dell 27 4K UHD Monitor - S2721QS"', "Dell 27 4K UHD Monitor - S2721QS"),
    ("\u201cHydro Hammock\u201d", "Hydro Hammock"),
    ("Theragun Mini", "Theragun Mini"),
])
def test_the_product_is_kept_without_an_article_or_quotation_marks(written: str, kept: str) -> None:
    [source] = _build_naming(_naming(("Fatherly.com", written, "$449", "fatherly.com")))
    assert source.priced_product == kept


def test_a_sentence_that_says_it_names_no_product() -> None:
    [source] = _build_naming(_result(("eBay", "$299.00", "ebay.com")))
    assert (source.name, source.unit_price, source.priced_product) == ("eBay", 299.0, None)


def test_a_naming_sentence_is_no_price_sentence_unless_asked_for() -> None:
    result = _naming(("Cleartub.com", "Zero Gravity Spa Hammock", "$478.00", "cleartub.com"))
    # It prices something other than the item: for an item with a part number that is no price.
    with pytest.raises(UnreadableReply):
        _build(result)
    assert [s.priced_product for s in _build_naming(result)] == ["Zero Gravity Spa Hammock"]


def test_a_named_product_not_attributed_by_the_search_is_dropped_like_any_other() -> None:
    result = _naming(("Cleartub.com", "Zero Gravity Spa Hammock", "$478.00", "cleartub.com"))
    result.supports.clear()
    assert _build_naming(result) == []


def test_two_products_on_one_site_are_one_source_the_first() -> None:
    sources = _build_naming(_naming(
        ("Fatherly.com", "Hydro Hammock Watui", "$449", "fatherly.com"),
        ("Fatherly.com", "Hydro Hammock Bula", "$619", "fatherly.com"),
    ))
    assert [(s.unit_price, s.priced_product) for s in sources] == [(449.0, "Hydro Hammock Watui")]


def test_a_long_product_name_is_cut_and_an_unseen_one_is_none() -> None:
    [long] = _build_naming(_naming(("eBay", "Hammock " * 40, "$299", "ebay.com")))
    assert long.priced_product is not None and len(long.priced_product) <= findings.MAX_NAME_LENGTH
    [unseen] = _build_naming(_naming(("eBay", "\u200b\u200b", "$299", "ebay.com")))
    assert unseen.priced_product is None


@pytest.mark.parametrize(("line", "only"), [
    (EstimateLine(id="l1", description="Hot tub hammock"), True),
    (EstimateLine(id="l1", description="Hot tub hammock", part_number=" ", manufacturer=""), True),
    (EstimateLine(id="l1", description="Hot tub hammock", part_number="ZG-150"), False),
    (EstimateLine(id="l1", description="Hot tub hammock", manufacturer="Cleartub"), False),
])
def test_an_item_is_only_described_when_it_gives_no_make_and_no_part_number(line: EstimateLine, only: bool) -> None:
    assert findings.described_only(line) is only


# --- only a site that can sell the item --------------------------------------

def test_a_price_on_a_schools_site_is_dropped() -> None:
    result = _result(("Temple University", "$72.00", "its.temple.edu"), ("CDW", "$118.97", "cdw.com"))
    assert [(s.name, s.unit_price) for s in _build(result)] == [("CDW", 118.97)]


@pytest.mark.parametrize("page", [
    "https://www.vendr.com/blog/slack-pricing",
    "https://tropicapp.io/glossary/slack-enterprise-grid-pricing/",
    "https://www.example.com/en/News/2026/prices.html",
    "https://example.com/resources/guides/slack.pdf",
    "https://blog.example.com/slack-pricing",
    "https://community.example.com/t/what-does-it-cost/42",
    "https://saascrmreview.com/slack-pricing/",
    "https://www.ando.so/slack-pricing-explained",
    "https://example.com/slack-vs-teams.html",
])
def test_a_price_on_a_page_whose_address_marks_an_article_is_dropped(
    page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    domain = findings.site_of(page)
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: page)
    assert _build(_result(("A site", "$540.00", domain))) == []


@pytest.mark.parametrize("page", [
    "https://www.cdw.com/product/slack-enterprise-grid/123",
    "https://example.com/blogger-kit/p/1",
    "https://example.com/p/news",
    "https://shop.example.com/guide-rails/42",
    "https://shop.example.com/p/previews-monitor",
])
def test_a_page_is_an_article_only_by_a_whole_part_of_its_address(
    page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: page)
    assert [s.reference for s in _build(_result(("A site", "$540.00", findings.site_of(page))))] == [page]


def test_an_article_does_not_take_the_place_of_a_later_source(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {f"{REDIRECT}0": "https://a.example.com/blog/x", f"{REDIRECT}1": "https://b.example.com/p/1",
             f"{REDIRECT}2": "https://c.example.com/p/1", f"{REDIRECT}3": "https://d.example.com/p/1"}
    monkeypatch.setattr(findings, "resolve_redirect", pages.get)
    result = _result(*[(name, "$10.00", f"{name.lower()}.example.com") for name in "ABCD"])
    assert [s.name for s in _build(result)] == ["B", "C", "D"]


def test_a_sentence_that_names_one_site_and_is_cited_to_another_is_dropped() -> None:
    # The model read Dell's price in an article: the search's page is the article's.
    assert _build(_result(("Dell.com", "$219.99", "notebookcheck.net"))) == []
    assert _build(_result(("www.Dell.com", "$219.99", "notebookcheck.net"))) == []
    kept = _build(_result(("Dell.com", "$219.99", "dell.com"), ("Lenovo.Com", "$9.00", "www.lenovo.com")))
    assert [s.name for s in kept] == ["Dell.com", "Lenovo.Com"]
    # A name that is no web address says nothing about which site: it is kept as before.
    assert [s.name for s in _build(_result(("U.S. Plastic", "$4.00", "usplastic.com")))] == ["U.S. Plastic"]
    assert [s.name for s in _build(_result(("Notebook shop", "$4.00", "example.net")))] == ["Notebook shop"]


@pytest.mark.parametrize(("written", "name"), [
    ("I will use these two sources.Tropicapp.io", "Tropicapp.io"),
    ("Here are the prices: **CDW**", "CDW"),
    ("GSA Advantage: ABM Federal", "ABM Federal"),
    ("Lenovo.Com", "Lenovo.Com"),
    ("U.S. Plastic", "U.S. Plastic"),
    ("`cdw.com`", "cdw.com"),
])
def test_a_site_name_is_kept_without_what_the_model_wrote_before_it(written: str, name: str) -> None:
    assert findings._site_name(written) == name


def test_the_makers_own_pricing_page_and_a_gsa_one_are_where_the_price_is_published(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slack = EstimateLine(id="l1", description="Enterprise Grid licence", manufacturer="Slack")
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: "https://slack.com/pricing/enterprise")
    assert [s.source_type for s in _build(_result(("Slack", "$180.00", "slack.com")), line=slack)] == [
        "manufacturer_list"]
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: "https://www.gsaadvantage.gov/pricing/p/1")
    assert [s.source_type for s in _build(_result(("GSA Advantage", "$118.97", "gsaadvantage.gov")), line=slack)] == [
        "gsa_advantage"]
    # Its blog is an article all the same.
    monkeypatch.setattr(findings, "resolve_redirect", lambda uri: "https://slack.com/blog/news/pricing-update")
    assert _build(_result(("Slack", "$180.00", "slack.com")), line=slack) == []
