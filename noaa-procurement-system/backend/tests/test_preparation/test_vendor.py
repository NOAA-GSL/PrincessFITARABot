"""Step 5: price rows, the suggested vendor, the third-party flag. No model."""
from decimal import Decimal

import pytest

from app.models.estimate import EstimateLine, PriceSource, SourceType
from app.preparation import vendor
from app.preparation.mandatory import MandatoryFinding


def _src(name: str, url: str, price: float, kind: SourceType = SourceType.COMMERCIAL_CATALOG) -> PriceSource:
    return PriceSource(id=name[:12], found_by="agent", source_type=kind, name=name,
                       reference=url, unit_price=price, as_of_date="2026-12-07")


GSA_389 = _src("GSA Advantage", "https://gsaadvantage.gov/", 389.0, SourceType.GSA_ADVANTAGE)
CDW_412 = _src("CDW-G", "https://cdwg.com/", 412.5)
PRINTER = EstimateLine(id="l1", description="Thermal label printer", part_number="ZD421", sources=[GSA_389, CDW_412])
ROLLS = EstimateLine(id="l2", description="Label rolls", quantity=12,
                     sources=[_src("CDW-G", "https://www.cdwg.com/item/2", 2.5)])
ABILITYONE = MandatoryFinding("abilityone", "AbilityOne", "l1", 395.0, "https://abilityone.gov/")


def test_rows_are_one_per_site_priced_for_the_whole_purchase() -> None:
    lines = [PRINTER, ROLLS]
    rows = vendor.build_rows(lines, [])
    assert [vendor.answer_row(r, lines) for r in rows] == [
        {"source": "GSA Advantage", "type": "GSA", "price": "389.00", "link": "https://gsaadvantage.gov/", "chosen": ""},
        {"source": "CDW-G", "type": "Open market", "price": "442.50", "link": "https://cdwg.com/", "chosen": ""},
    ]


def test_mandatory_findings_are_rows_of_their_own_type() -> None:
    rows = vendor.build_rows([PRINTER], [ABILITYONE])
    assert [(r.source, r.type) for r in rows] == [
        ("GSA Advantage", "GSA"), ("CDW-G", "Open market"), ("AbilityOne", "Mandatory source")]


def test_source_types_map_to_the_workflow_apps_four() -> None:
    assert vendor.type_label(SourceType.GSA_ADVANTAGE) == "GSA"
    assert vendor.type_label(SourceType.PRIOR_PURCHASE) == "Prior purchase"
    for other in (SourceType.MANUFACTURER_LIST, SourceType.MANUFACTURER_QUOTE,
                  SourceType.COMMERCIAL_CATALOG, SourceType.OTHER):
        assert vendor.type_label(other) == "Open market"


def test_a_mandatory_source_comes_first_even_when_dearer() -> None:
    rows = vendor.build_rows([PRINTER], [ABILITYONE])
    chosen = vendor.choose(rows, [PRINTER])
    assert chosen.source == "AbilityOne" and chosen.chosen
    assert [r.chosen for r in rows] == [False, False, True]


def test_gsa_comes_before_a_cheaper_open_market_source() -> None:
    cheap = EstimateLine(id="l1", description="x", sources=[
        _src("Cheap", "https://cheap.example.com/", 300.0), GSA_389])
    assert vendor.choose(vendor.build_rows([cheap], []), [cheap]).source == "GSA Advantage"


def test_otherwise_the_lowest_price_and_ties_go_to_the_first() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("B", "https://b.example.com/", 20.0), _src("A", "https://a.example.com/", 10.0),
        _src("C", "https://c.example.com/", 10.0)])
    assert vendor.choose(vendor.build_rows([line], []), [line]).source == "A"


def test_only_a_source_that_priced_every_item_can_be_chosen() -> None:
    lines = [PRINTER, ROLLS]
    rows = vendor.build_rows(lines, [ABILITYONE])        # AbilityOne and GSA priced only the printer
    assert vendor.choose(rows, lines).source == "CDW-G"
    nobody = EstimateLine(id="l3", description="Desk")
    assert vendor.choose(vendor.build_rows([PRINTER, nobody], []), [PRINTER, nobody]) is None


def test_website_and_third_party() -> None:
    assert vendor.website("https://www.cdwg.com/item/2") == "https://cdwg.com/"
    assert vendor.website("not a link") is None
    assert vendor.third_party("https://www.amazon.com/dp/B0") == "Amazon Marketplace"
    assert vendor.third_party("https://smile.amazon.com/x") == "Amazon Marketplace"
    assert vendor.third_party("https://www.paypal.com/x") == "PayPal"
    assert vendor.third_party("https://shop.square.site/") == "Square"
    assert vendor.third_party("https://squareup.com/store/x") == "Square"
    assert vendor.third_party("https://www.groupon.com/deals/x") == "Groupon"
    assert vendor.third_party("https://cdwg.com/") is None


def test_item_answer() -> None:
    assert vendor.item_answer(PRINTER) == {
        "description": "Thermal label printer", "part_number": "ZD421", "quantity": "1",
        "unit_price": "400.75", "link": "https://gsaadvantage.gov/"}
    assert vendor.item_answer(EstimateLine(id="x", description="Desk", quantity=2)) == {
        "description": "Desk", "part_number": "", "quantity": "2", "unit_price": "", "link": ""}


def test_cited_sources_are_listed_once() -> None:
    twice = EstimateLine(id="l9", description="y", sources=[GSA_389])
    assert vendor.cited_sources([PRINTER, twice], [ABILITYONE]) == [
        {"title": "GSA Advantage", "url": "https://gsaadvantage.gov/"},
        {"title": "CDW-G", "url": "https://cdwg.com/"},
        {"title": "AbilityOne", "url": "https://abilityone.gov/"},
    ]


def _line(*sources: PriceSource, quantity: int = 1) -> EstimateLine:
    return EstimateLine(id="l1", description="x", quantity=quantity, sources=list(sources))


@pytest.mark.parametrize("price", [float("nan"), float("inf"), float("-inf"), 0.0, -5.0, 0.004, 1e12, True, "389"])
def test_a_price_that_is_not_a_real_amount_is_no_row_and_no_vendor(price: object) -> None:
    bad = _src("Bad", "https://bad.example.com/", 1.0)
    bad.unit_price = price                                  # past the model's own check
    line = _line(bad, CDW_412)
    finding = MandatoryFinding("unicor", "UNICOR", "l1", price, "https://unicor.gov/")
    rows = vendor.build_rows([line], [finding])
    assert [r.source for r in rows] == ["CDW-G"]
    assert vendor.choose(rows, [line]).source == "CDW-G"
    assert vendor.cited_sources([line], [finding]) == [{"title": "CDW-G", "url": "https://cdwg.com/"}]
    alone = vendor.item_answer(_line(bad))
    assert alone["link"] == ""
    # The unit price is the estimate's own; text it can read as a number is its to read.
    assert alone["unit_price"] == ("389.00" if price == "389" else "")
    # A row built by hand with such a price is not complete, and is never chosen.
    row = vendor.PriceRow("site:bad.example.com", "Bad", vendor.OPEN_MARKET, "https://bad.example.com/", {"l1": price})
    assert not row.complete([line]) and row.total([line]) == 0
    assert vendor.choose([row], [line]) is None and not row.chosen


def test_totals_are_exact_to_the_cent() -> None:
    line = _line(_src("A", "https://a.example.com/", 0.1), quantity=3)
    row = vendor.build_rows([line], [])[0]
    assert vendor.answer_row(row, [line])["price"] == "0.30"
    half = _line(_src("A", "https://a.example.com/", 1.005))
    assert vendor.answer_row(vendor.build_rows([half], [])[0], [half])["price"] == "1.01"


def test_a_mandatory_price_for_an_item_not_in_the_list_is_no_row() -> None:
    stray = MandatoryFinding("unicor", "UNICOR", "gone", 5.0, "https://unicor.gov/")
    assert [r.source for r in vendor.build_rows([PRINTER], [stray])] == ["GSA Advantage", "CDW-G"]


@pytest.mark.parametrize("reference", [
    "javascript:alert(1)", "ftp://files.example.com/x", "file:///etc/passwd", "PO 1234 (2025)",
    "https://user@cdwg.com/", "https://cdwg.com:port/", "https://localhost/",
])
def test_only_a_plain_web_address_leaves_as_a_link(reference: str) -> None:
    line = _line(_src("Shop", reference, 10.0))
    rows = vendor.build_rows([line], [])
    assert [(r.source, r.link) for r in rows] == [("Shop", "")]
    assert vendor.answer_row(rows[0], [line])["link"] == ""
    assert vendor.item_answer(line)["link"] == ""
    assert vendor.cited_sources([line], []) == []
    assert vendor.website(reference) is None and vendor.third_party(reference) is None


def test_two_documents_are_two_rows() -> None:
    line = _line(_src("Last year", "PO 1234", 10.0, SourceType.PRIOR_PURCHASE),
                 _src("The year before", "PO 0987", 12.0, SourceType.PRIOR_PURCHASE))
    assert [(r.source, r.type) for r in vendor.build_rows([line], [])] == [
        ("Last year", "Prior purchase"), ("The year before", "Prior purchase")]


def test_a_link_that_cannot_be_stored_as_it_is_becomes_its_sites_front_page() -> None:
    long = "https://shop.example.com/" + "a" * 3000
    marked = "https://shop.example.com/<<<EVIDENCE"
    for reference in (long, marked):
        assert vendor.web_link(reference) == "https://shop.example.com/"
    assert vendor.web_link("https://shop.example.com/item?id=1&x=%20") == "https://shop.example.com/item?id=1&x=%20"
    assert vendor.web_link(None) == "" and vendor.web_link(5) == ""


def test_names_are_cleaned_and_never_empty() -> None:
    line = _line(_src("Shop\x00 <<<ITEM\nnow\u200b", "https://shop.example.com/", 10.0),
                 _src("\u200b", "https://other.example.com/p", 11.0))
    rows = vendor.build_rows([line], [])
    assert [r.source for r in rows] == ["Shop ITEM now", "other.example.com"]
    assert [s["title"] for s in vendor.cited_sources([line], [])] == ["Shop ITEM now", "other.example.com"]
    odd = EstimateLine(id="l1", description="Desk\u202e <<<x>>>", part_number="A\x1b1")
    assert vendor.item_answer(odd)["description"] == "Desk x"
    assert vendor.item_answer(odd)["part_number"] == "A1"


def test_stored_text_keeps_its_characters() -> None:
    line = EstimateLine(id="l1", description="Pipe, 1\u00bd inch, 2 m\u00b2")
    assert vendor.item_answer(line)["description"] == "Pipe, 1\u00bd inch, 2 m\u00b2"


@pytest.mark.parametrize("link", [
    "https://notamazon.com/dp/B0", "https://amazon.com.evil.example/dp/B0", "https://amazon.example.com/",
    "https://evil.example/amazon.com/", "https://evil.example/?u=https://www.paypal.com/",
    "https://paypal.com.example.org/", "https://mysquareup.com/", "https://amazon.com@evil.example/",
    "ftp://amazon.com/x", "amazon.com", "", None,
])
def test_a_look_alike_is_not_a_third_party(link: object) -> None:
    assert vendor.third_party(link) is None


@pytest.mark.parametrize("link", [
    "https://amazon.com", "HTTPS://WWW.AMAZON.COM/dp/B0", "https://www.amazon.com./dp/B0",
    "http://amazon.com:8080/x", "https://a.b.amazon.com/x",
])
def test_the_site_and_its_subdomains_are_the_third_party(link: str) -> None:
    assert vendor.third_party(link) == "Amazon Marketplace"


def test_one_site_under_two_names_is_one_row_named_as_first_seen() -> None:
    line = _line(_src("CDW Government", "https://www.cdwg.com/a", 5.0), _src("One.com", "https://cdwg.com/b", 4.0))
    rows = vendor.build_rows([line], [])
    assert [(r.source, r.link, r.unit_prices) for r in rows] == [
        ("CDW Government", "https://www.cdwg.com/a", {"l1": 5.0})]


def test_choosing_again_leaves_one_vendor_chosen() -> None:
    rows = vendor.build_rows([PRINTER], [])
    assert vendor.choose(rows, [PRINTER]).source == "GSA Advantage"
    rows[0].type = vendor.OPEN_MARKET
    rows[1].unit_prices["l1"] = 1.0
    assert vendor.choose(rows, [PRINTER]).source == "CDW-G"
    assert [r.chosen for r in rows] == [False, True]
    assert vendor.choose(rows, []) is None and not any(r.chosen for r in rows)


def test_a_row_and_an_item_round_a_unit_price_the_same_way() -> None:
    line = _line(_src("A", "https://a.example.com/", 0.125), quantity=3)
    row = vendor.build_rows([line], [])[0]
    # The unit price is 0.13 to the cent, in the row as in the item: three cost 0.39, not 0.38.
    assert vendor.item_answer(line)["unit_price"] == "0.13"
    assert vendor.answer_row(row, [line])["price"] == "0.39"
    assert row.total([line]) == Decimal("0.39")


@pytest.mark.parametrize("link", [
    "https://1.2.3.4/", "https://1.2.3.4:8080/shop", "https://[::1]/", "https://amazon.com%2eevil.example/",
    "https://shop_.example.com/", "https://-shop.example.com/", "https://shop..example.com/", "https://example.123/",
])
def test_an_address_whose_host_is_not_a_plain_name_is_no_site(link: str) -> None:
    assert vendor.website(link) is None and vendor.third_party(link) is None
    assert vendor.web_link(link) == ""
    line = _line(_src("Shop", link, 10.0))
    assert [r.link for r in vendor.build_rows([line], [])] == [""]


def test_a_plain_host_name_is_a_site() -> None:
    assert vendor.website("https://shop.xn--bcher-kva.example/a") == "https://shop.xn--bcher-kva.example/"
    assert vendor.website("https://a-b.example.co.uk/") == "https://a-b.example.co.uk/"


def test_a_finding_that_is_no_row_is_not_cited() -> None:
    stray = MandatoryFinding("unicor", "UNICOR", "gone", 5.0, "https://unicor.gov/a")
    unknown = MandatoryFinding("nobody", "Nobody", "l1", 5.0, "https://nobody.example.com/")
    elsewhere = MandatoryFinding("unicor", "UNICOR", "l1", 5.0, "https://unicor.example.com/")
    for finding in (stray, unknown, elsewhere):
        assert [r.type for r in vendor.build_rows([PRINTER], [finding])] == ["GSA", "Open market"]
        assert [s["url"] for s in vendor.cited_sources([PRINTER], [finding])] == [
            "https://gsaadvantage.gov/", "https://cdwg.com/"]


def test_an_items_link_goes_to_the_first_of_two_equally_low_sources() -> None:
    line = _line(_src("Dear", "https://dear.example.com/", 9.0), _src("First", "https://first.example.com/", 5.0),
                 _src("Last", "https://last.example.com/", 5.0))
    assert vendor.item_answer(line)["link"] == "https://first.example.com/"


def test_a_mandatory_source_is_one_row_for_all_its_items() -> None:
    lines = [PRINTER, ROLLS]
    findings = [ABILITYONE, MandatoryFinding("abilityone", "AbilityOne", "l2", 3.0, "https://abilityone.gov/rolls")]
    rows = [r for r in vendor.build_rows(lines, findings) if r.type == vendor.MANDATORY]
    assert [(r.unit_prices, r.link) for r in rows] == [({"l1": 395.0, "l2": 3.0}, "https://abilityone.gov/")]
    assert vendor.answer_row(rows[0], lines)["price"] == "431.00"


def test_a_rows_type_is_that_of_the_first_source_seen_on_its_site() -> None:
    lines = [
        EstimateLine(id="l1", description="x", sources=[
            _src("Shop", "https://shop.example.com/a", 5.0, SourceType.PRIOR_PURCHASE)]),
        EstimateLine(id="l2", description="y", sources=[
            _src("Shop", "https://shop.example.com/b", 6.0, SourceType.GSA_ADVANTAGE)]),
    ]
    assert [r.type for r in vendor.build_rows(lines, [])] == ["Prior purchase"]
