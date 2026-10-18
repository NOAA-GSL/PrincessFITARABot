"""The quote-extraction prompt must ask for line-item part numbers.

Quotes commonly carry the part/SKU/model number in a separate "ITEM" column
(e.g. Colorado UPS estimate: ITEM 30S0G200KWww). Without explicit guidance the
LLM drops it, leaving the Statement of Need's quote table with a blank
Item/Part Number column.
"""
from app.llm.base import LLMProvider


def test_extraction_prompt_requests_part_number():
    # _get_extraction_prompt ignores self, so call it unbound.
    prompt = LLMProvider._get_extraction_prompt(None)
    assert "part_number" in prompt
    # Mentions where part numbers usually live so the LLM maps the column.
    lowered = prompt.lower()
    assert "item" in lowered
    assert any(token in lowered for token in ("sku", "model", "part"))


def test_extraction_prompt_requests_requirement_kind():
    prompt = LLMProvider._get_extraction_prompt(None)
    assert "requirement_kind" in prompt
    assert "requirement_kind_reason" in prompt
    lowered = prompt.lower()
    assert "service" in lowered and "supply" in lowered


def test_extracted_quote_data_accepts_requirement_kind():
    from app.models.quote import ExtractedQuoteData

    data = ExtractedQuoteData(requirement_kind="service", requirement_kind_reason="Annual subscription.")
    assert data.requirement_kind == "service"
    assert ExtractedQuoteData().requirement_kind is None
    # A reply that is not exactly one of the two kinds is dropped, not raised:
    # it must not fail the whole quote analysis.
    assert ExtractedQuoteData(requirement_kind="IT").requirement_kind is None
    assert ExtractedQuoteData(requirement_kind="Service").requirement_kind == "service"
    assert ExtractedQuoteData(requirement_kind=" supply ").requirement_kind == "supply"
    assert ExtractedQuoteData(requirement_kind="services").requirement_kind is None
    assert ExtractedQuoteData(requirement_kind="").requirement_kind is None


def test_extracted_quote_data_tolerates_a_bad_requirement_kind_reason():
    from app.models.quote import ExtractedQuoteData

    assert ExtractedQuoteData(requirement_kind_reason="  Annual subscription. ").requirement_kind_reason == "Annual subscription."
    assert ExtractedQuoteData(requirement_kind_reason="").requirement_kind_reason is None
    assert ExtractedQuoteData(requirement_kind_reason="   ").requirement_kind_reason is None
    assert ExtractedQuoteData().requirement_kind_reason is None
    for junk in (5, ["a"], {"a": 1}, True):
        assert ExtractedQuoteData(requirement_kind_reason=junk).requirement_kind_reason is None


def test_extraction_prompt_asks_for_each_line_items_manufacturer():
    prompt = LLMProvider._get_extraction_prompt(None)
    assert "- manufacturer:" in prompt


def test_line_item_keeps_a_manufacturer():
    from app.models.quote import LineItem

    item = LineItem(description="UPS", unit_price=1.0, total=1.0, manufacturer=" APC ")
    assert item.manufacturer == "APC"
    assert LineItem(description="x", unit_price=1, total=1, manufacturer="  ").manufacturer is None
    assert LineItem(description="x", unit_price=1, total=1, manufacturer=7).manufacturer is None
