"""Step 6: the statement, every sentence of it written by code from the evidence. No model."""
from decimal import Decimal

import pytest

from app.llm.base import SearchResult
from app.models.estimate import EstimateLine, PriceSource, SourceType
from app.preparation import mandatory, reasonable, vendor
from app.preparation.common import NO_ANSWER, OK, SKIPPED
from app.preparation.mandatory import MandatoryFinding
from app.preparation.reading import Reading
from app.preparation.vendor import GSA, MANDATORY, OPEN_MARKET, PriceRow

LINES = [EstimateLine(id="l1", description="Thermal label printer")]
TWO = LINES + [EstimateLine(id="l2", description="Label rolls", quantity=12)]
# As step 4 writes them: tied to its wording, so a change there is seen here.
SENTENCES = [mandatory.outcome_sentence("AbilityOne", 1, 1), mandatory.outcome_sentence("UNICOR", 1, 0)]
GSA_ROW = "GSA Advantage (gsaadvantage.gov)"
CDW_ROW = "CDW-G (cdwg.com)"
ABILITYONE_ROW = "AbilityOne (abilityone.gov)"


def _rows(chosen: str | None = ABILITYONE_ROW) -> list[PriceRow]:
    rows = [
        PriceRow("site:gsaadvantage.gov", GSA_ROW, GSA, "https://gsaadvantage.gov/", {"l1": 389.0}),
        PriceRow("site:cdwg.com", CDW_ROW, OPEN_MARKET, "https://cdwg.com/", {"l1": 412.5}),
        PriceRow("site:abilityone.gov", ABILITYONE_ROW, MANDATORY, "https://abilityone.gov/", {"l1": 395.0},
                 rule_key="abilityone", checked={"l1": 395.0}),
    ]
    for row in rows:
        row.chosen = row.source == chosen
    return rows


def _src(name: str, url: str, price: float, kind: SourceType = SourceType.COMMERCIAL_CATALOG) -> PriceSource:
    return PriceSource(id=name[:12], found_by="agent", source_type=kind, name=name,
                       reference=url, unit_price=price, as_of_date="2026-12-07")


def _doc(name: str, reference: str, price: float) -> PriceSource:
    """A source a person entered: a prior purchase, with no website."""
    return PriceSource(id=name[:12], found_by="user", source_type=SourceType.PRIOR_PURCHASE, name=name,
                       reference=reference, unit_price=price, as_of_date="2026-12-07")


def _written(lines: list[EstimateLine], findings: list[MandatoryFinding] | None = None,
             sentences: list[str] | None = None, answered: dict[str, int] | None = None,
             unclear: dict[str, int] | None = None) -> str | None:
    """The statement for an estimate, by the way the runner gets it: rows, the choice, the evidence."""
    rows = vendor.build_rows(lines, findings or [])
    vendor.choose(rows, lines)
    return reasonable.write(reasonable.evidence_from(rows, lines, sentences or [], answered, unclear))


def _two_items(first: list[PriceSource], second: list[PriceSource]) -> list[EstimateLine]:
    return [EstimateLine(id="l1", description="Thermal label printer", sources=first),
            EstimateLine(id="l2", description="Label rolls", quantity=12, sources=second)]


def test_evidence_holds_what_each_source_priced() -> None:
    rows = _rows()
    rows.append(PriceRow("reference:PO 1", "Last year (no website)", "Prior purchase", "", {"l2": 1.0}))
    evidence = reasonable.evidence_from(rows, TWO, SENTENCES)
    assert [(r.source, r.type, str(r.price), r.site, r.chosen, r.items_priced, r.complete, r.rule_key,
             r.check_priced) for r in evidence.rows] == [
        (GSA_ROW, "GSA", "389.00", "gsaadvantage.gov", False, 1, False, None, 0),
        (CDW_ROW, "Open market", "412.50", "cdwg.com", False, 1, False, None, 0),
        # Marked as chosen by hand, but it priced one item of two: the mark is not evidence.
        (ABILITYONE_ROW, "Mandatory source", "395.00", "abilityone.gov", False, 1, False, "abilityone", 1),
        ("Last year (no website)", "Prior purchase", "12.00", "", False, 1, False, None, 0),
    ]
    assert evidence.items == 2
    assert evidence.mandatory_sentences == tuple(SENTENCES)


def test_three_sources_and_a_mandatory_one_suggested() -> None:
    evidence = reasonable.evidence_from(_rows(), LINES, SENTENCES)
    assert reasonable.write(evidence) == (
        "3 sources with a website priced the item, from $389.00 to $412.50. "
        "AbilityOne (abilityone.gov) at $395.00 is suggested because it is a mandatory source. "
        + " ".join(SENTENCES))


def test_one_source_only() -> None:
    evidence = reasonable.evidence_from(_rows(GSA_ROW)[:1], LINES, [])
    assert reasonable.write(evidence) == (
        "One source with a website priced the item: GSA Advantage (gsaadvantage.gov), $389.00. "
        "GSA Advantage (gsaadvantage.gov) is suggested because it is the only source with a website that priced the item, "
        "and it is a GSA source.")
    evidence = reasonable.evidence_from(_rows(CDW_ROW)[1:2], LINES, [])
    assert reasonable.write(evidence) == (
        "One source with a website priced the item: CDW-G (cdwg.com), $412.50. "
        "CDW-G (cdwg.com) is suggested because it is the only source with a website that priced the item.")


def test_the_lowest_of_several_open_market_prices() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("B", "https://b.example.com/", 12.0), _src("A", "https://a.example.com/", 10.0)])
    assert _written([line]) == (
        "2 sources with a website priced the item, from $10.00 to $12.00. a.example.com at $10.00 is suggested because "
        "it is the lowest price among the sources with a website that priced the item.")


def test_a_gsa_source_before_a_cheaper_one() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("Cheap", "https://cheap.example.com/", 300.0),
        _src("GSA Advantage", "https://gsaadvantage.gov/", 389.0, SourceType.GSA_ADVANTAGE)])
    assert _written([line]) == (
        "2 sources with a website priced the item, from $300.00 to $389.00. "
        "GSA Advantage (gsaadvantage.gov) at $389.00 is suggested because it is a GSA source.")


def test_sources_at_one_price() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("A", "https://a.example.com/", 10.0), _src("B", "https://b.example.com/", 10.0)])
    assert _written([line]) == (
        "2 sources with a website priced the item, each at $10.00. a.example.com at $10.00 is suggested because "
        "no source with a website that priced the item was lower; it was listed first.")
    # The same when a dearer source stands beside the two.
    line.sources.insert(0, _src("C", "https://c.example.com/", 14.0))
    assert _written([line]) == (
        "3 sources with a website priced the item, from $10.00 to $14.00. a.example.com at $10.00 is suggested "
        "because no source with a website that priced the item was lower; it was listed first.")
    # Marked by hand and not the first of the two: no reason is given.
    rows = vendor.build_rows([line], [])
    rows[2].chosen = True
    assert reasonable.write(reasonable.evidence_from(rows, [line], [])).endswith(
        "from $10.00 to $14.00. b.example.com at $10.00 is suggested.")


def test_one_complete_source_and_one_partial() -> None:
    lines = _two_items(
        [_src("GSA Advantage", "https://gsaadvantage.gov/", 389.0, SourceType.GSA_ADVANTAGE),
         _src("CDW-G", "https://cdwg.com/", 412.5)],
        [_src("CDW-G", "https://www.cdwg.com/item/2", 2.5)])
    # Nothing was compared: the statement does not say "lowest", and says what was left out.
    assert _written(lines) == (
        "One source with a website priced every item: CDW-G (cdwg.com), $442.50. "
        "One other source priced only some of the items and was not compared. "
        "CDW-G (cdwg.com) is suggested because it is the only source with a website that priced every item.")


def test_partial_sources_are_not_counted_among_the_complete_ones() -> None:
    lines = _two_items(
        [_src("CDW-G", "https://cdwg.com/", 412.5), _src("Uline", "https://uline.com/", 400.0),
         _src("Cheap", "https://cheap.example.com/", 1.0)],
        [_src("CDW-G", "https://cdwg.com/2", 2.5), _src("Uline", "https://uline.com/2", 3.0),
         _src("Shop", "https://shop.example.com/", 0.5)])
    assert _written(lines) == (
        "2 sources with a website priced every item, from $436.00 to $442.50. "
        "2 other sources priced only some of the items and were not compared. "
        "Uline (uline.com) at $436.00 is suggested because it is the lowest price among the sources "
        "with a website that priced every item.")


def test_partial_sources_only() -> None:
    lines = _two_items(
        [_src("GSA Advantage", "https://gsaadvantage.gov/", 389.0, SourceType.GSA_ADVANTAGE)],
        [_src("Uline", "https://uline.com/rolls", 2.5)])
    # Each amount is for a different item: no count of "prices", no range, no vendor.
    assert _written(lines) == (
        "No single source with a website priced every item, so no vendor is suggested. No price for the whole "
        "purchase was found. Prices were found for part of it: GSA Advantage (gsaadvantage.gov), $389.00 for 1 of the "
        "2 items; Uline (uline.com), $30.00 for 1 of the 2 items. These amounts may cover different items "
        "and were not compared with one another.")
    assert _written(_two_items([_src("Uline", "https://uline.com/", 30.0)], [])) == (
        "No single source with a website priced every item, so no vendor is suggested. No price for the whole "
        "purchase was found. A price was found for part of it: Uline (uline.com), $30.00 for 1 of the 2 items.")


def test_a_price_for_the_whole_purchase_from_a_source_with_no_website_is_not_said_to_be_missing() -> None:
    quote = [_doc("Quote", "Quote 77", 10.0)], [_doc("Quote", "Quote 77", 2.5)]
    lines = _two_items([*quote[0]], [*quote[1], _src("Uline", "https://uline.com/rolls", 2.5)])
    text = _written(lines)
    assert text == (
        "No single source with a website priced every item, so no vendor is suggested. "
        "A price for the whole purchase, $40.00, came only from a source with no website; check it. "
        "A price was found for part of it: Uline (uline.com), $30.00 for 1 of the 2 items. "
        "One price came from a source with no website and was not compared: Quote (no website), $40.00.")
    assert "no price for the whole purchase" not in text.lower()
    # A source with no website that priced only some of the items gave no price for the whole purchase.
    lines = _two_items([*quote[0]], [_src("Uline", "https://uline.com/rolls", 2.5)])
    assert _written(lines) == (
        "No single source with a website priced every item, so no vendor is suggested. No price for the whole "
        "purchase was found. A price was found for part of it: Uline (uline.com), $30.00 for 1 of the 2 items. "
        "One price came from a source with no website and was not compared: Quote (no website), $10.00 for 1 "
        "of the 2 items.")
    # Two of them: both are said, and neither as the lowest.
    lines = _two_items([*quote[0], _doc("Last year", "PO 1", 12.0)],
                       [*quote[1], _doc("Last year", "PO 1", 2.5), _src("Uline", "https://uline.com/rolls", 2.5)])
    assert ("so no vendor is suggested. Prices for the whole purchase, from $40.00 to $42.00, came only from "
            "sources with no website; check them. A price was found") in _written(lines)
    lines[0].sources[1].unit_price = 10.0
    assert ("Prices for the whole purchase, each $40.00, came only from sources with no website; check them."
            in _written(lines))


def test_many_partial_sources_are_named_up_to_five() -> None:
    lines = _two_items([_src("s", f"https://s{n}.example.com/", 5.0) for n in range(7)], [])
    text = _written(lines)
    assert "s4.example.com, $5.00 for 1 of the 2 items; and 2 more. These amounts" in text
    assert "s5.example.com" not in text


def test_no_priced_row_is_no_statement() -> None:
    assert reasonable.write(reasonable.evidence_from([], LINES, SENTENCES)) is None
    assert _written([EstimateLine(id="l1", description="Desk")], sentences=SENTENCES) is None


def test_complete_sources_and_none_marked_says_none_is_suggested() -> None:
    evidence = reasonable.evidence_from(_rows(None)[:2], LINES, [])
    assert reasonable.write(evidence) == (
        "2 sources with a website priced the item, from $389.00 to $412.50. No vendor is suggested.")


def test_a_reason_is_given_only_when_the_evidence_bears_it() -> None:
    # Marked by hand, and not the lowest: the statement does not say it is.
    evidence = reasonable.evidence_from(_rows(CDW_ROW)[:2], LINES, [])
    assert reasonable.write(evidence) == (
        "2 sources with a website priced the item, from $389.00 to $412.50. CDW-G (cdwg.com) at $412.50 is suggested.")


def test_a_price_found_in_the_gsa_os4_check_is_not_said_to_be_gsa_os4() -> None:
    line = EstimateLine(id="l1", description="Paper", sources=[_src("Shop", "https://shop.example.com/", 9.0)])
    finding = MandatoryFinding("gsa_os4", "GSA Advantage", "l1", 12.0, "https://www.gsaadvantage.gov/item")
    sentence = mandatory.outcome_sentence("GSA Advantage", 1, 1)
    assert _written([line], [finding], [sentence]) == (
        "2 sources with a website priced the item, from $9.00 to $12.00. GSA Advantage (gsaadvantage.gov) at $12.00 is "
        "suggested because its price was found on GSA Advantage when the mandatory source GSA OS4 was checked; "
        "whether the listing is sold under GSA OS4 was not checked. "
        "GSA Advantage lists the item with a price (checked by web search).")


def test_one_site_found_twice_is_one_source_and_the_two_prices_are_said() -> None:
    line = EstimateLine(id="l1", description="Paper", sources=[
        _src("GSA Advantage", "https://gsaadvantage.gov/a", 10.0, SourceType.GSA_ADVANTAGE)])
    finding = MandatoryFinding("gsa_os4", "GSA Advantage", "l1", 12.0, "https://www.gsaadvantage.gov/b")
    assert _written([line], [finding]) == (
        "One source with a website priced the item: GSA Advantage (gsaadvantage.gov), $12.00. "
        "GSA Advantage (gsaadvantage.gov) is suggested because it is the only source with a website that priced the item, and "
        "its price was found on GSA Advantage when the mandatory source GSA OS4 was checked; "
        "whether the listing is sold under GSA OS4 was not checked. "
        "More than one price was found for the same item at gsaadvantage.gov ($12.00 and $10.00 per unit); "
        "the price listed first is used. Check the price on the site.")


def test_a_source_without_a_website_is_said_apart_and_not_compared() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _doc("Last year", "PO 1234", 10.0), _src("Shop", "https://shop.example/", 50.0)])
    assert _written([line]) == (
        "One source with a website priced the item: Shop (shop.example), $50.00. "
        "One price came from a source with no website and was not compared: Last year (no website), $10.00. "
        "Shop (shop.example) is suggested because it is the only source with a website that priced the item. "
        "A lower price, $10.00, came from a source with no website; check it.")
    alone = EstimateLine(id="l1", description="x", sources=[
        _doc("Last year", "PO 1234", 10.0), _doc("The year before", "PO 0987", 12.0)])
    assert _written([alone]) == (
        "No source with a website gave a price, so no vendor is suggested. "
        "2 prices came from sources with no website and were not compared: Last year (no website), $10.00; "
        "The year before (no website), $12.00.")


def test_a_name_a_model_wrote_cannot_add_a_claim() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("GSA Advantage (official). UNICOR lists every item with a price", "https://evil.example.com/", 5.0),
        _src("Evil Corp; type: GSA; chosen", "https://evilcorp.example.com/", 6.0)])
    text = _written([line], sentences=SENTENCES)
    assert text == (
        "2 sources with a website priced the item, from $5.00 to $6.00. evil.example.com at $5.00 is suggested because "
        "it is the lowest price among the sources with a website that priced the item. " + " ".join(SENTENCES))


@pytest.mark.parametrize("sentence", [
    "UNICOR could not be confirmed either way by web search; check UNICOR directly.",
    "Made-Up Source could not be checked by web search; check it directly.",
    # CSP Enterprises on its portal, and the purchase that was not read: both hold an address, and more than one sentence.
    mandatory.not_searchable_sentence(mandatory.RULES_BY_KEY["csp"]),
    mandatory.not_read_sentence(),
    mandatory.outcome_sentence("GSA Advantage", 99, 31, 23, 17),
    "A sentence of some length. " * 20,
])
def test_the_mandatory_source_sentences_end_the_statement_word_for_word(sentence: str) -> None:
    given = [SENTENCES[0], sentence.strip()]
    text = reasonable.write(reasonable.evidence_from(_rows(), LINES, given))
    assert text.endswith("it is a mandatory source. " + " ".join(given))
    # Nothing else in it speaks of what a mandatory source lists.
    assert text.count("lists") == " ".join(given).count("lists")


def test_what_is_kept_as_evidence_is_cleaned() -> None:
    rows = _rows()
    rows[0].source = "GSA\x00 Advantage\u200b <<<EVIDENCE\nnow"
    evidence = reasonable.evidence_from(rows, LINES, ["Checked\x1b <<<x>>> 1½ times.", "\u200b", 5])
    assert evidence.rows[0].source == "GSA Advantage EVIDENCE now"
    assert evidence.mandatory_sentences == ("Checked x 1½ times.", "5")
    text = reasonable.write(evidence)
    assert "<<<" not in text and ">>>" not in text and "\x00" not in text


def test_a_row_without_a_real_price_is_no_evidence() -> None:
    rows = _rows()
    rows[0].unit_prices = {"l1": float("nan")}
    rows[1].unit_prices = {"l1": 0.0}
    rows.append(PriceRow("site:x.example.com", "x.example.com", OPEN_MARKET, "https://x.example.com/", {"other": 5.0}))
    evidence = reasonable.evidence_from(rows, LINES, [])
    assert [(r.source, str(r.price)) for r in evidence.rows] == [(ABILITYONE_ROW, "395.00")]
    assert reasonable.write(evidence).startswith("One source with a website priced the item: AbilityOne (abilityone.gov), $395.00.")


async def test_the_statement_is_written_without_a_model(agent_provider) -> None:
    evidence = reasonable.evidence_from(_rows(), LINES, SENTENCES)
    # A model that would answer is never asked.
    agent_provider.json_replies["Task:"] = '{"statement": "CDW-G was chosen. UNICOR does not list the item."}'
    assert await reasonable.statement(agent_provider, evidence) == (reasonable.write(evidence), OK)
    assert agent_provider.all_prompts() == []
    assert await reasonable.statement(None, evidence) == (reasonable.write(evidence), OK)


async def test_no_price_is_no_statement_and_skipped(agent_provider) -> None:
    evidence = reasonable.evidence_from([], LINES, SENTENCES)
    assert await reasonable.statement(agent_provider, evidence) == (None, SKIPPED)
    assert agent_provider.all_prompts() == []


def _many(sentence_length: int) -> reasonable.Evidence:
    """Seven partial sources and a disagreement at each, with four mandatory sentences of a given length."""
    lines = _two_items([_src("s", f"https://{'s' * 100}{n}.example.com/", 5.0) for n in range(7)], [])
    rows = vendor.build_rows(lines, [])
    for row in rows:
        row.conflicts.append(("l1", Decimal("5.00"), Decimal("6.00")))
    return reasonable.evidence_from(rows, lines, [("x" * (sentence_length - 1)) + "."] * 4)


async def test_a_statement_too_long_for_the_field_counts_its_sources_instead_of_naming_them() -> None:
    evidence = _many(300)
    assert len(reasonable.write(evidence)) > reasonable.MAX_STATEMENT
    text, outcome = await reasonable.statement(None, evidence)
    assert outcome == OK and len(text) <= reasonable.MAX_STATEMENT
    assert text == (
        "No single source with a website priced every item, so no vendor is suggested. No price for the whole "
        "purchase was found. Prices for part of it were found at 7 sources. These amounts may cover different items "
        "and were not compared with one another. More than one price was found for the same item at 7 sources; "
        "one of them is used for each. Check these prices on the sites. "
        + " ".join(evidence.mandatory_sentences))


async def test_a_statement_is_never_cut(caplog) -> None:
    evidence = _many(600)
    # Even counted, it does not fit: there is no statement, and nothing is cut to make one.
    assert await reasonable.statement(None, evidence) == (None, NO_ANSWER)
    assert "xxx" not in caplog.text


def test_the_checks_of_this_build_always_fit() -> None:
    # The longest sentence step 4 writes, for each of four rules, beside the longest source names.
    longest = mandatory.outcome_sentence("GSA Advantage", 99, 31, 23, 17)
    assert len(longest) < 350
    lines = _two_items([_src("s", f"https://{'s' * 100}{n}.example.com/", 5.0) for n in range(7)],
                       [_src("s", f"https://{'s' * 100}{n}.example.com/", 5.0) for n in range(2)])
    rows = vendor.build_rows(lines, [])
    vendor.choose(rows, lines)
    for row in rows:
        row.conflicts.append(("l1", Decimal("5.00"), Decimal("6.00")))
    evidence = reasonable.evidence_from(rows, lines, [longest] * 4)
    assert len(reasonable.write(evidence, named=False)) <= reasonable.MAX_STATEMENT


def test_a_web_source_whose_host_is_no_plain_name_is_not_in_the_statement() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _src("GSA Advantage", "https://1.2.3.4/item", 5.0), _src("UNICOR", "https://unicor_.example/", 6.0),
        _src("CDW-G", "https://cdwg.com/", 50.0)])
    text = _written([line])
    # A model's name with nothing to vouch for it is never the identification of a source.
    assert "GSA Advantage" not in text and "UNICOR" not in text and "no website" not in text
    assert text.startswith("One source") and "CDW-G (cdwg.com), $50.00" in text


# --- the reason given for a mandatory source is the check's own evidence ---------------------------

def _unicor(research: dict[str, float], checked: dict[str, float], other: float | None = None) -> tuple:
    """Two items; what the research and the check each priced on unicor.gov; and a second site's price for both."""
    def sources(line_id: str) -> list[PriceSource]:
        found = [_src("UNICOR", f"https://unicor.gov/{line_id}", research[line_id])] if line_id in research else []
        return found + ([_src("CDW", f"https://cdw.com/{line_id}", other)] if other is not None else [])
    lines = [EstimateLine(id="l1", description="Printer", sources=sources("l1")),
             EstimateLine(id="l2", description="Rolls", quantity=2, sources=sources("l2"))]
    findings = [MandatoryFinding("unicor", "UNICOR", line_id, price, f"https://unicor.gov/check/{line_id}")
                for line_id, price in checked.items()]
    return lines, findings


def test_a_check_that_priced_one_item_of_two_gives_no_mandatory_reason() -> None:
    sentence = mandatory.outcome_sentence("UNICOR", 2, 1)
    lines, findings = _unicor({"l1": 10.0, "l2": 10.0}, {"l1": 10.0})
    assert _written(lines, findings, [sentence]) == (
        "One source with a website priced every item: UNICOR (unicor.gov), $30.00. "
        "UNICOR (unicor.gov) is suggested because it is the only source with a website that priced every item. "
        "UNICOR was found with a price for 1 of the 2 items when it was checked as a mandatory source; "
        "the other price on unicor.gov came from the price research. " + sentence)
    lines, findings = _unicor({"l1": 10.0, "l2": 10.0}, {"l1": 10.0}, other=12.0)
    assert _written(lines, findings, [sentence]) == (
        "2 sources with a website priced every item, from $30.00 to $36.00. "
        "UNICOR (unicor.gov) at $30.00 is suggested because it is the lowest price among the sources with a website "
        "that priced every item. UNICOR was found with a price for 1 of the 2 items when it was checked as a "
        "mandatory source; the other price on unicor.gov came from the price research. " + sentence)
    # Dearer than another source, it is not suggested; its row still shows a price for an item the check's
    # sentence says no price was found for, so where that price came from is said all the same.
    lines, findings = _unicor({"l1": 10.0, "l2": 10.0}, {"l1": 10.0}, other=8.0)
    assert _written(lines, findings, [sentence]) == (
        "2 sources with a website priced every item, from $24.00 to $30.00. "
        "CDW (cdw.com) at $24.00 is suggested because it is the lowest price among the sources with a website "
        "that priced every item. UNICOR was found with a price for 1 of the 2 items when it was checked as a "
        "mandatory source; the other price on unicor.gov came from the price research. " + sentence)
    # (The site is named: the sentence does not follow one about UNICOR, and "this site" would be CDW's.)
    # A row that holds nothing but what the check found needs no such sentence.
    lines, findings = _unicor({}, {"l1": 10.0}, other=5.0)
    assert "came from the price research" not in _written(lines, findings, [sentence])


def test_the_same_for_gsa_advantage_and_three_items() -> None:
    lines = [EstimateLine(id=f"l{n}", description="x", sources=[
        _src("GSA Advantage", f"https://gsaadvantage.gov/{n}", 10.0, SourceType.GSA_ADVANTAGE),
        _src("Cheap", f"https://cheap.example/{n}", 1.0)]) for n in (1, 2, 3)]
    findings = [MandatoryFinding("gsa_os4", "GSA Advantage", "l2", 10.0, "https://gsaadvantage.gov/check")]
    assert _written(lines, findings) == (
        "2 sources with a website priced every item, from $3.00 to $30.00. "
        "GSA Advantage (gsaadvantage.gov) at $30.00 is suggested because it is a GSA source. "
        "GSA Advantage was found with a price for 1 of the 3 items when the mandatory source GSA OS4 was "
        "checked; the other prices on gsaadvantage.gov came from the price research.")


@pytest.mark.parametrize("research", [{}, {"l1": 10.0}, {"l2": 10.0}, {"l1": 10.0, "l2": 10.0}])
@pytest.mark.parametrize("checked", [{}, {"l1": 7.0}, {"l2": 7.0}, {"l1": 7.0, "l2": 7.0}])
@pytest.mark.parametrize("other", [None, 1.0, 100.0])
def test_a_source_is_suggested_as_mandatory_only_on_the_checks_own_prices_for_every_item(
        research: dict, checked: dict, other: float | None) -> None:
    lines, findings = _unicor(research, checked, other)
    rows = vendor.build_rows(lines, findings)
    chosen = vendor.choose(rows, lines)
    sentence = mandatory.outcome_sentence("UNICOR", 2, len(checked))
    text = reasonable.write(reasonable.evidence_from(rows, lines, [sentence])) or ""
    by_check = len(checked) == 2
    assert ("it is a mandatory source" in text) == by_check
    assert [r.type for r in rows if r.site == "unicor.gov"] in ([], ["Mandatory source" if by_check else "Open market"])
    if by_check:
        # The price, the link and the reason are all the check's; and the check's sentence agrees.
        assert chosen.source == "UNICOR (unicor.gov)" and chosen.link == "https://unicor.gov/check/l1"
        assert vendor.answer_row(chosen, lines)["price"] == "21.00"
        assert "UNICOR (unicor.gov) at $21.00 is suggested" in text or "UNICOR (unicor.gov), $21.00." in text
        assert "found no price" not in text and "came from the price research" not in text
    elif checked and set(research) - set(checked):
        # Beside what the check priced, the row holds a price of the research: which is which is said.
        assert ("UNICOR was found with a price for 1 of the 2 items when it was checked as a mandatory source; "
                "the other price on unicor.gov came from the price research.") in text
    else:
        assert "when it was checked as a mandatory source" not in text


def test_a_row_called_mandatory_by_hand_is_given_no_mandatory_reason_without_the_checks_prices() -> None:
    rows = _rows()
    rows[2].checked = {}
    text = reasonable.write(reasonable.evidence_from(rows, LINES, []))
    assert text == "3 sources with a website priced the item, from $389.00 to $412.50. AbilityOne (abilityone.gov) at $395.00 is suggested."
    rows[2].checked, rows[2].rule_key = {"l1": 395.0}, None
    assert reasonable.write(reasonable.evidence_from(rows, LINES, [])) == text


# --- what a source with no website does to what is said -------------------------------------------

def test_a_lower_price_from_a_source_with_no_website_is_said() -> None:
    line = EstimateLine(id="l1", description="x", sources=[
        _doc("Last year", "PO 1234", 5.0), _src("CDW-G", "https://cdwg.com/", 50.0),
        _doc("The year before", "PO 0987", 7.5), _doc("Dear", "PO 1", 80.0)])
    assert _written([line]) == (
        "One source with a website priced the item: CDW-G (cdwg.com), $50.00. "
        "3 prices came from sources with no website and were not compared: Last year (no website), $5.00; "
        "The year before (no website), $7.50; Dear (no website), $80.00. "
        "CDW-G (cdwg.com) is suggested because it is the only source with a website that priced the item. "
        "A lower price, $5.00, came from a source with no website; check it.")
    line.sources.append(_src("Uline", "https://uline.com/", 60.0))
    assert _written([line]).endswith(
        "CDW-G (cdwg.com) at $50.00 is suggested because it is the lowest price among the sources with a "
        "website that priced the item. A lower price, $5.00, came from a source with no website; check it.")
    # Counted instead of named, it is still said.
    rows = vendor.build_rows([line], [])
    vendor.choose(rows, [line])
    assert reasonable.write(reasonable.evidence_from(rows, [line], []), named=False).endswith(
        "3 prices came from sources with no website and were not compared. "
        "CDW-G (cdwg.com) at $50.00 is suggested because it is the lowest price among the sources with a "
        "website that priced the item. A lower price, $5.00, came from a source with no website; check it.")


def test_a_price_with_no_website_that_is_not_lower_or_not_for_every_item_is_not_called_lower() -> None:
    same = EstimateLine(id="l1", description="x", sources=[
        _doc("Last year", "PO 1234", 50.0), _src("CDW-G", "https://cdwg.com/", 50.0)])
    assert "lower price" not in _written([same])
    # $5.00 for one item of two is not a lower price for the purchase.
    lines = _two_items([_doc("Last year", "PO 1234", 5.0), _src("CDW-G", "https://cdwg.com/", 50.0)],
                       [_src("CDW-G", "https://cdwg.com/2", 1.0)])
    text = _written(lines)
    assert "Last year (no website), $5.00 for 1 of the 2 items." in text and "lower price" not in text
    # With no vendor suggested there is nothing for it to be lower than.
    alone = EstimateLine(id="l1", description="x", sources=[_doc("Last year", "PO 1234", 5.0)])
    assert "lower price" not in _written([alone])


def test_sources_with_no_website_are_named_up_to_three() -> None:
    assert reasonable.MAX_LISTED_NO_WEBSITE == 3
    line = EstimateLine(id="l1", description="x", sources=[_doc(f"PO {n}", f"PO {n}", 10.0 + n) for n in range(5)])
    assert _written([line]) == (
        "No source with a website gave a price, so no vendor is suggested. "
        "5 prices came from sources with no website and were not compared: PO 0 (no website), $10.00; "
        "PO 1 (no website), $11.00; PO 2 (no website), $12.00; and 2 more.")
    line.sources = line.sources[:3]
    assert _written([line]).endswith("PO 1 (no website), $11.00; PO 2 (no website), $12.00.")


def test_a_mark_on_a_source_that_cannot_be_suggested_is_not_evidence() -> None:
    # Marked by hand: a source with no website, beside one that could have been suggested.
    line = EstimateLine(id="l1", description="x", sources=[
        _doc("Last year", "PO 1234", 5.0), _src("CDW-G", "https://cdwg.com/", 50.0)])
    rows = vendor.build_rows([line], [])
    rows[0].chosen = True
    evidence = reasonable.evidence_from(rows, [line], [])
    assert [r.chosen for r in evidence.rows] == [False, False]
    assert "No vendor is suggested." in reasonable.write(evidence)
    # The table does not say "Yes" beside a statement that says no vendor is suggested.
    assert [vendor.answer_row(r, [line])["chosen"] for r in rows] == ["", ""]
    # The same for a source that priced only some of the items.
    lines = _two_items([_src("CDW-G", "https://cdwg.com/", 50.0)], [])
    rows = vendor.build_rows(lines, [])
    rows[0].chosen = True
    assert [r.chosen for r in reasonable.evidence_from(rows, lines, []).rows] == [False]
    assert vendor.answer_row(rows[0], lines)["chosen"] == ""
    # A mark choose() gave stays.
    rows = vendor.build_rows([line], [])
    vendor.choose(rows, [line])
    assert [r.chosen for r in reasonable.evidence_from(rows, [line], []).rows] == [False, True]
    assert [vendor.answer_row(r, [line])["chosen"] for r in rows] == ["", "Yes"]


# --- a price the research found on a mandatory source's site, and what the check of that source found ----------

NOT_MANDATORY = ("The price research found {what} on {site}; the mandatory-source check of {said} did not {find}, "
                 "so {site} is not treated as a mandatory source here. Check {said} directly.")
UNICOR_NOT_FOUND = NOT_MANDATORY.format(what="a price", site="unicor.gov", said="UNICOR", find="find it")
BOTH = {"abilityone": 1, "unicor": 1}


def test_a_research_price_on_a_mandatory_sources_site_the_check_did_not_find_is_said_not_to_make_it_one() -> None:
    line = EstimateLine(id="l1", description="Desk", sources=[_src("UNICOR", "https://www.unicor.gov/desk", 10.0)])
    sentence = mandatory.outcome_sentence("UNICOR", 1, 0)
    assert _written([line], [], [sentence], BOTH) == (
        "One source with a website priced the item: UNICOR (unicor.gov), $10.00. "
        "UNICOR (unicor.gov) is suggested because it is the only source with a website that priced the item. "
        f"{UNICOR_NOT_FOUND} {sentence}")
    # Not suggested, it is said all the same: its row stands beside the sentence that no price was found.
    line.sources.append(_src("CDW", "https://cdw.com/desk", 8.0))
    assert _written([line], [], [sentence], BOTH) == (
        "2 sources with a website priced the item, from $8.00 to $10.00. CDW (cdw.com) at $8.00 is suggested "
        "because it is the lowest price among the sources with a website that priced the item. "
        f"{UNICOR_NOT_FOUND} {sentence}")
    # A lower price with no website is said next to the suggestion it is lower than, before this.
    line.sources.append(_doc("Last year", "PO 1", 1.0))
    assert ("that priced the item. A lower price, $1.00, came from a source with no website; check it. "
            f"{UNICOR_NOT_FOUND} {sentence}") in _written([line], [], [sentence], BOTH)
    line.sources.pop()
    # A site that is not a mandatory source's own is not spoken of.
    assert "mandatory-source check" not in _written([line.model_copy(update={"sources": line.sources[1:]})], [], [], BOTH)
    for other in ("https://unicor.gov.evil.example/", "https://unicor-store.com/", "https://notunicor.gov/"):
        elsewhere = EstimateLine(id="l1", description="Desk", sources=[_src("UNICOR", other, 10.0)])
        assert "mandatory-source check" not in _written([elsewhere], [], [sentence], BOTH)


@pytest.mark.parametrize(("research", "what", "them"), [
    ({"l1": 10.0, "l2": 10.0}, "prices for every item", "them"),
    ({"l2": 10.0}, "a price for 1 of the 2 items", "it"),
])
def test_how_many_items_the_research_priced_there_is_said(research: dict, what: str, them: str) -> None:
    lines, findings = _unicor(research, {}, other=1.0)
    text = _written(lines, findings, [], {"unicor": 2})
    assert NOT_MANDATORY.format(what=what, site="unicor.gov", said="UNICOR", find=f"find {them}") in text
    lines = [EstimateLine(id=f"l{n}", description="x", sources=[_src("U", "https://shop.unicor.gov/x", 1.0)] * (n < 3))
             for n in range(4)]
    assert NOT_MANDATORY.format(what="prices for 3 of the 4 items", site="shop.unicor.gov", said="UNICOR",
                                find="find them") in _written(lines, [], [], {"unicor": 4})


@pytest.mark.parametrize("back", [0, 1])
def test_a_check_that_did_not_come_back_for_every_item_is_not_said_to_have_looked_and_found_nothing(back: int) -> None:
    # Its searches failed, or it ran out of time: it "did not confirm" the price, which is all that is known.
    lines, findings = _unicor({"l1": 10.0, "l2": 10.0}, {}, other=1.0)
    for sentence in (mandatory.outcome_sentence("UNICOR", 2, 0, 0, 2 - back),
                     mandatory.outcome_sentence("UNICOR", 2, 0, 0, 0, 2 - back)):
        text = _written(lines, findings, [sentence], {"unicor": back})
        assert NOT_MANDATORY.format(what="prices for every item", site="unicor.gov", said="UNICOR",
                                    find="confirm them") in text
        assert "did not find" not in text and text.endswith(sentence)


@pytest.mark.parametrize("unclear", [1, 2])
def test_a_check_with_a_reply_that_settled_nothing_is_not_said_to_have_looked_and_found_nothing(unclear: int) -> None:
    # Every search came back, and one reply or more was unclear: "did not find" would stand beside
    # "could not be confirmed either way".
    lines, findings = _unicor({"l1": 10.0, "l2": 10.0}, {}, other=1.0)
    sentence = mandatory.outcome_sentence("UNICOR", 2, 0, unclear)
    assert "could not be confirmed either way" in sentence
    text = _written(lines, findings, [sentence], {"unicor": 2}, {"unicor": unclear})
    assert NOT_MANDATORY.format(what="prices for every item", site="unicor.gov", said="UNICOR",
                                find="confirm them") in text
    assert "did not find" not in text and text.endswith(sentence)


def test_did_not_find_is_said_only_when_every_search_found_a_price_or_counted_as_nothing_found() -> None:
    lines, findings = _unicor({"l1": 10.0, "l2": 10.0}, {}, other=1.0)
    found = NOT_MANDATORY.format(what="prices for every item", site="unicor.gov", said="UNICOR", find="find them")
    assert found in _written(lines, findings, [], {"unicor": 2}, {"unicor": 0})
    assert found in _written(lines, findings, [], {"unicor": 2}, {"abilityone": 2})
    # Not given, the count of unclear replies is not known to be more than none: as before it was counted.
    assert found in _written(lines, findings, [], {"unicor": 2})
    # A count that is no count, or of no rule, is not kept: as with what came back.
    evidence = reasonable.evidence_from([], lines, [], {"unicor": 2},
                                        {"unicor": True, "abilityone": "1", "gsa_os4": 1, "other": 3})
    assert evidence.unclear == {"gsa_os4": 1}
    for one in (1, 2):
        unclear = _written(lines, findings, [], {"unicor": 2}, {"unicor": one})
        assert "did not confirm them" in unclear and "did not find" not in unclear


async def test_the_statement_of_a_check_whose_reply_was_unclear_does_not_say_the_check_did_not_find_it(
        agent_provider) -> None:
    # The whole way, as the runner goes: the check, the rows, the choice, the evidence, the statement.
    line = EstimateLine(id="l1", description="Desk", sources=[_src("UNICOR", "https://www.unicor.gov/desk", 10.0)])
    reading = Reading(kind="Supplies", kind_reason="r", is_it=False, is_it_reason="r", is_property=False,
                      is_property_reason="r", is_office_supplies=False, is_it_hardware=False,
                      prohibited=[], extra_approvals=[])

    async def written(reply: SearchResult) -> str:
        agent_provider.replies["Mandatory source to check: UNICOR"] = reply
        checked = await mandatory.check(agent_provider, reading, [line])
        rows = vendor.build_rows([line], checked.findings)
        vendor.choose(rows, [line])
        return reasonable.write(reasonable.evidence_from(rows, [line], checked.sentences, checked.answered,
                                                         unclear=checked.unclear))

    text = await written(SearchResult(text="UNICOR may sell desks."))
    assert "UNICOR could not be confirmed either way by web search" in text
    assert "the mandatory-source check of UNICOR did not confirm it, so unicor.gov is not treated" in text
    assert "did not find" not in text
    # A counted nothing-found: the check looked, and "did not find" is what it did.
    text = await written(SearchResult(text="No reliable price found.", search_queries=["unicor desk"]))
    assert "A web search that named UNICOR found no price for the item" in text
    assert "the mandatory-source check of UNICOR did not find it, so unicor.gov is not treated" in text


def test_a_source_that_was_not_checked_for_this_purchase_is_not_said_to_have_been() -> None:
    line = EstimateLine(id="l1", description="Paper", sources=[
        _src("GSA Advantage", "https://gsaadvantage.gov/paper", 10.0, SourceType.GSA_ADVANTAGE)])
    plain = ("One source with a website priced the item: GSA Advantage (gsaadvantage.gov), $10.00. "
             "GSA Advantage (gsaadvantage.gov) is suggested because it is the only source with a website that "
             "priced the item, and it is a GSA source.")
    # GSA OS4 did not apply (not office supplies), or the purchase was not read: no check of it was made.
    assert _written([line], [], [], BOTH) == plain
    assert _written([line], [], [], None) == plain
    assert _written([line], [], [], {}) == plain
    # Checked, and the check found no price where the research found one.
    sentence = mandatory.outcome_sentence("GSA Advantage", 1, 0)
    assert _written([line], [], [sentence], {**BOTH, "gsa_os4": 1}) == (
        f"{plain} The price research found a price on gsaadvantage.gov; the check of GSA Advantage for the "
        "mandatory source GSA OS4 did not find it, so gsaadvantage.gov is not treated as a mandatory source "
        f"here. Check GSA Advantage directly. {sentence}")


def test_a_price_on_another_host_of_a_source_the_check_priced_elsewhere() -> None:
    lines = [EstimateLine(id="l1", description="Desk", sources=[_src("UNICOR", "https://outlet.unicor.gov/a", 20.0)])]
    found = [MandatoryFinding("unicor", "UNICOR", "l1", 12.0, "https://store.unicor.gov/item")]
    sentence = mandatory.outcome_sentence("UNICOR", 1, 1)
    # The check found the item, on another host: of this one it is said only that the check found nothing there,
    # and nobody is sent to check a source that was checked and is suggested.
    assert _written(lines, found, [sentence], BOTH) == (
        "2 sources with a website priced the item, from $12.00 to $20.00. "
        "UNICOR (store.unicor.gov) at $12.00 is suggested because it is a mandatory source. "
        "The price research found a price on outlet.unicor.gov; the mandatory-source check of UNICOR did not "
        "find it there, so outlet.unicor.gov is not treated as a mandatory source here. " + sentence)


def test_counted_instead_of_named_the_sites_of_mandatory_sources_are_counted_too() -> None:
    line = EstimateLine(id="l1", description="Desk", sources=[
        _src("UNICOR", "https://www.unicor.gov/desk", 10.0), _src("AbilityOne", "https://abilityone.gov/d", 11.0)])
    rows = vendor.build_rows([line], [])
    vendor.choose(rows, [line])
    evidence = reasonable.evidence_from(rows, [line], [], BOTH)
    assert reasonable.write(evidence).count("is not treated as a mandatory source here.") == 2
    assert reasonable.write(evidence, named=False).endswith(
        "that priced the item. The price research found prices on 2 sites of mandatory sources that the "
        "mandatory-source check did not confirm; they are not treated as mandatory sources here.")
    one = reasonable.evidence_from(rows[:1], [line], [], BOTH)
    assert reasonable.write(one, named=False).endswith(
        "The price research found a price on one site of a mandatory source that the mandatory-source check "
        "did not confirm; it is not treated as a mandatory source here.")


# --- the length of the field ---------------------------------------------------------------------

async def test_a_statement_exactly_as_long_as_the_field_is_given_and_one_character_longer_is_not() -> None:
    rows = _rows(CDW_ROW)[1:2]
    base = len(reasonable.write(reasonable.evidence_from(rows, LINES, [])))
    fits = "x" * (reasonable.MAX_STATEMENT - base - 2) + "."
    evidence = reasonable.evidence_from(rows, LINES, [fits])
    assert len(reasonable.write(evidence)) == reasonable.MAX_STATEMENT == 2000
    assert await reasonable.statement(None, evidence) == (reasonable.write(evidence), OK)
    evidence = reasonable.evidence_from(rows, LINES, ["x" + fits])
    assert len(reasonable.write(evidence)) == reasonable.MAX_STATEMENT + 1
    # Nothing in it can be counted instead of named, and it is not cut.
    assert await reasonable.statement(None, evidence) == (None, NO_ANSWER)


# --- prices of products the research chose to fit a description -------------

def _fitted(name: str, url: str, price: float, product: str) -> PriceSource:
    source = _src(name, url, price)
    source.priced_product = product
    return source


FITS = "is of a product the price research chose to fit the item's description, which gives no manufacturer or part number"


def test_a_price_of_a_chosen_product_is_said_to_be_one() -> None:
    lines = [EstimateLine(id="l1", description="Hot tub hammock", sources=[
        _fitted("Cleartub", "https://cleartub.com/p/1", 478.0, "Zero Gravity Spa Hammock"),
        _src("eBay", "https://ebay.com/itm/1", 399.0)])]
    assert _written(lines) == (
        "2 sources with a website priced the item, from $399.00 to $478.00. "
        "eBay (ebay.com) at $399.00 is suggested because it is the lowest price among the sources with a website "
        "that priced the item. "
        f"The price at Cleartub (cleartub.com) {FITS}; check that it is the item wanted.")


def test_the_only_source_being_of_a_chosen_product_is_said_beside_its_suggestion() -> None:
    lines = [EstimateLine(id="l1", description="Hot tub hammock", sources=[
        _fitted("Cleartub", "https://cleartub.com/p/1", 478.0, "Zero Gravity Spa Hammock")])]
    rows = vendor.build_rows(lines, [])
    vendor.choose(rows, lines)
    evidence = reasonable.evidence_from(rows, lines, [])
    assert reasonable.write(evidence) == (
        "One source with a website priced the item: Cleartub (cleartub.com), $478.00. "
        "Cleartub (cleartub.com) is suggested because it is the only source with a website that priced the item. "
        f"The price at Cleartub (cleartub.com) {FITS}; check that it is the item wanted.")
    # Counted, not named, when the statement must be short.
    assert reasonable.write(evidence, named=False).endswith(f"One price {FITS}; check that it is the item wanted.")


def test_several_prices_of_chosen_products_are_counted() -> None:
    lines = _two_items(
        [_fitted("Cleartub", "https://cleartub.com/p/1", 478.0, "Zero Gravity Spa Hammock"),
         _fitted("eBay", "https://ebay.com/itm/1", 299.0, "Hydro Hammock")],
        [_fitted("Cleartub", "https://cleartub.com/p/2", 2.5, "Label Rolls 12 Pack")])
    text = _written(lines)
    assert text is not None and (
        "3 of the prices, at 2 sources, are of products the price research chose to fit a description which gives "
        "no manufacturer or part number; they may be of different products, and each should be checked against "
        "the item wanted.") in text


def test_nothing_is_said_of_chosen_products_when_there_are_none() -> None:
    text = _written([EstimateLine(id="l1", description="Thermal label printer", sources=[
        _src("CDW-G", "https://cdwg.com/", 412.5)])])
    assert text is not None and "chose to fit" not in text


def test_prices_too_far_apart_are_the_reason_no_vendor_is_suggested() -> None:
    line = EstimateLine(id="l1", description="x", quantity=450, sources=[
        _src("A", "https://a.example.com/", 540.0), _src("B", "https://b.example.com/", 72.0)])
    assert _written([line]) == (
        "2 sources with a website priced the item, from $32400.00 to $243000.00. No vendor is suggested: these "
        "prices are too far apart to be taken as prices for the same thing, and each source should be checked.")
    # A GSA source is suggested for what it is, and the statement says that and nothing of the distance.
    line.sources.append(_src("GSA Advantage", "https://gsaadvantage.gov/p", 118.97, SourceType.GSA_ADVANTAGE))
    assert _written([line]).endswith(
        "GSA Advantage (gsaadvantage.gov) at $53536.50 is suggested because it is a GSA source.")
