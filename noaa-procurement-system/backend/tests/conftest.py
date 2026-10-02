"""Shared pytest fixtures."""
import shutil
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture(autouse=True)
def manual_research_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run in manual research mode unless they ask for ``agent_mode``.

    Without this the mode would depend on whichever LLM provider the local
    ``.env`` happens to configure. Redirect lookups are switched off as well so
    no test reaches the network.
    """
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "manual")
    monkeypatch.setattr("app.research.findings.resolve_redirect", lambda uri: None)


@pytest.fixture
def temp_output_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Override the OUTPUT_DIR and UPLOAD_DIR settings to temp dirs for the duration of one test."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    (output_dir / "sessions").mkdir()
    (output_dir / "packages").mkdir()
    (output_dir / "uploads").mkdir()
    (output_dir / "quote-analysis").mkdir()

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    settings = get_settings()
    monkeypatch.setattr(settings, "OUTPUT_DIR", str(output_dir))
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    yield output_dir
    shutil.rmtree(output_dir, ignore_errors=True)
    shutil.rmtree(upload_dir, ignore_errors=True)


@pytest.fixture
def client(temp_output_dir: Path) -> TestClient:
    """FastAPI TestClient that uses the temp output dir."""
    return TestClient(app)
