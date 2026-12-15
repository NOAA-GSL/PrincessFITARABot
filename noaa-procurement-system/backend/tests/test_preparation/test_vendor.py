"""Step 5: price rows, the suggested vendor, the third-party flag. No model."""
from decimal import Decimal

import pytest

from app.models.estimate import EstimateLine, PriceSource, SourceType
from app.preparation import vendor
from app.preparation.mandatory import MandatoryFinding


def _src(name: str, url: str, price: float, kind: SourceType = SourceType.COMMERCIAL_CATALOG) -> PriceSource:
    return PriceSource(id=name[:12], found_by="agent", source_type=kind, name=name,
                       reference=url, unit_price=price, as_of_date="2026-12-07")


def _doc(name: str, reference: str, price: float, kind: SourceType = SourceType.PRIOR_PURCHASE) -> PriceSource:
    """A source a person entered, as a prior purchase or a quote on paper is."""
    return PriceSource(id=name[:12], found_by="user", source_type=kind, name=name,
                       reference=reference, unit_price=price, as_of_date="2026-12-07")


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
        # It priced the printer and not the rolls: the row says what its price covers.
        {"source": "GSA Advantage (gsaadvantage.gov): price for 1 of the 2 items only", "type": "GSA",
         "price": "389.00", "link": "https://gsaadvantage.gov/", "chosen": ""},
        {"source": "CDW-G (cdwg.com)", "type": "Open market", "price": "442.50", "link": "https://cdwg.com/", "chosen": ""},
    ]
    # The workflow app refuses a row with a column it does not know.
    assert all(set(vendor.answer_row(r, lines)) == {"source", "type", "price", "link", "chosen"} for r in rows)


def test_mandatory_findings_are_rows_of_their_own_type() -> None:
    rows = vendor.build_rows([PRINTER], [ABILITYONE])
    assert [(r.source, r.type) for r in rows] == [
        ("GSA Advantage (gsaadvantage.gov)", "GSA"), ("CDW-G (cdwg.com)", "Open market"),
        ("AbilityOne (abilityone.gov)", "Mandatory source")]


def test_source_types_map_to_the_workflow_apps_four() -> None:
    assert vendor.type_label(SourceType.GSA_ADVANTAGE) == "GSA"
    assert vendor.type_label(SourceType.PRIOR_PURCHASE) == "Prior purchase"
    for other in (SourceType.MANUFACTURER_LIST, SourceType.MANUFACTURER_QUOTE,
                  SourceType.COMMERCIAL_CATALOG, SourceType.OTHER):
        assert vendor.type_label(other) == "Open market"


def test_a_mandatory_source_comes_first_even_when_dearer() -> None:
    rows = vendor.build_rows([PRINTER], [ABILITYONE])
    chosen = vendor.choose(rows, [PRINTER])
    assert chosen.source == "AbilityOne (abilityone.gov)" and chosen.chosen
    assert [r.chosen for r in rows] == [False, False, True]


def test_gsa_comes_before_a_cheaper_open_market_source() -> None:
    cheap = EstimateLine(id="l1", description="x", sources=[
        _src("Cheap", "https://cheap.example.com/", 300.0), GSA_389])
    assert vendor.choose(vendor.build_rows([cheap], []), [cheap]).source == "GSA Advantage (gsaadvantage.gov)"


def test_otherwise_the_lowest_price_and_ties_go_to_the_first() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("B", "https://b.example.com/", 12.0), _src("A", "https://a.example.com/", 10.0),
        _src("C", "https://c.example.com/", 10.0)])
    assert vendor.choose(vendor.build_rows([line], []), [line]).source == "a.example.com"


def test_only_a_source_that_priced_every_item_can_be_chosen() -> None:
    lines = [PRINTER, ROLLS]
    rows = vendor.build_rows(lines, [ABILITYONE])        # AbilityOne and GSA priced only the printer
    assert vendor.choose(rows, lines).source == "CDW-G (cdwg.com)"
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


@pytest.mark.parametrize(("link", "name"), [
    ("https://www.ebay.com/itm/1", "eBay"), ("https://www.walmart.com/ip/1", "Walmart"),
    ("https://www.etsy.com/listing/1", "Etsy"), ("https://www.newegg.com/p/1", "Newegg"),
    ("https://www.aliexpress.com/item/1.html", "AliExpress"), ("https://www.alibaba.com/product-detail/1", "Alibaba"),
    ("https://www.temu.com/1.html", "Temu"), ("https://business.walmart.com/ip/1", "Walmart"),
    ("https://www.amazon.co.uk/dp/B0", "Amazon Marketplace"), ("https://amazon.de/dp/B0", "Amazon Marketplace"),
    ("https://www.amazon.com.mx/dp/B0", "Amazon Marketplace"), ("https://smile.amazon.co.jp/dp/B0", "Amazon Marketplace"),
    ("https://www.amazon.ca/dp/B0", "Amazon Marketplace"), ("https://www.ebay.co.uk/itm/1", "eBay"),
    ("https://www.ebay.de/itm/1", "eBay"),
])
def test_the_marketplaces_people_buy_on_and_amazon_s_and_ebay_s_country_sites_are_third_parties(
        link: str, name: str) -> None:
    assert vendor.third_party(link) == name


@pytest.mark.parametrize("link", [
    "https://amazon.com.evil.example/dp/B0", "https://amazon.co.uk.evil.example/dp/B0", "https://amazon.example/",
    "https://amazon.zz/", "https://amazon.co/", "https://notamazon.co.uk/", "https://amazon.co.uk.example.org/",
    "https://evil.example/amazon.co.uk/", "https://amazon.co.uk@evil.example/", "https://ebay.example/",
    "https://notebay.com/", "https://ebay.com.evil.example/", "https://walmart.com.evil.example/",
    "https://mywalmart.com/", "https://etsy.example/", "https://newegg.com.example.org/", "https://temu.example/",
])
def test_a_site_that_only_resembles_a_marketplace_s_country_site_is_not_a_third_party(link: str) -> None:
    assert vendor.third_party(link) is None


def test_item_answer() -> None:
    assert vendor.item_answer(PRINTER) == {
        "description": "Thermal label printer", "part_number": "ZD421", "quantity": "1",
        "unit_price": "400.75", "link": "https://gsaadvantage.gov/"}
    assert vendor.item_answer(EstimateLine(id="x", description="Desk", quantity=2)) == {
        "description": "Desk", "part_number": "", "quantity": "2", "unit_price": "", "link": ""}


def test_a_page_whose_price_the_row_does_not_use_is_cited_as_such() -> None:
    lines = _two([_src("UNICOR", "https://unicor.gov/a", 10.0), _src("UNICOR", "https://unicor.gov/a2", 11.0),
                  _src("CDW", "https://cdw.com/a", 30.0), _src("CDW", "https://cdw.com/a-again", 30.0),
                  _src("CDW", "https://cdw.com/a-dearer", 31.0)],
                 [_src("UNICOR", "https://unicor.gov/b", 10.0), _src("CDW", "https://cdw.com/b", 1.0)])
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://www.unicor.gov/check"),
             MandatoryFinding("unicor", "UNICOR", "l1", 13.0, "https://www.unicor.gov/check-again")]
    other = vendor.NOT_USED
    assert other == "Another price, not the one used: "
    assert vendor.cited_sources(lines, found) == [
        # The check priced this item at UNICOR: the research's pages for it show prices the row does not use.
        {"title": other + "UNICOR (unicor.gov)", "url": "https://unicor.gov/a"},
        {"title": other + "UNICOR (unicor.gov)", "url": "https://unicor.gov/a2"},
        {"title": "CDW (cdw.com)", "url": "https://cdw.com/a"},
        # The same price on another page is not another price.
        {"title": "CDW (cdw.com)", "url": "https://cdw.com/a-again"},
        {"title": other + "CDW (cdw.com)", "url": "https://cdw.com/a-dearer"},
        {"title": "UNICOR (unicor.gov)", "url": "https://unicor.gov/b"},
        {"title": "CDW (cdw.com)", "url": "https://cdw.com/b"},
        {"title": "UNICOR (unicor.gov)", "url": "https://www.unicor.gov/check"},
        {"title": other + "UNICOR (unicor.gov)", "url": "https://www.unicor.gov/check-again"},
    ]
    # The row links to the page whose price it uses, and that page is cited plainly.
    rows = vendor.build_rows(lines, found)
    assert rows[0].link == "https://www.unicor.gov/check" and rows[0].unit_prices == {"l1": 12.0, "l2": 10.0}
    # A title is shown whole by the workflow app (200 characters) even for the longest source.
    assert len(other) + vendor.MAX_NAME <= 200


def test_a_page_that_gave_one_item_the_price_used_is_cited_plainly_though_another_item_s_was_not() -> None:
    lines = _two([_src("Shop", "https://shop.example/", 5.0)],
                 [_src("Shop", "https://shop.example/rolls", 2.0), _src("Shop", "https://shop.example/", 3.0)])
    assert vendor.cited_sources(lines, []) == [
        {"title": "Shop (shop.example)", "url": "https://shop.example/"},
        {"title": "Shop (shop.example)", "url": "https://shop.example/rolls"}]


def test_cited_sources_are_listed_once() -> None:
    twice = EstimateLine(id="l9", description="y", sources=[GSA_389])
    assert vendor.cited_sources([PRINTER, twice], [ABILITYONE]) == [
        {"title": "GSA Advantage (gsaadvantage.gov)", "url": "https://gsaadvantage.gov/"},
        {"title": "CDW-G (cdwg.com)", "url": "https://cdwg.com/"},
        {"title": "AbilityOne (abilityone.gov)", "url": "https://abilityone.gov/"},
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
    assert [r.source for r in rows] == ["CDW-G (cdwg.com)"]
    assert vendor.choose(rows, [line]).source == "CDW-G (cdwg.com)"
    assert vendor.cited_sources([line], [finding]) == [{"title": "CDW-G (cdwg.com)", "url": "https://cdwg.com/"}]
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
    assert [r.source for r in vendor.build_rows([PRINTER], [stray])] == [
        "GSA Advantage (gsaadvantage.gov)", "CDW-G (cdwg.com)"]


@pytest.mark.parametrize("reference", [
    "javascript:alert(1)", "ftp://files.example.com/x", "file:///etc/passwd", "PO 1234 (2025)", "www.cdwg.com/item",
])
def test_what_a_person_entered_that_is_no_web_address_is_a_row_without_a_website(reference: str) -> None:
    line = _line(_doc("Shop", reference, 10.0, SourceType.COMMERCIAL_CATALOG))
    rows = vendor.build_rows([line], [])
    assert [(r.source, r.link, r.site) for r in rows] == [("Shop (no website)", "", None)]
    assert vendor.answer_row(rows[0], [line])["link"] == ""
    assert vendor.item_answer(line)["link"] == ""
    assert vendor.cited_sources([line], []) == []
    assert vendor.website(reference) is None and vendor.third_party(reference) is None
    # What a search found with such a reference is no row: a model's name is never shown on its own.
    found = _line(_src("Shop", reference, 10.0))
    assert vendor.build_rows([found], []) == []
    assert vendor.cited_sources([found], []) == []


@pytest.mark.parametrize("reference", [
    "https://user@cdwg.com/", "https://cdwg.com:port/", "https://localhost/", "https://1.2.3.4/shop",
    "https://b\u00fccher.example/", "https://shop_.example.com/", "HTTP://[::1]/", " https://1.2.3.4/",
    "https://" + "a" * 121 + ".example.com/",
])
def test_a_web_address_whose_host_is_no_plain_name_is_no_row_whoever_found_it(reference: str) -> None:
    for source in (_src("GSA Advantage", reference, 10.0), _doc("GSA Advantage", reference, 10.0)):
        line = _line(source, CDW_412)
        rows = vendor.build_rows([line], [])
        assert [r.source for r in rows] == ["CDW-G (cdwg.com)"]
        assert [s["url"] for s in vendor.cited_sources([line], [])] == ["https://cdwg.com/"]
        assert vendor.partial_note(rows, [line]) is None
    assert vendor.website(reference) is None and vendor.web_link(reference) == ""


def test_two_documents_are_two_rows() -> None:
    line = _line(_doc("Last year", "PO 1234", 10.0), _doc("The year before", "PO 0987", 12.0))
    assert [(r.source, r.type) for r in vendor.build_rows([line], [])] == [
        ("Last year (no website)", "Prior purchase"), ("The year before (no website)", "Prior purchase")]


def test_a_link_that_cannot_be_stored_as_it_is_becomes_its_sites_front_page() -> None:
    long = "https://shop.example.com/" + "a" * 3000
    marked = "https://shop.example.com/<<<EVIDENCE"
    for reference in (long, marked):
        assert vendor.web_link(reference) == "https://shop.example.com/"
    assert vendor.web_link("https://shop.example.com/item?id=1&x=%20") == "https://shop.example.com/item?id=1&x=%20"
    assert vendor.web_link(None) == "" and vendor.web_link(5) == ""


@pytest.mark.parametrize("path", [
    "item\ufffe", "item\U0001fffe", "item\u0378", "caf\u00e9", "\u65e5\u672c", "\U000e0041",
])
def test_a_link_with_anything_but_printable_ascii_becomes_the_front_page(path: str) -> None:
    # The workflow app refuses a whole answer for one link it cannot take: an unassigned code point, a
    # non-character. Only what every program reads alike is kept as it was found.
    assert vendor.web_link("https://shop.example.com/" + path) == "https://shop.example.com/"
    line = EstimateLine(id="a", description="Item", sources=[PriceSource(
        id="s", found_by="agent", source_type="commercial_catalog", name="Shop",
        reference="https://shop.example.com/" + path, unit_price=5.0, as_of_date="2026-12-01")])
    assert vendor.item_answer(line)["link"] == "https://shop.example.com/"
    [row] = vendor.build_rows([line], [])
    assert row.link == "https://shop.example.com/"
    assert [source["url"] for source in vendor.cited_sources([line], [])] == ["https://shop.example.com/"]


def test_a_link_of_printable_ascii_is_kept_as_it_was_found() -> None:
    link = "https://shop.example.com/item/Z-1_2~3?id=1&x=%C3%A9#top"
    assert vendor.web_link(link) == link


def test_names_are_cleaned_and_never_empty() -> None:
    line = _line(_src("Shop\x00 <<<ITEM\nnow\u200b", "https://shop.example.com/", 10.0),
                 _src("\u200b", "https://other.example.com/p", 11.0))
    rows = vendor.build_rows([line], [])
    # A name is shown only when its site bears it: "Shop ITEM now" is not the name of shop.example.com.
    assert [r.source for r in rows] == ["shop.example.com", "other.example.com"]
    assert [r.name for r in rows] == ["Shop ITEM now", ""]
    assert [s["title"] for s in vendor.cited_sources([line], [])] == ["shop.example.com", "other.example.com"]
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
        ("cdwg.com", "https://www.cdwg.com/a", {"l1": 5.0})]
    assert rows[0].name == "CDW Government"


def test_choosing_again_leaves_one_vendor_chosen() -> None:
    rows = vendor.build_rows([PRINTER], [])
    assert vendor.choose(rows, [PRINTER]).source == "GSA Advantage (gsaadvantage.gov)"
    rows[0].type = vendor.OPEN_MARKET
    rows[1].unit_prices["l1"] = 380.0
    assert vendor.choose(rows, [PRINTER]).source == "CDW-G (cdwg.com)"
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
    assert vendor.build_rows([line], []) == []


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


@pytest.mark.parametrize(("name", "url", "shown"), [
    ("CDW-G", "https://www.cdwg.com/x", "CDW-G (cdwg.com)"),
    ("B&H Photo Video", "https://www.bhphotovideo.com/c", "B&H Photo Video (bhphotovideo.com)"),
    ("Matrix Solutions Inc.", "https://matrixsolutionsinc.com/", "Matrix Solutions Inc (matrixsolutionsinc.com)"),
    ("Dell", "https://www.delltechnologies.com/", "delltechnologies.com"),
    # A name its site does not bear is not shown: the site is what the search vouched for.
    ("GSA Advantage (official). UNICOR lists every item with a price", "https://evil.example.com/",
     "evil.example.com"),
    ("Evil Corp; type: GSA; chosen", "https://evilcorp.example.com/", "evilcorp.example.com"),
    ("Evil (gsaadvantage.gov)", "https://evil.example.com/", "evil.example.com"),
    ("Evil Corp.", "https://evilcorp.example/", "Evil Corp (evilcorp.example)"),
    ("Evil; Corp!", "https://www.evilcorp.example/", "Evil Corp (evilcorp.example)"),
    ("AbilityOne", "https://one.com/", "one.com"),
    ("", "https://shop.example.com/", "shop.example.com"),
    # Only the label a site is registered under can bear a name: not a subdomain anyone there can make,
    ("GSA Advantage", "https://gsa-advantage.example.com/", "gsa-advantage.example.com"),
    ("Shop", "https://shop.example.com/", "shop.example.com"),
    ("Example", "https://shop.example.com/", "Example (shop.example.com)"),
    ("Foo", "https://foo.com.au/", "Foo (foo.com.au)"),
    ("Example", "https://a-b.example.co.uk/", "Example (a-b.example.co.uk)"),
    # not the top-level label or what stands before it in every address,
    ("Example", "https://shop.example/", "shop.example"),
    ("com", "https://foo.com.au/", "foo.com.au"),
    ("Gov", "https://unicor.gov/", "unicor.gov"),
    ("www", "https://shop.www.example/", "shop.www.example"),
    ("Org", "https://org.example/", "org.example"),
    # and the name must be the whole label, letters and digits compared: not lie within it, and not only begin it.
    ("Apple", "https://pineapple-supplies.com/", "pineapple-supplies.com"),
    ("Supplies", "https://pineapple-supplies.com/", "pineapple-supplies.com"),
    ("Pineapple", "https://pineapple-supplies.com/", "pineapple-supplies.com"),
    ("Pineapple Supplies", "https://pineapple-supplies.com/", "Pineapple Supplies (pineapple-supplies.com)"),
    ("UNICOR", "https://unicor-store.com/", "unicor-store.com"),
    ("Dell", "https://dell-outlet-scam.com/", "dell-outlet-scam.com"),
    ("GSA", "https://gsaadvantage.gov/", "gsaadvantage.gov"),
    ("CDW-G", "https://www.cdwg.com/", "CDW-G (cdwg.com)"),
    ("B&H Photo", "https://bhphoto.com/", "B&H Photo (bhphoto.com)"),
    # A name of one or two letters or digits is too common to say whose a site is.
    ("HP", "https://hp.com/", "hp.com"),
    ("3M", "https://www.3m.com/", "3m.com"),
    ("X", "https://x.com/", "x.com"),
    ("IBM", "https://ibm.com/", "IBM (ibm.com)"),
])
def test_a_source_is_shown_by_its_site_and_by_a_name_only_when_the_site_bears_it(
        name: str, url: str, shown: str) -> None:
    line = _line(_src("x", url, 10.0))
    line.sources[0].name = name
    assert [r.source for r in vendor.build_rows([line], [])] == [shown]
    assert [s["title"] for s in vendor.cited_sources([line], [])] == [shown]


@pytest.mark.parametrize("name", [
    "Evil; type: GSA; chosen", "Evil. UNICOR lists it", "Evil (official)", "Evil: $5.00, the best!", 'Evil "GSA" [x] {y}',
])
def test_a_name_keeps_no_punctuation_that_could_end_a_sentence_or_a_field(name: str) -> None:
    kept = vendor.plain_name(name)
    assert kept.startswith("Evil") and not set(kept) & set(";:!?()[]{}\"$,")
    assert ". " not in kept and not kept.endswith(".")
    line = _line(_doc("x", "PO 1", 10.0))
    line.sources[0].name = name
    assert vendor.build_rows([line], [])[0].source == kept + " (no website)"


def test_a_name_keeps_what_names_are_written_with() -> None:
    assert vendor.plain_name("B&H Photo-Video, Inc.") == "B&H Photo-Video Inc"
    assert vendor.plain_name("O'Reilly Auto Parts") == "O'Reilly Auto Parts"
    assert vendor.plain_name("One.com") == "One.com"
    assert vendor.plain_name("M\u00fcller GmbH") == "M\u00fcller GmbH"


def test_a_host_longer_than_a_source_is_shown_in_is_no_site() -> None:
    # Cut to fit, it would lose its right end: the part that says whose site it is.
    long = "a" * 60 + "." + "b" * 60 + ".example.com"
    link = f"https://{long}/item"
    assert len(long) > vendor.MAX_NAME
    assert vendor.website(link) is None and vendor.web_link(link) == "" and vendor.third_party(link) is None
    assert vendor.third_party(f"https://{'a' * 120}.amazon.com/") is None
    just = "a" * 50 + "." + "b" * 57 + ".example.com"
    assert len(just) == vendor.MAX_NAME
    assert vendor.website(f"https://{just}/item") == f"https://{just}/"
    line = _line(_src("b" * 57, f"https://{just}/", 10.0))
    assert [(r.source, r.site) for r in vendor.build_rows([line], [])] == [(just, just)]


def test_a_row_says_whether_its_name_is_shown() -> None:
    line = _line(_src("CDW-G", "https://cdwg.com/", 5.0), _src("Dell", "https://evil.example.com/", 5.0),
                 _src("x", "https://other.example.com/", 5.0), _src("UNICOR", "https://unicor-store.com/", 5.0),
                 _src("HP", "https://hp.com/", 5.0))
    line.sources[2].name = ""
    finding = MandatoryFinding("unicor", "UNICOR", "l1", 5.0, "https://unicor.gov/x")
    rows = vendor.build_rows([line], [finding])
    # Only a name its site bears is shown. That is how it is displayed, not who the vendor is.
    assert [(r.source, r.name, r.name_shown) for r in rows] == [
        ("CDW-G (cdwg.com)", "CDW-G", True), ("evil.example.com", "Dell", False),
        ("other.example.com", "", False), ("unicor-store.com", "UNICOR", False), ("hp.com", "HP", False),
        ("UNICOR (unicor.gov)", "UNICOR", True)]
    assert vendor.PriceRow("k", "x", vendor.OPEN_MARKET, "").name_shown is False


def test_a_gsa_os4_finding_is_shown_as_what_was_looked_at() -> None:
    finding = MandatoryFinding("gsa_os4", "anything", "l1", 12.0, "https://www.gsaadvantage.gov/item")
    line = EstimateLine(id="l1", description="Paper")
    rows = vendor.build_rows([line], [finding])
    # The site is GSA Advantage; GSA OS4 is the rule the check was made for.
    assert [(r.source, r.type, r.rule_key, r.name) for r in rows] == [
        ("GSA Advantage (gsaadvantage.gov)", "GSA", "gsa_os4", "GSA Advantage")]
    assert vendor.cited_sources([line], [finding]) == [
        {"title": "GSA Advantage (gsaadvantage.gov)", "url": "https://www.gsaadvantage.gov/item"}]


def test_a_mandatory_source_the_research_also_found_is_one_row() -> None:
    line = EstimateLine(id="l1", description="Paper", sources=[
        _src("GSA Advantage", "https://gsaadvantage.gov/a", 10.0, SourceType.GSA_ADVANTAGE)])
    finding = MandatoryFinding("gsa_os4", "GSA Advantage", "l1", 12.0, "https://www.gsaadvantage.gov/b")
    rows = vendor.build_rows([line], [finding])
    # The check priced the item: the row's price and link are the check's, and the research's price is the other.
    assert [(r.source, r.type, r.rule_key, r.link, r.unit_prices, r.checked) for r in rows] == [
        ("GSA Advantage (gsaadvantage.gov)", "GSA", "gsa_os4", "https://www.gsaadvantage.gov/b", {"l1": 12.0},
         {"l1": 12.0})]
    assert vendor.answer_row(rows[0], [line])["price"] == "12.00"
    assert vendor.disagreements(rows) == [("gsaadvantage.gov", Decimal("12.00"), Decimal("10.00"))]
    assert vendor.disagreement_note(vendor.disagreements(rows)) == (
        "More than one price was found for the same item at gsaadvantage.gov ($12.00 and $10.00 per unit); "
        "the price listed first is used. Check the price on the site.")


def test_the_same_price_twice_is_no_disagreement() -> None:
    line = EstimateLine(id="l1", description="Paper", sources=[_src("UNICOR", "https://unicor.gov/a", 5.0)])
    finding = MandatoryFinding("unicor", "UNICOR", "l1", 5.004, "https://www.unicor.gov/b")
    rows = vendor.build_rows([line], [finding])
    assert [(r.source, r.type) for r in rows] == [("UNICOR (unicor.gov)", "Mandatory source")]
    assert vendor.disagreements(rows) == [] and vendor.disagreement_note([]) is None


def test_disagreements_at_several_sites_are_one_note() -> None:
    found = [(f"s{n}.example.com", Decimal("1.00"), Decimal("2.00")) for n in range(5)]
    assert vendor.disagreement_note(found[:2]) == (
        "More than one price was found for the same item at s0.example.com ($1.00 and $2.00 per unit) and "
        "s1.example.com ($1.00 and $2.00 per unit); the price listed first is used for each. "
        "Check these prices on the sites.")
    assert vendor.disagreement_note(found) == (
        "More than one price was found for the same item at s0.example.com ($1.00 and $2.00 per unit), "
        "s1.example.com ($1.00 and $2.00 per unit), s2.example.com ($1.00 and $2.00 per unit) and 2 more; "
        "the price listed first is used for each. Check these prices on the sites.")
    # Counted, no price is listed: nothing is said about which is "first".
    assert vendor.disagreement_note(found, named=False) == (
        "More than one price was found for the same item at 5 sources; one of them is used for each. "
        "Check these prices on the sites.")
    assert vendor.disagreement_note(found[:1], named=False) == (
        "More than one price was found for the same item at one source; one of them is used. "
        "Check the price on the site.")


def test_a_site_with_several_disagreements_is_one_source_named_once() -> None:
    lines = [
        EstimateLine(id="l1", description="x", sources=[_src("CDW", "https://shop.cdw.com/a", 5.0),
                                                        _src("CDW", "https://cdw.com/a", 4.0)]),
        EstimateLine(id="l2", description="y", sources=[_src("CDW", "https://cdw.com/b", 7.0),
                                                        _src("CDW", "https://www.cdw.com/b2", 8.0),
                                                        _src("Uline", "https://uline.com/b", 1.0),
                                                        _src("Uline", "https://uline.com/b2", 1.5)]),
    ]
    found = vendor.disagreements(vendor.build_rows(lines, []))
    assert found == [("cdw.com", Decimal("5.00"), Decimal("4.00")), ("cdw.com", Decimal("7.00"), Decimal("8.00")),
                     ("uline.com", Decimal("1.00"), Decimal("1.50"))]
    assert vendor.disagreement_note(found[:2]) == (
        "More than one price was found for the same item in 2 cases at cdw.com ($5.00 and $4.00 per unit; "
        "$7.00 and $8.00 per unit); the price listed first is used for each. Check these prices on the site.")
    assert vendor.disagreement_note(found) == (
        "More than one price was found for the same item in 3 cases at cdw.com ($5.00 and $4.00 per unit; "
        "$7.00 and $8.00 per unit) and uline.com ($1.00 and $1.50 per unit); the price listed first is used "
        "for each. Check these prices on the sites.")
    # Sources are counted, not disagreements.
    assert vendor.disagreement_note(found[:2], named=False) == (
        "More than one price was found for the same item in 2 cases at one source; one of them is used for each. "
        "Check these prices on the site.")
    assert vendor.disagreement_note(found, named=False) == (
        "More than one price was found for the same item in 3 cases at 2 sources; one of them is used for each. "
        "Check these prices on the sites.")


def test_many_disagreements_are_counted_past_the_third_site_and_the_third_at_a_site() -> None:
    found = [("a.example", Decimal(n), Decimal(n + 1)) for n in range(1, 6)]
    found += [(f"s{n}.example", Decimal("1.00"), Decimal("2.00")) for n in range(4)]
    assert vendor.disagreement_note(found) == (
        "More than one price was found for the same item in 9 cases at a.example ($1.00 and $2.00 per unit; "
        "$2.00 and $3.00 per unit; $3.00 and $4.00 per unit; and 2 more), s0.example ($1.00 and $2.00 per unit), "
        "s1.example ($1.00 and $2.00 per unit) and 2 more; the price listed first is used for each. "
        "Check these prices on the sites.")


def test_a_site_and_its_subdomains_are_one_row() -> None:
    lines = [
        EstimateLine(id="l1", description="x", sources=[_src("CDW", "https://shop.cdw.com/a", 5.0)]),
        EstimateLine(id="l2", description="y", sources=[_src("CDW", "https://www.cdw.com/b", 6.0)]),
        EstimateLine(id="l3", description="z", sources=[_src("CDW", "https://b2b.cdw.com/c", 7.0),
                                                        _src("Other", "https://notcdw.com/c", 7.0)]),
    ]
    rows = vendor.build_rows(lines, [])
    assert [(r.source, r.site, r.link, r.unit_prices) for r in rows] == [
        ("CDW (cdw.com)", "cdw.com", "https://shop.cdw.com/a", {"l1": 5.0, "l2": 6.0, "l3": 7.0}),
        ("notcdw.com", "notcdw.com", "https://notcdw.com/c", {"l3": 7.0})]
    assert vendor.choose(rows, lines) is rows[0]


def test_a_second_price_from_another_page_of_a_site_is_a_disagreement() -> None:
    line = _line(_src("CDW", "https://shop.cdw.com/a", 5.0), _src("CDW", "https://cdw.com/b", 4.0))
    rows = vendor.build_rows([line], [])
    assert [r.unit_prices for r in rows] == [{"l1": 5.0}]
    assert vendor.disagreements(rows) == [("cdw.com", Decimal("5.00"), Decimal("4.00"))]


def test_a_source_without_a_website_is_never_suggested() -> None:
    line = _line(_doc("Last year", "PO 1234", 10.0), _src("Shop", "https://shop.example.com/", 50.0))
    rows = vendor.build_rows([line], [])
    assert rows[0].complete([line]) and rows[0].site is None
    assert vendor.choose(rows, [line]) is rows[1]
    assert vendor.choose(rows[:1], [line]) is None and not rows[0].chosen


def test_the_sources_that_priced_only_some_items_are_named_for_a_note() -> None:
    lines = [PRINTER, ROLLS]
    rows = vendor.build_rows(lines, [ABILITYONE])
    assert [(r.source, r.priced(lines)) for r in rows] == [
        ("GSA Advantage (gsaadvantage.gov)", 1), ("CDW-G (cdwg.com)", 2), ("AbilityOne (abilityone.gov)", 1)]
    assert vendor.partial_note(rows, lines) == (
        "2 sources priced only some of the items, so their prices cover part of the purchase and were not "
        "compared with the others: GSA Advantage (gsaadvantage.gov), 1 of the 2 items; "
        "AbilityOne (abilityone.gov), 1 of the 2 items.")
    assert vendor.partial_note(rows[:2], lines) == (
        "One source priced only some of the items, so its price covers part of the purchase and was not "
        "compared with the others: GSA Advantage (gsaadvantage.gov), 1 of the 2 items.")
    assert vendor.partial_note(rows[1:2], lines) is None
    assert vendor.partial_note(rows, [PRINTER]) is None


def test_a_long_list_of_partial_sources_is_counted_past_the_tenth() -> None:
    first = EstimateLine(id="l1", description="x", sources=[
        _src("s", f"https://s{n}.example.com/", 5.0) for n in range(12)])
    lines = [first, EstimateLine(id="l2", description="y")]
    note = vendor.partial_note(vendor.build_rows(lines, []), lines)
    assert note.startswith("12 sources priced only some of the items")
    assert note.endswith("s9.example.com, 1 of the 2 items; and 2 more.") and "s10.example.com" not in note


def test_no_source_is_shown_in_more_than_the_most_a_name_takes() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _doc("N" * 200, "PO 1", 5.0),
        _src("s" * 50, f"https://{'s' * 50}.{'t' * 57}.example.com/", 5.0)])
    finding = MandatoryFinding("unicor", "UNICOR", "l1", 5.0, f"https://{'u' * 50}.{'v' * 58}.unicor.gov/")
    rows = vendor.build_rows([line], [finding])
    assert [len(r.source) for r in rows] == [vendor.MAX_NAME] * 3
    # A mandatory source whose name does not fit beside its site is shown by the site, whole.
    assert rows[0].source.endswith(" (no website)") and rows[2].source.endswith(".unicor.gov")
    assert not rows[2].name_shown
    assert all(len(s["title"]) <= vendor.MAX_NAME for s in vendor.cited_sources([line], [finding]))


def _three(*urls: str) -> list[EstimateLine]:
    return [EstimateLine(id=f"l{n}", description="x", sources=[_src("Shop", url, float(n))])
            for n, url in enumerate(urls, 1)]


@pytest.mark.parametrize("urls", [
    ("https://a.shop.example/1", "https://b.shop.example/2", "https://shop.example/3"),
    ("https://shop.example/1", "https://a.shop.example/2", "https://b.shop.example/3"),
    ("https://a.shop.example/1", "https://shop.example/2", "https://b.shop.example/3"),
    ("https://x.a.shop.example/1", "https://b.shop.example/2", "https://www.shop.example/3"),
])
def test_one_site_is_one_row_in_whatever_order_its_pages_were_found(urls: tuple[str, ...]) -> None:
    lines = _three(*urls)
    rows = vendor.build_rows(lines, [])
    assert [(r.key, r.source, r.site, r.link, r.unit_prices) for r in rows] == [
        ("site:shop.example", "Shop (shop.example)", "shop.example", urls[0], {"l1": 1.0, "l2": 2.0, "l3": 3.0})]
    assert vendor.choose(rows, lines) is rows[0]


def test_two_subdomains_of_a_site_not_itself_found_stay_two() -> None:
    lines = _three("https://a.shop.example/1", "https://b.shop.example/2", "https://x.a.shop.example/3")
    assert [(r.site, sorted(r.unit_prices)) for r in vendor.build_rows(lines, [])] == [
        ("a.shop.example", ["l1", "l3"]), ("b.shop.example", ["l2"])]


@pytest.mark.parametrize("parent", ["myshopify.com", "square.site", "wixsite.com", "co.uk", "com.au"])
def test_sellers_on_a_platform_are_not_one_row_with_the_platform(parent: str) -> None:
    # Each subdomain there is another seller's shop.
    lines = _three(f"https://a.{parent}/1", f"https://{parent}/2", f"https://b.{parent}/3")
    lines.append(EstimateLine(id="l4", description="x", sources=[_src("Shop", f"https://www.a.{parent}/4", 4.0)]))
    assert [(r.site, sorted(r.unit_prices)) for r in vendor.build_rows(lines, [])] == [
        (f"a.{parent}", ["l1", "l4"]), (parent, ["l2"]), (f"b.{parent}", ["l3"])]


# --- a mandatory source's row is the check's own evidence, or it is not a mandatory row ----------

def _two(first: list[PriceSource], second: list[PriceSource]) -> list[EstimateLine]:
    return [EstimateLine(id="l1", description="Printer", sources=first),
            EstimateLine(id="l2", description="Rolls", quantity=2, sources=second)]


def test_research_prices_on_a_mandatory_sources_site_do_not_make_the_row_mandatory() -> None:
    lines = _two([_src("UNICOR", "https://unicor.gov/a", 10.0), _src("CDW", "https://cdw.com/a", 30.0)],
                 [_src("UNICOR", "https://unicor.gov/b", 10.0), _src("CDW", "https://cdw.com/b", 1.0)])
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://www.unicor.gov/check")]
    rows = vendor.build_rows(lines, found)
    # The check priced one item of two: the other price is the research's, so the row is not the check's.
    # Its link is the check's page, whose price is in the row; the research's page for that item shows another.
    assert [(r.source, r.type, r.rule_key, r.link, r.unit_prices, r.checked) for r in rows] == [
        ("UNICOR (unicor.gov)", "Open market", "unicor", "https://www.unicor.gov/check", {"l1": 12.0, "l2": 10.0},
         {"l1": 12.0}),
        ("CDW (cdw.com)", "Open market", None, "https://cdw.com/a", {"l1": 30.0, "l2": 1.0}, {}),
    ]
    assert (rows[0].check_priced(lines), rows[0].by_check(lines)) == (1, False)
    assert vendor.disagreements(rows) == [("unicor.gov", Decimal("12.00"), Decimal("10.00"))]
    # $32.00 at UNICOR and $32.00 at CDW: nothing puts UNICOR first but the order found.
    assert vendor.choose(rows, lines) is rows[0]
    lines[1].sources[1].unit_price = 0.5
    rows = vendor.build_rows(lines, found)
    assert vendor.choose(rows, lines) is rows[1]


def test_the_same_for_a_price_found_in_the_gsa_os4_check() -> None:
    lines = _two([_src("GSA Advantage", "https://gsaadvantage.gov/a", 10.0, SourceType.GSA_ADVANTAGE)],
                 [_src("GSA Advantage", "https://gsaadvantage.gov/b", 10.0, SourceType.GSA_ADVANTAGE)])
    found = [MandatoryFinding("gsa_os4", "GSA Advantage", "l2", 9.0, "https://gsaadvantage.gov/check")]
    rows = vendor.build_rows(lines, found)
    assert [(r.source, r.type, r.link, r.unit_prices, r.by_check(lines)) for r in rows] == [
        ("GSA Advantage (gsaadvantage.gov)", "GSA", "https://gsaadvantage.gov/check", {"l1": 10.0, "l2": 9.0}, False)]


def test_a_check_that_priced_every_item_makes_the_row_mandatory_with_its_own_prices_and_link() -> None:
    lines = _two([_src("UNICOR", "https://unicor.gov/a", 10.0), _src("CDW", "https://cdw.com/a", 1.0)],
                 [_src("UNICOR", "https://unicor.gov/b", 10.0), _src("CDW", "https://cdw.com/b", 1.0)])
    found = [MandatoryFinding("unicor", "UNICOR", "l2", 11.0, "https://unicor.gov/check2"),
             MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://unicor.gov/check1")]
    rows = vendor.build_rows(lines, found)
    assert [(r.source, r.type, r.link, r.unit_prices, r.checked) for r in rows[:1]] == [
        ("UNICOR (unicor.gov)", "Mandatory source", "https://unicor.gov/check2", {"l1": 12.0, "l2": 11.0},
         {"l2": 11.0, "l1": 12.0})]
    assert rows[0].by_check(lines) and vendor.answer_row(rows[0], lines)["price"] == "34.00"
    assert vendor.choose(rows, lines) is rows[0]
    assert sorted(vendor.disagreements(rows)) == [
        ("unicor.gov", Decimal("11.00"), Decimal("10.00")), ("unicor.gov", Decimal("12.00"), Decimal("10.00"))]


def test_a_research_row_on_a_subdomain_is_not_the_mandatory_sources_row() -> None:
    lines = _two([_src("Reseller", "https://resellers.abilityone.gov/a", 6.0), _src("CDW", "https://cdw.com/a", 5.0)],
                 [_src("Reseller", "https://resellers.abilityone.gov/b", 3.0), _src("CDW", "https://cdw.com/b", 2.5)])
    found = [MandatoryFinding("abilityone", "AbilityOne", "l1", 3.0, "https://www.abilityone.gov/item")]
    rows = vendor.build_rows(lines, found)
    assert [(r.source, r.type, r.rule_key, r.link, vendor.answer_row(r, lines)["price"]) for r in rows] == [
        ("resellers.abilityone.gov", "Open market", None, "https://resellers.abilityone.gov/a", "12.00"),
        ("CDW (cdw.com)", "Open market", None, "https://cdw.com/a", "10.00"),
        # What the check found is a row of its own: one item of two, so not a mandatory row and never chosen.
        ("AbilityOne (abilityone.gov)", "Open market", "abilityone", "https://www.abilityone.gov/item", "3.00"),
    ]
    assert vendor.choose(rows, lines) is rows[1]
    assert len({r.key for r in rows}) == 3


def test_a_finding_on_a_subdomain_of_the_sources_site_joins_the_row_the_research_found_there() -> None:
    line = _line(_src("UNICOR", "https://unicor.gov/a", 10.0))
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://shop.unicor.gov/item")]
    rows = vendor.build_rows([line], found)
    assert [(r.source, r.site, r.type, r.link, r.unit_prices) for r in rows] == [
        ("UNICOR (unicor.gov)", "unicor.gov", "Mandatory source", "https://shop.unicor.gov/item", {"l1": 12.0})]


def test_findings_on_a_site_and_its_subdomain_are_one_row() -> None:
    lines = _two([], [])
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://shop.unicor.gov/item"),
             MandatoryFinding("unicor", "UNICOR", "l2", 1.0, "https://unicor.gov/item")]
    for order in (found, found[::-1]):
        rows = vendor.build_rows(lines, order)
        assert [(r.key, r.source, r.type, r.link, vendor.answer_row(r, lines)["price"]) for r in rows] == [
            ("site:unicor.gov", "UNICOR (unicor.gov)", "Mandatory source", order[0].reference, "14.00")]


CDW_BOTH = ([_src("CDW", "https://cdw.com/a", 50.0)], [_src("CDW", "https://cdw.com/b", 5.0)])


def test_findings_of_one_source_on_two_of_its_hosts_are_one_row_whatever_their_order() -> None:
    lines = _two(*CDW_BOTH)
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://store.unicor.gov/item"),
             MandatoryFinding("unicor", "UNICOR", "l2", 1.0, "https://catalog.unicor.gov/item")]
    for order in (found, found[::-1]):
        rows = vendor.build_rows(lines, order)
        # One source, one row: shown by the site both hosts are part of, linked to the first page found.
        assert [(r.key, r.source, r.site, r.type, r.link, vendor.answer_row(r, lines)["price"]) for r in rows] == [
            ("site:cdw.com", "CDW (cdw.com)", "cdw.com", "Open market", "https://cdw.com/a", "60.00"),
            ("site:unicor.gov", "UNICOR (unicor.gov)", "unicor.gov", "Mandatory source", order[0].reference, "14.00")]
        assert rows[1].by_check(lines) and vendor.choose(rows, lines) is rows[1]
        assert [s["url"] for s in vendor.cited_sources(lines, order)][2:] == [f.reference for f in order]
    # On one host only, the row is shown by that host.
    rows = vendor.build_rows(lines, [found[0], MandatoryFinding("unicor", "UNICOR", "l2", 1.0, "https://store.unicor.gov/2")])
    assert [(r.source, r.type) for r in rows[1:]] == [("UNICOR (store.unicor.gov)", "Mandatory source")]


@pytest.mark.parametrize("researched", [("catalog",), ("store",), ("catalog", "store"), ("store", "catalog")])
def test_what_the_research_found_on_the_hosts_of_the_findings_is_that_same_row(researched: tuple[str, ...]) -> None:
    lines = _two([_src("UNICOR", f"https://{researched[0]}.unicor.gov/a", 20.0)],
                 [_src("UNICOR", f"https://{researched[-1]}.unicor.gov/b", 2.0)])
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://store.unicor.gov/item"),
             MandatoryFinding("unicor", "UNICOR", "l2", 1.0, "https://catalog.unicor.gov/item")]
    for order in (found, found[::-1]):
        rows = vendor.build_rows(lines, order)
        assert [(r.key, r.source, r.type, r.unit_prices, vendor.answer_row(r, lines)["price"]) for r in rows] == [
            ("site:unicor.gov", "UNICOR (unicor.gov)", "Mandatory source", {"l1": 12.0, "l2": 1.0}, "14.00")]
        assert sorted(vendor.disagreements(rows)) == [
            ("unicor.gov", Decimal("1.00"), Decimal("2.00")), ("unicor.gov", Decimal("12.00"), Decimal("20.00"))]


def test_a_host_of_the_source_the_check_found_nothing_on_stays_a_row_of_the_research() -> None:
    # The check found the item on one host; what the research found on another is not thereby the check's.
    lines = _two([_src("UNICOR", "https://outlet.unicor.gov/a", 20.0)], [])
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://store.unicor.gov/item")]
    assert [(r.source, r.type, r.rule_key) for r in vendor.build_rows(lines, found)] == [
        ("UNICOR (outlet.unicor.gov)", "Open market", None), ("UNICOR (store.unicor.gov)", "Open market", "unicor")]


def test_a_disagreement_at_a_source_without_a_website_is_checked_at_the_source() -> None:
    line = _line(_doc("Last year", "PO 1234", 10.0), _doc("Last year", "PO 1234", 12.0))
    rows = vendor.build_rows([line], [])
    assert vendor.disagreements(rows) == [("Last year (no website)", Decimal("10.00"), Decimal("12.00"))]
    # There is no site to check it on.
    assert vendor.disagreement_note(vendor.disagreements(rows)) == (
        "More than one price was found for the same item at Last year (no website) ($10.00 and $12.00 per unit); "
        "the price listed first is used. Check the price at the source.")
    site = ("shop.example", Decimal("1.00"), Decimal("2.00"))
    both = [*vendor.disagreements(rows), site]
    assert vendor.disagreement_note(both).endswith("the price listed first is used for each. "
                                                   "Check these prices at the sources.")
    assert vendor.disagreement_note(both, named=False) == (
        "More than one price was found for the same item at 2 sources; one of them is used for each. "
        "Check these prices at the sources.")
    twice = vendor.disagreements(rows) * 2
    assert vendor.disagreement_note(twice).endswith("for each. Check these prices at the source.")
    # Sites only: as before.
    assert vendor.disagreement_note([site, site]).endswith("for each. Check these prices on the site.")
    assert vendor.disagreement_note([site]).endswith("Check the price on the site.")


def test_a_second_research_price_is_still_noted_when_the_check_priced_the_item() -> None:
    line = _line(_src("UNICOR", "https://unicor.gov/a", 10.0), _src("UNICOR", "https://www.unicor.gov/b", 11.0))
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://unicor.gov/check"),
             MandatoryFinding("unicor", "UNICOR", "l1", 13.0, "https://unicor.gov/check-again")]
    rows = vendor.build_rows([line], found)
    assert rows[0].unit_prices == {"l1": 12.0} and rows[0].link == "https://unicor.gov/check"
    # The price used is listed first in every pair.
    assert vendor.disagreements(rows) == [
        ("unicor.gov", Decimal("12.00"), Decimal("10.00")), ("unicor.gov", Decimal("12.00"), Decimal("11.00")),
        ("unicor.gov", Decimal("12.00"), Decimal("13.00"))]


def test_a_row_called_mandatory_without_the_checks_own_prices_does_not_come_first() -> None:
    line = _line(_src("A", "https://a.example/", 5.0))
    rows = [vendor.PriceRow("site:b.example", "b.example", vendor.MANDATORY, "https://b.example/", {"l1": 6.0},
                            rule_key="unicor"),
            vendor.PriceRow("site:a.example", "a.example", vendor.OPEN_MARKET, "https://a.example/", {"l1": 5.0})]
    assert vendor.choose(rows, [line]) is rows[1]
    rows[0].checked = {"l1": 6.0}
    assert vendor.choose(rows, [line]) is rows[0]


# --- a page is "another price" only when its price is not the one used ----------------------------

OTHER = vendor.NOT_USED


def test_a_page_whose_price_equals_the_one_the_check_found_is_not_cited_as_another_price() -> None:
    # The research kept $10.00 and noted $12.00 as the other; the check then found $12.00, which is the one used.
    lines = [_line(_src("UNICOR", "https://unicor.gov/a", 10.0), _src("UNICOR", "https://unicor.gov/a2", 12.0),
                   _src("UNICOR", "https://unicor.gov/a3", 13.0))]
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://www.unicor.gov/check")]
    assert vendor.cited_sources(lines, found) == [
        {"title": OTHER + "UNICOR (unicor.gov)", "url": "https://unicor.gov/a"},
        {"title": "UNICOR (unicor.gov)", "url": "https://unicor.gov/a2"},
        {"title": OTHER + "UNICOR (unicor.gov)", "url": "https://unicor.gov/a3"},
        {"title": "UNICOR (unicor.gov)", "url": "https://www.unicor.gov/check"},
    ]
    [row] = vendor.build_rows(lines, found)
    assert row.unit_prices == {"l1": 12.0} and row.other_pages == ["https://unicor.gov/a3", "https://unicor.gov/a"]
    assert row.conflicts == [("l1", Decimal("12.00"), Decimal("10.00")), ("l1", Decimal("12.00"), Decimal("13.00"))]


def test_a_page_with_the_price_used_for_one_item_is_still_another_price_for_the_item_it_was_noted_for() -> None:
    # $12.00 is the other price for the printer; that the check found $12.00 for the rolls does not make it used.
    lines = _two([_src("UNICOR", "https://unicor.gov/a", 10.0), _src("UNICOR", "https://unicor.gov/a2", 12.0)], [])
    found = [MandatoryFinding("unicor", "UNICOR", "l2", 12.0, "https://www.unicor.gov/check")]
    assert vendor.cited_sources(lines, found)[1] == {"title": OTHER + "UNICOR (unicor.gov)",
                                                      "url": "https://unicor.gov/a2"}


def _on_two_hosts(first: list[PriceSource]) -> tuple[list[EstimateLine], list[MandatoryFinding]]:
    """Research prices for the printer on two hosts of UNICOR, which the check's findings for the rolls make one row."""
    found = [MandatoryFinding("unicor", "UNICOR", "l2", 5.0, "https://store.unicor.gov/rolls"),
             MandatoryFinding("unicor", "UNICOR", "l2", 5.0, "https://catalog.unicor.gov/rolls")]
    return _two(first, []), found


def test_a_folded_row_brings_the_prices_that_disagreed_in_it_and_their_pages() -> None:
    lines, found = _on_two_hosts([_src("UNICOR", "https://store.unicor.gov/a", 10.0),
                                  _src("UNICOR", "https://catalog.unicor.gov/a", 10.0),
                                  _src("UNICOR", "https://catalog.unicor.gov/a-dearer", 11.0)])
    # Without a finding they are two rows, and the second holds the two prices that disagree.
    assert [row.conflicts for row in vendor.build_rows(lines, [])] == [
        [], [("l1", Decimal("10.00"), Decimal("11.00"))]]
    [row] = vendor.build_rows(lines, found)
    assert (row.site, row.unit_prices) == ("unicor.gov", {"l1": 10.0, "l2": 5.0})
    assert row.conflicts == [("l1", Decimal("10.00"), Decimal("11.00"))]
    assert row.other_pages == ["https://catalog.unicor.gov/a-dearer"]
    assert vendor.disagreements([row]) == [("unicor.gov", Decimal("10.00"), Decimal("11.00"))]
    cited = {source["url"]: source["title"] for source in vendor.cited_sources(lines, found)}
    # A page of the research is titled by the host it is on.
    assert cited["https://catalog.unicor.gov/a-dearer"] == OTHER + "UNICOR (catalog.unicor.gov)"
    assert cited["https://catalog.unicor.gov/a"] == "UNICOR (catalog.unicor.gov)"
    assert cited["https://store.unicor.gov/a"] == "UNICOR (store.unicor.gov)"


def test_what_a_folded_row_noted_is_said_against_the_price_the_row_it_joins_uses() -> None:
    # The second host kept $12.00 and noted $10.00; joined to a row that uses $10.00, $12.00 is the other price.
    lines, found = _on_two_hosts([_src("UNICOR", "https://store.unicor.gov/a", 10.0),
                                  _src("UNICOR", "https://catalog.unicor.gov/a", 12.0),
                                  _src("UNICOR", "https://catalog.unicor.gov/a-same", 10.0),
                                  _src("UNICOR", "https://catalog.unicor.gov/a-dearer", 13.0)])
    [row] = vendor.build_rows(lines, found)
    assert row.unit_prices["l1"] == 10.0
    # The price used is always the one listed first, and is never listed as the other.
    assert row.conflicts == [("l1", Decimal("10.00"), Decimal("12.00")), ("l1", Decimal("10.00"), Decimal("13.00"))]
    assert row.other_pages == ["https://catalog.unicor.gov/a", "https://catalog.unicor.gov/a-dearer"]
    cited = {source["url"]: source["title"] for source in vendor.cited_sources(lines, found)}
    assert cited["https://catalog.unicor.gov/a-same"] == "UNICOR (catalog.unicor.gov)"
    assert cited["https://catalog.unicor.gov/a"] == OTHER + "UNICOR (catalog.unicor.gov)"
    assert cited["https://catalog.unicor.gov/a-dearer"] == OTHER + "UNICOR (catalog.unicor.gov)"
    note = vendor.disagreement_note(vendor.disagreements([row]))
    assert "$10.00 and $12.00 per unit; $10.00 and $13.00 per unit" in note and "$12.00 and $10.00" not in note


# Each site as it is written here, not as the lists hold it: a site dropped from a list, or an ending
# mistyped in one, is seen here and nowhere else.
@pytest.mark.parametrize(("site", "name"), [
    ("amazon.com", "Amazon Marketplace"), ("paypal.com", "PayPal"), ("squareup.com", "Square"),
    ("square.site", "Square"), ("groupon.com", "Groupon"), ("ebay.com", "eBay"), ("walmart.com", "Walmart"),
    ("etsy.com", "Etsy"), ("newegg.com", "Newegg"), ("aliexpress.com", "AliExpress"), ("alibaba.com", "Alibaba"),
    ("temu.com", "Temu"), ("aliexpress.us", "AliExpress"), ("walmart.ca", "Walmart"), ("walmart.com.mx", "Walmart"),
    ("newegg.ca", "Newegg"),
    ("bestbuy.com", "Best Buy"), ("target.com", "Target"), ("rakuten.com", "Rakuten"), ("mercari.com", "Mercari"),
    ("tiktok.com", "TikTok Shop"), ("facebook.com", "Facebook Marketplace"), ("stripe.com", "Stripe"),
    ("shopify.com", "Shopify"), ("shop.app", "Shop (Shopify)"), ("wish.com", "Wish"), ("dhgate.com", "DHgate"),
    ("backmarket.com", "Back Market"), ("reverb.com", "Reverb"),
    ("amazon.ca", "Amazon Marketplace"), ("amazon.com.mx", "Amazon Marketplace"), ("amazon.co.uk", "Amazon Marketplace"),
    ("amazon.de", "Amazon Marketplace"), ("amazon.co.jp", "Amazon Marketplace"), ("amazon.com.au", "Amazon Marketplace"),
    ("amazon.in", "Amazon Marketplace"), ("amazon.com.br", "Amazon Marketplace"), ("amazon.sg", "Amazon Marketplace"),
    ("ebay.co.uk", "eBay"), ("ebay.de", "eBay"), ("ebay.ca", "eBay"), ("ebay.com.au", "eBay"), ("ebay.ph", "eBay"),
    ("ebay.com.hk", "eBay"), ("ebay.com.my", "eBay"), ("ebay.com.tw", "eBay"), ("ebay.vn", "eBay"),
    ("ebay.co.th", "eBay"),
])
def test_each_third_party_site_is_one_by_its_own_address_with_www_and_at_a_subdomain(site: str, name: str) -> None:
    for link in (f"https://{site}/item/1", f"https://www.{site}/", f"http://shop.{site}/acme?x=1"):
        assert vendor.third_party(link) == name, link
    assert vendor.third_party(f"https://not{site}/") is None
    assert vendor.third_party(f"https://{site}.example/") is None


def test_the_third_party_sites_are_the_ones_listed_and_no_ending_is_shared_by_mistake() -> None:
    assert set(vendor.THIRD_PARTY_SITES) == {
        "amazon.com", "paypal.com", "squareup.com", "square.site", "groupon.com", "ebay.com", "walmart.com",
        "etsy.com", "newegg.com", "aliexpress.com", "alibaba.com", "temu.com", "aliexpress.us", "walmart.ca",
        "walmart.com.mx", "newegg.ca",
        "bestbuy.com", "target.com", "rakuten.com", "mercari.com", "tiktok.com", "facebook.com", "stripe.com",
        "shopify.com", "shop.app", "wish.com", "dhgate.com", "backmarket.com", "reverb.com"}
    assert set(vendor.THIRD_PARTY_COUNTRY_SITES) == {"amazon", "ebay"}
    amazon, ebay = (vendor.THIRD_PARTY_COUNTRY_SITES[label][1] for label in ("amazon", "ebay"))
    assert amazon == {"ca", "com.mx", "com.br", "co.uk", "de", "fr", "it", "es", "nl", "se", "pl", "com.be", "com.tr",
                      "ie", "ae", "sa", "eg", "in", "co.jp", "com.au", "sg", "cn", "co.za"}
    assert ebay == {"co.uk", "de", "fr", "it", "es", "ca", "com.au", "at", "ch", "ie", "nl", "pl", "be", "com.hk",
                    "com.sg", "com.my", "ph", "com.tw", "vn", "co.th"}
    # An ending of one is not an ending of the other for being on a list: eBay has no "ebay.co.jp" here.
    assert vendor.third_party("https://ebay.co.jp/") is None and vendor.third_party("https://amazon.ph/") is None
    assert vendor.third_party("https://amazon.vn/") is None and vendor.third_party("https://walmart.de/") is None


def test_a_site_on_both_lists_and_shopify_s_sites_are_each_handled_one_way() -> None:
    """A third-party site is said first wherever both are asked, so a site on both lists is a third-party site.

    Only square.site is on both. Shopify's own address and its Shop app are
    third-party sites and not shared platforms; a shop at myshopify.com is
    on a shared platform and is not called Shopify's.
    """
    assert set(vendor.THIRD_PARTY_SITES) & vendor.SHARED_SITES == {"square.site"}
    for link, name in (("https://shop.app/m/acme", "Shop (Shopify)"), ("https://www.shopify.com/", "Shopify"),
                       ("https://acme.shopify.com/", "Shopify")):
        assert vendor.third_party(link) == name and vendor.shared_platform(link) is None, link
    shop = "https://acme.myshopify.com/products/1"
    assert vendor.third_party(shop) is None and vendor.shared_platform(shop) == "myshopify.com"
    assert vendor.third_party("https://myshopify.com/") is None
    # An address that only ends like one of the new sites is not one.
    for link in ("https://workshop.app/", "https://notstripe.com/", "https://target.com.example/",
                 "https://web.app/", "https://acme.web.app/"):
        assert vendor.third_party(link) is None, link


# --- prices of products the research chose to fit a description -------------

def _fitted(name: str, url: str, price: float, product: str) -> PriceSource:
    source = _src(name, url, price)
    source.priced_product = product
    return source


HAMMOCK = EstimateLine(id="l1", description="Hot tub hammock", sources=[
    _fitted("Cleartub", "https://cleartub.com/p/1", 478.0, "Zero Gravity Spa Hammock, SWIM Series"),
    _src("eBay", "https://ebay.com/itm/1", 299.0)])


def test_a_row_knows_which_of_its_prices_are_of_a_chosen_product() -> None:
    rows = vendor.build_rows([HAMMOCK], [])
    # Kept plain, as a name is: it goes into a sentence.
    assert [(r.source, r.products, r.fitted([HAMMOCK])) for r in rows] == [
        ("Cleartub (cleartub.com)", {"l1": "Zero Gravity Spa Hammock SWIM Series"}, 1),
        ("eBay (ebay.com)", {}, 0)]
    # The row sent to the workflow app is as it was: it refuses a column it does not know.
    assert vendor.answer_row(rows[0], [HAMMOCK]) == {
        "source": "Cleartub (cleartub.com)", "type": "Open market", "price": "478.00",
        "link": "https://cleartub.com/p/1", "chosen": ""}


def test_the_note_names_the_source_and_the_product() -> None:
    rows = vendor.build_rows([HAMMOCK], [])
    assert vendor.fitted_note(rows, [HAMMOCK]) == (
        "The price research priced products chosen to fit the description, which gives no manufacturer or part "
        'number: Cleartub (cleartub.com): "Zero Gravity Spa Hammock SWIM Series". '
        "Check that each is the item wanted before using its price.")
    assert vendor.fitted_note(rows, [HAMMOCK], named=False) == (
        "The price research priced products chosen to fit the description, which gives no manufacturer or part "
        "number: 1 of the prices found. Check that each is the item wanted before using its price.")


def test_the_note_says_which_item_when_there_are_several() -> None:
    cable = EstimateLine(id="l2", description="USB-C cable", sources=[
        _fitted("Cleartub", "https://cleartub.com/p/2", 9.0, "Braided USB-C Cable 6 ft")])
    lines = [PRINTER, cable]
    note = vendor.fitted_note(vendor.build_rows(lines, []), lines)
    assert note is not None and 'item 2, Cleartub (cleartub.com): "Braided USB-C Cable 6 ft"' in note
    assert "item 1" not in note


def test_no_note_when_every_price_is_the_items_own() -> None:
    assert vendor.fitted_note(vendor.build_rows([PRINTER, ROLLS], []), [PRINTER, ROLLS]) is None


def test_the_first_price_kept_for_an_item_decides_whether_the_row_is_of_a_chosen_product() -> None:
    row = vendor.PriceRow("site:cleartub.com", "Cleartub (cleartub.com)", vendor.OPEN_MARKET, "https://cleartub.com/")
    row.add("l1", 478.0, "https://cleartub.com/p/1")
    row.add("l1", 500.0, "https://cleartub.com/p/2", "Another Hammock")
    assert row.products == {}
    other = vendor.PriceRow("site:shop.cleartub.com", "", vendor.OPEN_MARKET, "https://shop.cleartub.com/")
    other.add("l2", 9.0, "https://shop.cleartub.com/c", "Braided Cable")
    row.take(other)
    assert row.products == {"l2": "Braided Cable"}


def test_a_price_of_the_mandatory_source_check_is_not_of_a_chosen_product() -> None:
    line = EstimateLine(id="l1", description="Label printer", sources=[
        _fitted("AbilityOne", "https://abilityone.gov/p/9", 400.0, "Some Label Printer")])
    [row] = vendor.build_rows([line], [ABILITYONE])
    assert (row.unit_prices, row.products, row.fitted([line])) == ({"l1": 395.0}, {}, 0)
    assert vendor.fitted_note([row], [line]) is None


# --- prices too far apart to be for the same thing -----------------------------------------------

def test_no_vendor_is_suggested_for_being_the_lowest_of_prices_that_are_far_apart() -> None:
    # What the research gave for 450 Slack licences: two articles' price and a university's.
    line = _line(_src("A", "https://a.example.com/", 540.0), _src("B", "https://b.example.com/", 72.0), quantity=450)
    rows = vendor.build_rows([line], [])
    assert vendor.apart(rows, [line]) == (Decimal("32400.00"), Decimal("243000.00"))
    assert vendor.choose(rows, [line]) is None and not any(row.chosen for row in rows)
    assert vendor.apart_note(rows, [line]) == (
        "No vendor is suggested: the sources with a website that priced the item are far apart, from $32400.00 to "
        "$243000.00, so they may not be pricing the same thing (another product, quantity or term). Check each "
        "source before choosing one.")


def test_prices_are_far_apart_past_one_and_a_half_times_the_lowest() -> None:
    line = _line(_src("A", "https://a.example.com/", 10.0), _src("B", "https://b.example.com/", 15.0))
    rows = vendor.build_rows([line], [])
    assert vendor.apart(rows, [line]) is None and vendor.apart_note(rows, [line]) is None
    assert vendor.choose(rows, [line]).source == "a.example.com"
    line.sources[1].unit_price = 15.01
    rows = vendor.build_rows([line], [])
    assert vendor.apart(rows, [line]) == (Decimal("10.00"), Decimal("15.01"))
    assert vendor.choose(rows, [line]) is None


def test_only_sources_a_vendor_is_suggested_from_are_weighed() -> None:
    # A source with no website, and one that priced one item of two, are no part of the comparison.
    lines = _two([_src("A", "https://a.example.com/1", 10.0), _src("P", "https://p.example.com/", 1.0),
                  _doc("Last year", "PO 1", 900.0)],
                 [_src("A", "https://a.example.com/2", 10.0)])
    rows = vendor.build_rows(lines, [])
    assert vendor.apart(rows, lines) is None
    assert vendor.choose(rows, lines).source == "a.example.com"


def test_a_gsa_source_and_a_mandatory_one_are_suggested_whatever_others_ask() -> None:
    line = _line(_src("Blog", "https://blog-shop.example.com/", 540.0),
                 _src("GSA Advantage", "https://gsaadvantage.gov/p/1", 118.97, SourceType.GSA_ADVANTAGE))
    rows = vendor.build_rows([line], [])
    assert vendor.apart(rows, [line]) is not None
    assert vendor.choose(rows, [line]).source == "GSA Advantage (gsaadvantage.gov)"
    # Suggested for what it is: no note says that no vendor is.
    assert vendor.apart_note(rows, [line]) is None
    line = _line(_src("CDW", "https://cdw.com/a", 2.0))
    rows = vendor.build_rows([line], [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://www.unicor.gov/x")])
    assert vendor.choose(rows, [line]).source == "UNICOR (unicor.gov)"


# --- the requestor's estimate ---------------------------------------------------------------------

def test_a_source_far_from_the_requestors_estimate_is_named() -> None:
    line = _line(_src("A", "https://a.example.com/", 540.0), _src("B", "https://b.example.com/", 72.0),
                 _src("C", "https://c.example.com/", 130.0), quantity=450)
    rows = vendor.build_rows([line], [])
    assert vendor.estimate_note(rows, [line], Decimal("63000.00")) == (
        "The requestor's estimate for the purchase is $63000.00. The prices at 2 sources are far from it: "
        "a.example.com ($243000.00); b.example.com ($32400.00). "
        "Check that each is for the same item, quantity and term before using it.")
    assert vendor.estimate_note(rows, [line], Decimal("63000.00"), named=False) == (
        "The requestor's estimate for the purchase is $63000.00. The prices at 2 sources are far from it. "
        "Check that each is for the same item, quantity and term before using it.")
    assert vendor.estimate_note(rows[2:], [line], Decimal("63000.00")) is None
    assert vendor.estimate_note(rows[:1], [line], Decimal("63000.00")) == (
        "The requestor's estimate for the purchase is $63000.00. The price at one source is far from it: "
        "a.example.com ($243000.00). Check that it is for the same item, quantity and term before using it.")


@pytest.mark.parametrize("estimate", ["0", "0.00", "-5", "NaN", "Infinity"])
def test_with_no_estimate_nothing_is_compared(estimate: str) -> None:
    line = _line(_src("A", "https://a.example.com/", 540.0))
    assert vendor.estimate_note(vendor.build_rows([line], []), [line], Decimal(estimate)) is None


def test_a_source_that_priced_only_some_items_is_not_compared_with_the_estimate() -> None:
    lines = _two([_src("A", "https://a.example.com/1", 900.0)], [])
    assert vendor.estimate_note(vendor.build_rows(lines, []), lines, Decimal("10.00")) is None


# --- the page beside an item's unit price ---------------------------------------------------------

def test_an_items_link_is_the_page_whose_price_is_nearest_its_unit_price() -> None:
    line = _line(_src("Low", "https://low.example.com/p", 72.0), _src("Mid", "https://mid.example.com/p", 119.0),
                 _src("High", "https://high.example.com/p", 540.0))
    # The unit price is the middle one, and so is the page: not the cheapest source's.
    assert vendor.item_answer(line)["unit_price"] == "119.00"
    assert vendor.item_answer(line)["link"] == "https://mid.example.com/p"
    # A price a person set stands beside the page that is closest to it; the first on a tie.
    line.manual_unit_price, line.manual_note = 500.0, "Quoted."
    assert vendor.item_answer(line)["link"] == "https://high.example.com/p"
    line.sources = [_src("A", "https://a.example.com/p", 10.0), _src("B", "https://b.example.com/p", 12.0)]
    line.manual_unit_price = 11.0
    assert vendor.item_answer(line)["link"] == "https://a.example.com/p"
    # A source with no page gives no link, even when its price is the one shown.
    line.sources.append(_doc("GSA Advantage contract", "GSA Advantage, contract 47QTCA19D00MM", 11.0))
    assert vendor.item_answer(line)["link"] == ""
