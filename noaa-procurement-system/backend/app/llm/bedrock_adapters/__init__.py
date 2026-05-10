"""Bedrock model-family adapter registry.

Maps a Bedrock model_id prefix to the adapter module that knows how to
build the InvokeModel request body and parse the response. Add new
families by writing a new adapter module and registering it here — the
BedrockProvider class needs no changes.
"""
from types import ModuleType

from app.llm.bedrock_adapters import claude, llama, nova

# Order is significant only if any prefixes overlap. Currently they don't,
# but iterating a list (rather than a dict) makes that easy to manage if a
# narrower prefix is ever added (e.g. "us.anthropic.").
_ADAPTERS: list[tuple[str, ModuleType]] = [
    ("anthropic.",   claude),
    ("amazon.nova-", nova),
    ("meta.llama",   llama),
]


# AWS cross-region inference profile prefixes. When set, the model_id is
# prefixed with one of these tokens (e.g. "us.anthropic.claude-...")
# and the bare family prefix follows. Strip these before matching against
# the family registry so both bare model IDs and inference-profile IDs
# resolve to the same adapter.
_REGIONAL_PREFIXES = ("us.", "eu.", "apac.")


def resolve_adapter(model_id: str) -> ModuleType | None:
    """Return the adapter module that handles `model_id`, or None if unknown.

    Accepts both bare model IDs (e.g. ``anthropic.claude-sonnet-4-...``)
    and cross-region inference profile IDs (e.g.
    ``us.anthropic.claude-sonnet-4-...``). Newer Anthropic models on
    Bedrock require the inference-profile form for on-demand throughput.
    """
    base_id = model_id
    for region_prefix in _REGIONAL_PREFIXES:
        if model_id.startswith(region_prefix):
            base_id = model_id[len(region_prefix):]
            break
    for prefix, adapter in _ADAPTERS:
        if base_id.startswith(prefix):
            return adapter
    return None


def known_prefixes() -> list[str]:
    """Return the list of registered prefixes (for error messages)."""
    return [prefix for prefix, _ in _ADAPTERS]
