"""Anthropic Claude on Bedrock — Messages API request/response shape.

Bedrock's Anthropic model family uses the same Messages-API JSON shape as
the direct Anthropic API, with one Bedrock-specific field
(`anthropic_version`) and no top-level model ID (Bedrock infers that from
the URL).
"""
from typing import Any


def build_request(prompt: str, max_tokens: int) -> dict[str, Any]:
    return {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": max_tokens,
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": prompt}]}
        ],
    }


def parse_response(body: dict[str, Any]) -> str:
    return body["content"][0]["text"]
