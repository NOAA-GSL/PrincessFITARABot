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


REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
SENTENCES = (
    "Creation Networks lists it at $1095.00 per unit.\n"
    "B&H Photo Video lists it at $679.00 per unit.\n"
    "Matrix Solutions Inc. lists it at $729.29 per unit."
)


def _response(
    text: str, chunks: list, entry_html: str | None = None, supports: list | None = None,
    queries: list | None = None,
) -> SimpleNamespace:
    metadata = SimpleNamespace(
        grounding_chunks=chunks,
        grounding_supports=supports,
        search_entry_point=SimpleNamespace(rendered_content=entry_html) if entry_html else None,
        web_search_queries=queries,
    )
    return SimpleNamespace(text=text, candidates=[SimpleNamespace(grounding_metadata=metadata)])


def _chunk(domain: str | None, uri: str = f"{REDIRECT}abc", title: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(web=SimpleNamespace(domain=domain, title=title or domain, uri=uri))


def _support(text: str | None, indices: list[int] | None) -> SimpleNamespace:
    # As Vertex reports them: no confidence scores, and no start index on the first segment.
    segment = SimpleNamespace(text=text, start_index=None, end_index=len(text or ""))
    return SimpleNamespace(segment=segment, grounding_chunk_indices=indices, confidence_scores=None)


def test_supports_search() -> None:
    assert _provider(None).supports_search is True


async def test_search_uses_the_google_search_tool_and_maps_the_grounding() -> None:
    provider = _provider(_response(
        SENTENCES,
        [_chunk("creationnetworks.net", f"{REDIRECT}0"),
         _chunk("matrixsolutionsinc.com", f"{REDIRECT}1"),
         _chunk("bhphotovideo.com", f"{REDIRECT}2")],
        "<div>suggestions</div>",
        [_support("Creation Networks lists it at $1095.00 per unit.", [0, 1]),
         _support("B&H Photo Video lists it at $679.00 per unit.", [2]),
         _support("lists it at $729.29 per unit.", [1])],
    ))

    result = await provider.search("find a price")

    call = provider.client.models.generate_content.call_args
    assert call.kwargs["model"] == "gemini-test"
    assert call.kwargs["contents"] == "find a price"
    config = call.kwargs["config"]
    assert config.tools[0].google_search is not None
    # JSON mode cannot be combined with the search tool.
    assert config.response_mime_type is None
    assert result.text == SENTENCES
    assert [(c.domain, c.uri) for c in result.citations] == [
        ("creationnetworks.net", f"{REDIRECT}0"),
        ("matrixsolutionsinc.com", f"{REDIRECT}1"),
        ("bhphotovideo.com", f"{REDIRECT}2"),
    ]
    assert [(s.text, s.citation_indices) for s in result.supports] == [
        ("Creation Networks lists it at $1095.00 per unit.", [0, 1]),
        ("B&H Photo Video lists it at $679.00 per unit.", [2]),
        ("lists it at $729.29 per unit.", [1]),
    ]
    assert result.search_suggestions_html == "<div>suggestions</div>"


async def test_search_without_grounding_metadata_has_no_citations_or_supports() -> None:
    response = SimpleNamespace(text=None, candidates=[SimpleNamespace(grounding_metadata=None)])
    result = await _provider(response).search("find a price")
    assert result.text == ""
    assert result.citations == []
    assert result.supports == []
    assert result.search_suggestions_html is None


async def test_search_with_empty_grounding_has_no_citations_or_supports() -> None:
    # What Vertex returns when the model answers in JSON: searches ran, nothing is attributed.
    result = await _provider(_response("[]", None, None, None)).search("find a price")
    assert result.citations == []
    assert result.supports == []


async def test_every_chunk_keeps_its_position_so_support_indices_stay_valid() -> None:
    provider = _provider(_response(
        "A lists it at $5.00 per unit.",
        [SimpleNamespace(web=None),
         _chunk(None, title="cdw.com"),
         _chunk("", title="dell.com"),
         _chunk("gsaadvantage.gov")],
        None,
        [_support("A lists it at $5.00 per unit.", [3])],
    ))
    result = await provider.search("find a price")
    # A chunk that is not a web page, or names no domain, cannot vouch for a
    # site. Its title is free text and is not used in the domain's place.
    assert [c.domain for c in result.citations] == ["", "", "", "gsaadvantage.gov"]
    assert result.citations[result.supports[0].citation_indices[0]].domain == "gsaadvantage.gov"


async def test_supports_with_no_text_or_no_pages_are_skipped() -> None:
    provider = _provider(_response(
        "A lists it at $5.00 per unit.",
        [_chunk("cdw.com")],
        None,
        [_support(None, [0]),
         _support("", [0]),
         _support("A lists it at $5.00 per unit.", None),
         _support("A lists it at $5.00 per unit.", []),
         SimpleNamespace(segment=None, grounding_chunk_indices=[0], confidence_scores=None),
         _support("lists it at $5.00 per unit.", [0])],
    ))
    result = await provider.search("find a price")
    assert [(s.text, s.citation_indices) for s in result.supports] == [
        ("lists it at $5.00 per unit.", [0]),
    ]


async def test_search_reports_the_queries_the_search_ran() -> None:
    response = _response("No reliable price found.", None, None, None, ["unicor label printer", " ", None, 5])
    result = await _provider(response).search("find a price")
    # Only what is a query: these say a search was made, whatever the reply says.
    assert result.search_queries == ["unicor label printer"]


async def test_search_without_queries_reports_none() -> None:
    assert (await _provider(_response("No reliable price found.", None)).search("x")).search_queries == []
    response = SimpleNamespace(text="No reliable price found.", candidates=[SimpleNamespace(grounding_metadata=None)])
    assert (await _provider(response).search("x")).search_queries == []
    assert (await _provider(SimpleNamespace(text="x", candidates=None)).search("x")).search_queries == []
