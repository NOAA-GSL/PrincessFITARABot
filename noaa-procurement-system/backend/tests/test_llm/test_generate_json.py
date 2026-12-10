"""JSON-only calls: the default on every provider, and Gemini's JSON mode."""
import asyncio
import threading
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


async def test_gemini_gives_the_json_call_an_http_time_limit_in_milliseconds() -> None:
    # google-genai 2.23.0: HttpOptions.timeout is milliseconds (_api_client.get_timeout_in_seconds).
    from app.llm import gemini
    provider = _provider(SimpleNamespace(text="{}"))
    await provider.generate_json("p")
    options = provider.client.models.generate_content.call_args.kwargs["config"].http_options
    assert options.timeout == gemini.JSON_HTTP_TIMEOUT_SECONDS * 1000 == 60_000
    assert options.retry_options is None


async def test_gemini_gives_a_search_an_http_time_limit_in_milliseconds() -> None:
    # A hung search must end on its own: the caller's wait does not stop the worker thread.
    from app.llm import gemini
    from app.research import runner
    provider = _provider(SimpleNamespace(text="x", candidates=[]))
    await provider.search("p")
    options = provider.client.models.generate_content.call_args.kwargs["config"].http_options
    assert options.timeout == gemini.SEARCH_HTTP_TIMEOUT_SECONDS * 1000 == 100_000
    assert options.retry_options is None
    # Not shorter than the research's own wait, which decides what a slow search is
    # reported as, and not much longer.
    assert runner.LINE_TIMEOUT_SECONDS <= gemini.SEARCH_HTTP_TIMEOUT_SECONDS <= runner.LINE_TIMEOUT_SECONDS + 30


async def test_a_caller_can_give_a_search_a_shorter_http_time_limit() -> None:
    # A caller that waits less than the provider's limit names its own, so the worker
    # thread of a search it has given up on does not outlive the wait.
    from app.llm import gemini
    provider = _provider(SimpleNamespace(text="x", candidates=[]))

    async def limit(**kwargs: Any) -> int:
        await provider.search("p", **kwargs)
        return provider.client.models.generate_content.call_args.kwargs["config"].http_options.timeout

    assert await limit(http_timeout_seconds=55) == 55_000
    assert await limit(http_timeout_seconds=0.5) == 500
    assert await limit(http_timeout_seconds=None) == 100_000
    # Never longer than the provider's own, and never none at all.
    assert await limit(http_timeout_seconds=500) == gemini.SEARCH_HTTP_TIMEOUT_SECONDS * 1000
    for unusable in (0, -5, float("nan"), float("inf"), 0.0001):
        assert await limit(http_timeout_seconds=unusable) == 100_000, unusable


async def test_a_provider_without_search_refuses_it_whatever_limit_is_named() -> None:
    import pytest
    with pytest.raises(NotImplementedError):
        await _Plain().search("p", http_timeout_seconds=55)


async def test_gemini_document_generation_has_an_http_time_limit_shorter_than_the_wait_for_a_narrative() -> None:
    """A narrative is waited for on a thread nothing can end: the HTTP limit is what ends a call that stalled."""
    from app.llm import gemini
    from app.processors import form_filler

    provider = _provider(SimpleNamespace(text="x", candidates=[]))
    assert await provider.generate_content("{p}", {"p": "q"}, max_tokens=1500) == "x"
    config = provider.client.models.generate_content.call_args.kwargs["config"]
    # In milliseconds, by the same option as the JSON call and the search.
    assert config.http_options.timeout == gemini.CONTENT_HTTP_TIMEOUT_SECONDS * 1000 == 60_000
    assert gemini.CONTENT_HTTP_TIMEOUT_SECONDS < form_filler.NARRATIVE_WAIT_SECONDS
    # Nothing else of the call changed.
    assert (config.max_output_tokens, config.temperature, config.response_mime_type, config.tools) == (
        1500, None, None, None)


async def test_gemini_quote_extraction_and_compliance_analysis_keep_no_http_time_limit() -> None:
    """Neither is waited for by a caller with a limit of its own; they are as they were."""
    provider = _provider(SimpleNamespace(text='{"line_items": []}', candidates=[]))
    await provider.extract_quote_data("A quote")
    assert provider.client.models.generate_content.call_args.kwargs["config"].http_options is None
    await provider.analyze_compliance("A document", "FAR")
    assert provider.client.models.generate_content.call_args.kwargs["config"].http_options is None


async def test_gemini_json_call_runs_off_the_event_loop() -> None:
    # The SDK call blocks. On the loop it would hold up everything, and no time limit could end the wait.
    provider = _provider(None)
    started, release = threading.Event(), threading.Event()
    threads: list[int] = []

    def blocking(**kwargs: Any) -> SimpleNamespace:
        threads.append(threading.get_ident())
        started.set()
        release.wait(5)
        return SimpleNamespace(text='{"a": 1}')

    provider.client.models.generate_content.side_effect = blocking
    call = asyncio.create_task(provider.generate_json("p"))
    try:
        # The loop keeps turning while the client is blocked.
        for _ in range(500):
            if started.is_set():
                break
            await asyncio.sleep(0.01)
        assert started.is_set() and not call.done()
    finally:
        release.set()
    assert await call == '{"a": 1}'
    assert threads and threads[0] != threading.get_ident()


async def test_gemini_empty_reply_is_an_empty_string() -> None:
    provider = _provider(SimpleNamespace(text=None))
    assert await provider.generate_json("p") == ""
