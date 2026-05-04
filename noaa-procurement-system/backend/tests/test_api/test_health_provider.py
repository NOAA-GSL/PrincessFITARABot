"""Health endpoint must surface llm_provider for the Settings About card."""
from fastapi.testclient import TestClient


def test_health_includes_llm_provider(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert "llm_provider" in body
    assert body["llm_provider"] in {"anthropic", "gemini", "ollama"}


def test_health_ready_includes_llm_provider(client: TestClient) -> None:
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert "llm_provider" in body
    assert body["llm_provider"] in {"anthropic", "gemini", "ollama"}
