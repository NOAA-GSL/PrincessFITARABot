"""Each provider carries the model's service-or-supply call into ExtractedQuoteData.

The providers build the result field by field from the parsed reply, so a
field the prompt asks for is dropped unless the constructor names it. The
model reply is stubbed; nothing here opens a network connection.
"""
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.llm.bedrock import BedrockProvider
from app.llm.bedrock_adapters import claude
from app.llm.gemini import GeminiProvider
from app.llm.ollama import OllamaProvider

REPLY = json.dumps({
    "vendor_name": "Acme Software",
    "total_amount": 1200.0,
    "line_items": [],
    "requirement_kind": "service",
    "requirement_kind_reason": "Annual subscription.",
})


async def test_bedrock_extraction_keeps_requirement_kind() -> None:
    # Skip __init__: it builds a boto3 client.
    provider = BedrockProvider.__new__(BedrockProvider)
    provider._model_id = "anthropic.claude-test"
    provider._adapter = claude
    provider._client = MagicMock()
    body = json.dumps({"content": [{"type": "text", "text": REPLY}]}).encode()
    provider._client.invoke_model.return_value = {"body": io.BytesIO(body)}

    data = await provider.extract_quote_data("quote text")

    assert data.vendor_name == "Acme Software"
    assert data.requirement_kind == "service"
    assert data.requirement_kind_reason == "Annual subscription."


async def test_gemini_extraction_keeps_requirement_kind() -> None:
    # Skip __init__: it needs Google credentials.
    provider = GeminiProvider.__new__(GeminiProvider)
    provider._model_name = "gemini-test"
    provider.genai_types = MagicMock()
    provider.client = MagicMock()
    provider.client.models.generate_content.return_value = SimpleNamespace(
        text=f"```json\n{REPLY}\n```"
    )

    data = await provider.extract_quote_data("quote text")

    assert data.vendor_name == "Acme Software"
    assert data.requirement_kind == "service"
    assert data.requirement_kind_reason == "Annual subscription."


async def test_ollama_extraction_keeps_requirement_kind() -> None:
    provider = OllamaProvider(base_url="http://ollama.invalid", model="test")
    # _generate is the only method that opens a connection.
    provider._generate = AsyncMock(return_value=REPLY)

    data = await provider.extract_quote_data("quote text")

    assert data.vendor_name == "Acme Software"
    assert data.requirement_kind == "service"
    assert data.requirement_kind_reason == "Annual subscription."
