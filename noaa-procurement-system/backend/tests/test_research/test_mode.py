"""Tests for resolving the effective research mode."""
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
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
