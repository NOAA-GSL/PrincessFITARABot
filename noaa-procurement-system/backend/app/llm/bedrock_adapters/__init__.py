"""Bedrock model-family adapter registry.

Maps a Bedrock model_id prefix to the adapter module that knows how to
build the InvokeModel request body and parse the response. Add new
families by writing a new adapter module and registering it here — the
BedrockProvider class needs no changes.
"""
from types import ModuleType
from typing import Optional

from app.llm.bedrock_adapters import claude, llama, nova

# Order is significant only if any prefixes overlap. Currently they don't,
# but iterating a list (rather than a dict) makes that easy to manage if a
# narrower prefix is ever added (e.g. "us.anthropic.").
_ADAPTERS: list[tuple[str, ModuleType]] = [
    ("anthropic.",   claude),
    ("amazon.nova-", nova),
    ("meta.llama",   llama),
]


def resolve_adapter(model_id: str) -> Optional[ModuleType]:
    """Return the adapter module that handles `model_id`, or None if unknown."""
    for prefix, adapter in _ADAPTERS:
        if model_id.startswith(prefix):
            return adapter
    return None


def known_prefixes() -> list[str]:
    """Return the list of registered prefixes (for error messages)."""
    return [prefix for prefix, _ in _ADAPTERS]
