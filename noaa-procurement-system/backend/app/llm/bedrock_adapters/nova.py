"""Amazon Nova on Bedrock — Converse-style request/response shape.

Nova uses an inferenceConfig block for generation params and nests the
model's reply under output.message.content[].text.
"""
from typing import Any


def build_request(prompt: str, max_tokens: int) -> dict[str, Any]:
    return {
        "messages": [{"role": "user", "content": [{"text": prompt}]}],
        "inferenceConfig": {"maxTokens": max_tokens},
    }


def parse_response(body: dict[str, Any]) -> str:
    return body["output"]["message"]["content"][0]["text"]
