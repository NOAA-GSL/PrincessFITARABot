"""Suggest PSC, NAICS and salient characteristics for an intake."""
import logging

from app.llm.base import LLMProvider
from app.llm.factory import LLMProviderError, get_cached_llm_provider

logger = logging.getLogger(__name__)


def get_provider() -> LLMProvider | None:
    """The configured LLM provider, or None when it cannot start."""
    try:
        return get_cached_llm_provider()
    except LLMProviderError as e:
        logger.warning("LLM provider unavailable, no sourcing suggestions: %s", e)
        return None
