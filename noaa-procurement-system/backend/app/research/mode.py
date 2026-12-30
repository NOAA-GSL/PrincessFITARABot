"""Which kind of price research this deployment can do."""
import logging
from functools import lru_cache
from typing import Literal

from app.config import get_settings
from app.llm.factory import LLMProviderError, get_cached_llm_provider
from app.log_detail import error_detail

logger = logging.getLogger(__name__)

ResearchMode = Literal["agent", "manual"]


@lru_cache
def _provider_supports_search() -> bool:
    # Cached, failure included: the health probe asks every few seconds and a
    # provider that cannot start should not be retried each time.
    try:
        return get_cached_llm_provider().supports_search
    except LLMProviderError as e:
        # By its type: the error's text says how the provider was set up.
        logger.warning("LLM provider unavailable, price research is manual (%s)", error_detail(e))
        return False


def effective_research_mode() -> ResearchMode:
    """``agent`` when research is switched on and the provider can search."""
    if get_settings().RESEARCH_MODE != "agent":
        return "manual"
    return "agent" if _provider_supports_search() else "manual"
