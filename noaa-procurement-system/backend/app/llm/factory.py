"""LLM Provider factory for runtime provider selection."""
import logging
from functools import lru_cache
from typing import Optional

from app.llm.base import LLMProvider
from app.config import get_settings

logger = logging.getLogger(__name__)


class LLMProviderError(Exception):
    """Raised when LLM provider cannot be initialized."""
    pass


def get_llm_provider(provider: Optional[str] = None) -> LLMProvider:
    """Get LLM provider instance based on configuration.

    Args:
        provider: Override provider name. If None, uses LLM_PROVIDER from settings.

    Returns:
        Configured LLMProvider instance.

    Raises:
        LLMProviderError: If provider cannot be initialized.

    Usage:
        # Use configured provider (from LLM_PROVIDER env var)
        llm = get_llm_provider()

        # Override provider
        llm = get_llm_provider("anthropic")
        llm = get_llm_provider("gemini")
        llm = get_llm_provider("ollama")
    """
    settings = get_settings()
    provider_name = provider or settings.LLM_PROVIDER

    logger.info(f"Initializing LLM provider: {provider_name}")

    try:
        if provider_name == "anthropic":
            from app.llm.anthropic import AnthropicProvider

            if not settings.ANTHROPIC_API_KEY:
                raise LLMProviderError("ANTHROPIC_API_KEY not configured")

            return AnthropicProvider(
                api_key=settings.ANTHROPIC_API_KEY,
                model=settings.ANTHROPIC_MODEL,
            )

        elif provider_name == "gemini":
            from app.llm.gemini import GeminiProvider

            if not settings.VERTEX_PROJECT_ID:
                raise LLMProviderError("VERTEX_PROJECT_ID not configured")

            return GeminiProvider(
                project_id=settings.VERTEX_PROJECT_ID,
                location=settings.VERTEX_LOCATION,
                model=settings.GEMINI_MODEL,
            )

        elif provider_name == "ollama":
            from app.llm.ollama import OllamaProvider

            return OllamaProvider(
                base_url=settings.OLLAMA_BASE_URL,
                model=settings.OLLAMA_MODEL,
            )

        else:
            raise LLMProviderError(f"Unknown LLM provider: {provider_name}")

    except ImportError as e:
        raise LLMProviderError(f"Failed to import {provider_name} provider: {e}")
    except Exception as e:
        raise LLMProviderError(f"Failed to initialize {provider_name} provider: {e}")


@lru_cache
def get_cached_llm_provider() -> LLMProvider:
    """Get cached LLM provider instance (singleton pattern)."""
    return get_llm_provider()
