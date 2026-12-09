"""JSON-only calls: the default on every provider, and Gemini's JSON mode."""
from types import SimpleNamespace
from typing import Any

from app.llm.base import LLMProvider
from app.models import ExtractedQuoteData
from tests.test_llm.test_gemini_search import _provider


class _Plain(LLMProvider):
    """A provider with only generate_content, to test the default."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], int]] = []

    @property
    def provider_name(self) -> str:
        return "plain"

    @property
    def model_name(self) -> str:
        return "plain-model"

    async def extract_quote_data(self, pdf_text: str) -> ExtractedQuoteData:
        raise NotImplementedError

    async def generate_content(self, template: str, context: dict[str, Any], max_tokens: int = 1000) -> str:
        self.calls.append((template, context, max_tokens))
        return template.format(**context)

    async def analyze_compliance(self, document_text: str, compliance_type: str) -> dict[str, Any]:
        raise NotImplementedError


async def test_the_default_passes_the_prompt_through_unformatted() -> None:
    provider = _Plain()
    reply = await provider.generate_json('{"items": [{x}]}', max_tokens=50)
    assert reply == '{"items": [{x}]}'
    assert provider.calls == [("{prompt}", {"prompt": '{"items": [{x}]}'}, 50)]


async def test_gemini_asks_for_json_without_search() -> None:
    provider = _provider(SimpleNamespace(text='{"items": []}'))
    reply = await provider.generate_json("prompt with {braces}", max_tokens=123)
    assert reply == '{"items": []}'
    kwargs = provider.client.models.generate_content.call_args.kwargs
    assert kwargs["model"] == "gemini-test"
    assert kwargs["contents"] == "prompt with {braces}"
    config = kwargs["config"]
    assert config.response_mime_type == "application/json"
    assert config.tools is None
    assert config.max_output_tokens == 123
    assert config.temperature == 0


async def test_gemini_empty_reply_is_an_empty_string() -> None:
    provider = _provider(SimpleNamespace(text=None))
    assert await provider.generate_json("p") == ""
