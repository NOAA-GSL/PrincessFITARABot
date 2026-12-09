"""Starting with IDENTITY_HEADER set says, once, that the header is trusted as given."""
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def _proxy_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "app.main" and "proxy" in r.getMessage()]


def test_a_warning_when_the_identity_header_is_set(
    temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(get_settings(), "IDENTITY_HEADER", "X-User")
    with caplog.at_level(logging.INFO), TestClient(app):
        pass
    found = _proxy_warnings(caplog)
    assert len(found) == 1 and found[0].levelno == logging.WARNING
    message = found[0].getMessage()
    assert "trusted as given" in message and "only through the sign-in proxy" in message


def test_no_warning_without_it(temp_output_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), TestClient(app):
        pass
    assert _proxy_warnings(caplog) == []
