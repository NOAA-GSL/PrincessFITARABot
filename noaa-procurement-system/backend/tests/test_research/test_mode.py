"""Tests for resolving the effective research mode."""
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm.factory import LLMProviderError
from app.research import mode

# The autouse fixture in conftest replaces mode.effective_research_mode, so keep
# the real function to test it.
real_effective_research_mode = mode.effective_research_mode


def test_agent_when_requested_and_the_provider_can_search(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "RESEARCH_MODE", "agent")
    monkeypatch.setattr(mode, "_provider_supports_search", lambda: True)
    assert real_effective_research_mode() == "agent"


def test_manual_when_the_provider_cannot_search(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "RESEARCH_MODE", "agent")
    monkeypatch.setattr(mode, "_provider_supports_search", lambda: False)
    assert real_effective_research_mode() == "manual"


def test_manual_when_research_is_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "RESEARCH_MODE", "off")
    monkeypatch.setattr(mode, "_provider_supports_search", lambda: True)
    assert real_effective_research_mode() == "manual"


def test_health_reports_the_effective_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/api/health").json()["research_mode"] == "manual"
    monkeypatch.setattr(mode, "effective_research_mode", lambda: "agent")
    assert client.get("/api/health").json()["research_mode"] == "agent"


def test_a_provider_that_cannot_start_is_logged_by_the_type_of_its_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Its text says how it was set up: a project, an address, whatever the library says of the credentials."""
    def cannot_start() -> None:
        raise LLMProviderError("Failed to initialize gemini for project secret-project-zqxj")

    monkeypatch.setattr(mode, "get_cached_llm_provider", cannot_start)
    mode._provider_supports_search.cache_clear()
    try:
        assert mode._provider_supports_search() is False
    finally:
        mode._provider_supports_search.cache_clear()
    assert "LLM provider unavailable, price research is manual (LLMProviderError)" in caplog.text
    assert "zqxj" not in caplog.text
