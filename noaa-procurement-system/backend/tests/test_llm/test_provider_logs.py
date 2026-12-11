"""A provider that fails is logged by the type of its error and by lengths, never by a text.

The service's own message can repeat the request it refused, and the
request is the prompt: a vendor's quote, or what a person typed. A reply
that could not be read is the model's text, which can repeat the same. No
call here opens a connection: each provider's client is a stand-in.
"""
import io
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from botocore.exceptions import ClientError

from app.llm.bedrock import BedrockProvider
from app.llm.bedrock_adapters import claude
from app.llm.gemini import GeminiProvider
from app.llm.ollama import OllamaProvider

TYPED = "Secret quote zqxj"


def _bedrock(reply: bytes | Exception) -> BedrockProvider:
    # Skip __init__: it builds a boto3 client.
    provider = BedrockProvider.__new__(BedrockProvider)
    provider._model_id = "anthropic.claude-test"
    provider._adapter = claude
    provider._client = MagicMock()
    if isinstance(reply, Exception):
        provider._client.invoke_model.side_effect = reply
    else:
        provider._client.invoke_model.return_value = {"body": io.BytesIO(reply)}
    return provider


def _gemini(reply: str) -> GeminiProvider:
    # Skip __init__: it needs Google credentials.
    provider = GeminiProvider.__new__(GeminiProvider)
    provider._model_name = "gemini-test"
    provider.genai_types = MagicMock()
    provider.client = MagicMock()
    provider.client.models.generate_content.return_value = SimpleNamespace(text=reply)
    return provider


def _said(caplog: pytest.LogCaptureFixture) -> list[str]:
    assert "zqxj" not in caplog.text and not any(record.exc_info for record in caplog.records)
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]


async def test_a_refusal_by_bedrock_is_logged_by_its_code_and_the_length_of_its_message(
        caplog: pytest.LogCaptureFixture) -> None:
    message = f"Malformed input request: {TYPED} is not allowed"
    refused = ClientError({"Error": {"Code": "ValidationException", "Message": message}}, "InvokeModel")
    with caplog.at_level(logging.DEBUG), pytest.raises(ClientError):
        await _bedrock(refused).generate_content("Describe {what}", {"what": TYPED})
    assert _said(caplog) == [
        f"Bedrock invoke_model failed (ClientError, code=ValidationException, a message of {len(message)} characters)"]


async def test_a_code_from_bedrock_that_is_no_plain_word_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    refused = ClientError({"Error": {"Code": f"{TYPED}!", "Message": ""}}, "InvokeModel")
    with caplog.at_level(logging.DEBUG), pytest.raises(ClientError):
        await _bedrock(refused).generate_content("Describe it", {})
    assert _said(caplog) == ["Bedrock invoke_model failed (ClientError, code=Unknown, a message of 0 characters)"]


async def test_a_reply_from_bedrock_that_cannot_be_read_is_logged_by_its_length(caplog: pytest.LogCaptureFixture) -> None:
    reply = json.dumps({"unexpected": f"The {TYPED} says"}).encode()
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match="Unexpected Bedrock response shape"):
        await _bedrock(reply).generate_content("Describe it", {})
    assert _said(caplog) == [f"Bedrock response parse failed (KeyError); the reply was {len(reply)} bytes"]


async def test_a_quote_extraction_by_bedrock_that_is_no_json_is_logged_by_its_length(
        caplog: pytest.LogCaptureFixture) -> None:
    text = f"Certainly! {TYPED} is the vendor."
    reply = json.dumps({"content": [{"type": "text", "text": text}]}).encode()
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match="Failed to parse extraction response"):
        await _bedrock(reply).extract_quote_data("quote text")
    assert _said(caplog) == [
        f"Failed to parse Bedrock extraction JSON (JSONDecodeError); the reply was {len(text)} characters"]


async def test_a_quote_extraction_by_gemini_that_is_no_json_is_logged_by_the_type_of_its_error(
        caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match="Failed to parse extraction response"):
        await _gemini(f"Certainly! {TYPED} is the vendor.").extract_quote_data("quote text")
    assert _said(caplog) == ["Failed to parse Gemini response as JSON (JSONDecodeError)"]


async def test_a_quote_extraction_by_gemini_that_fails_on_a_value_is_logged_by_the_type_of_its_error(
        caplog: pytest.LogCaptureFixture) -> None:
    """A price that is no number: Python's error quotes it, and it is the model's text."""
    reply = json.dumps({"line_items": [{"description": "x", "unit_price": f"{TYPED}"}]})
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError):
        await _gemini(reply).extract_quote_data("quote text")
    assert _said(caplog) == ["Vertex AI Gemini error during quote extraction (ValueError)"]


async def test_a_quote_extraction_by_ollama_that_fails_is_logged_by_the_type_of_its_error(
        caplog: pytest.LogCaptureFixture) -> None:
    provider = OllamaProvider(base_url="http://ollama.invalid", model="test")
    # _generate is the only method that opens a connection.
    provider._generate = AsyncMock(return_value=f"Certainly! {TYPED} is the vendor.")
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match="Failed to parse extraction response"):
        await provider.extract_quote_data("quote text")
    assert _said(caplog) == ["Failed to parse Ollama response as JSON (JSONDecodeError)"]
    caplog.clear()
    provider._generate = AsyncMock(side_effect=httpx.ConnectError(f"cannot reach http://ollama.invalid/?q={TYPED}"))
    with caplog.at_level(logging.DEBUG), pytest.raises(httpx.ConnectError):
        await provider.extract_quote_data("quote text")
    assert _said(caplog) == ["Ollama API error (ConnectError)"]
