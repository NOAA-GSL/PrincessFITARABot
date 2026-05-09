"""Meta Llama on Bedrock — prompt-template request/response shape.

Llama 3 / 3.1 / 3.2 Instruct on Bedrock expects the chat-completion
template wrapped around the user prompt; otherwise the model treats
the prompt as raw text and rambles. Temperature is fixed at 0.2 to
match the deterministic-extraction posture of the other providers.
"""
from typing import Any

_TEMPLATE = (
    "<|begin_of_text|>"
    "<|start_header_id|>user<|end_header_id|>\n\n"
    "{prompt}"
    "<|eot_id|>"
    "<|start_header_id|>assistant<|end_header_id|>\n\n"
)


def build_request(prompt: str, max_tokens: int) -> dict[str, Any]:
    return {
        "prompt": _TEMPLATE.format(prompt=prompt),
        "max_gen_len": max_tokens,
        "temperature": 0.2,
    }


def parse_response(body: dict[str, Any]) -> str:
    return body["generation"]
