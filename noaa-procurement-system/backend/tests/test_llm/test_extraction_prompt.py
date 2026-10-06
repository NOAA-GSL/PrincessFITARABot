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
    import pytest
    from pydantic import ValidationError

    from app.models.quote import ExtractedQuoteData

    data = ExtractedQuoteData(requirement_kind="service", requirement_kind_reason="Annual subscription.")
    assert data.requirement_kind == "service"
    assert ExtractedQuoteData().requirement_kind is None
    with pytest.raises(ValidationError):
        ExtractedQuoteData(requirement_kind="IT")
