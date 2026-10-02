"""Tests for search-grounded calls on the Gemini provider (SDK client mocked)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from google.genai import types as genai_types

from app.llm.gemini import GeminiProvider


def _provider(response: object) -> GeminiProvider:
    # Skip __init__: it needs Google credentials.
    provider = GeminiProvider.__new__(GeminiProvider)
    provider._model_name = "gemini-test"
    provider.genai_types = genai_types
    provider.client = MagicMock()
    provider.client.models.generate_content.return_value = response
    return provider


def _response(text: str, chunks: list, entry_html: str | None) -> SimpleNamespace:
    metadata = SimpleNamespace(
        grounding_chunks=chunks,
        search_entry_point=SimpleNamespace(rendered_content=entry_html) if entry_html else None,
    )
    return SimpleNamespace(text=text, candidates=[SimpleNamespace(grounding_metadata=metadata)])


def _chunk(domain: str, uri: str) -> SimpleNamespace:
    return SimpleNamespace(web=SimpleNamespace(domain=domain, title=domain, uri=uri))


def test_supports_search() -> None:
    assert _provider(None).supports_search is True


async def test_search_uses_the_google_search_tool_and_maps_citations() -> None:
    provider = _provider(_response(
        "[]",
        [_chunk("cdw.com", "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"),
         SimpleNamespace(web=None)],
        "<div>suggestions</div>",
    ))

    result = await provider.search("find a price")

    call = provider.client.models.generate_content.call_args
    assert call.kwargs["model"] == "gemini-test"
    assert call.kwargs["contents"] == "find a price"
    config = call.kwargs["config"]
    assert config.tools[0].google_search is not None
    # JSON mode cannot be combined with the search tool.
    assert config.response_mime_type is None
    assert result.text == "[]"
    assert [(c.domain, c.uri) for c in result.citations] == [
        ("cdw.com", "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"),
    ]
    assert result.search_suggestions_html == "<div>suggestions</div>"


async def test_search_without_grounding_metadata_has_no_citations() -> None:
    response = SimpleNamespace(text=None, candidates=[SimpleNamespace(grounding_metadata=None)])
    result = await _provider(response).search("find a price")
    assert result.text == ""
    assert result.citations == []
    assert result.search_suggestions_html is None


async def test_a_citation_without_a_domain_is_skipped() -> None:
    def titled(domain: str | None, title: str) -> SimpleNamespace:
        return SimpleNamespace(web=SimpleNamespace(domain=domain, title=title, uri="https://x/y"))

    provider = _provider(_response(
        "[]",
        [titled(None, "cdw.com"), titled("", "dell.com"), _chunk("gsaadvantage.gov", "https://x/z")],
        None,
    ))
    result = await provider.search("find a price")
    assert [c.domain for c in result.citations] == ["gsaadvantage.gov"]
