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
