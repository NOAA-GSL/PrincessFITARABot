"""What startup warns about: a trusted identity header, a service token too short to be used, a SAM.gov key
about to expire."""
import re
import logging
from datetime import UTC, datetime, timedelta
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


def _token_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if "SERVICE_API_TOKEN" in r.getMessage()]


@pytest.mark.parametrize("setting", ["hunter2-is-too-short", "  hunter2-is-too-short\n", "x", "z" * 31])
def test_a_warning_when_the_service_token_is_too_short_to_use(
    temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, setting: str
) -> None:
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", setting)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    found = _token_warnings(caplog)
    assert len(found) == 1 and found[0].levelno == logging.WARNING and found[0].name == "app.main"
    message = found[0].getMessage()
    assert "32 characters" in message and "off" in message
    # Neither the token nor how long it is: the only number is the length that is needed.
    assert setting.strip() not in caplog.text
    assert re.findall(r"\d+", message) == ["32"]
    assert setting.strip() not in " ".join(str(a) for r in caplog.records for a in (r.args or ()))


@pytest.mark.parametrize("setting", [None, "", "   ", "\n", "k" * 32, "a-long-enough-token-0123456789-abcdefgh\n"])
def test_no_token_warning_when_it_is_unset_blank_or_long_enough(
    temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, setting: str | None
) -> None:
    monkeypatch.setattr(get_settings(), "SERVICE_API_TOKEN", setting)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _token_warnings(caplog) == []
    assert not setting or not setting.strip() or setting.strip() not in caplog.text


def _key_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if "SAM" in r.getMessage()]


@pytest.mark.parametrize(("days_off", "said"), [(14, "expiring"), (0, "expiring"), (-1, "having expired"),
                                                (-400, "having expired")])
def test_a_warning_when_the_sam_key_is_within_fourteen_days_of_its_expiry_or_past_it(
    temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, days_off: int, said: str
) -> None:
    day = datetime.now(UTC).date() + timedelta(days=days_off)
    monkeypatch.setattr(get_settings(), "SAM_API_KEY", "a-sam-key-that-is-nobodys")
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", day)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    found = _key_warnings(caplog)
    assert len(found) == 1 and found[0].levelno == logging.WARNING and found[0].name == "app.main"
    assert found[0].getMessage() == (
        f"The SAM.gov API key is recorded as {said} on {day.isoformat()} (SAM_API_KEY_EXPIRES): it needs renewing.")
    assert "a-sam-key-that-is-nobodys" not in caplog.text


@pytest.mark.parametrize("days_off", [None, 15, 400])
def test_no_warning_about_the_sam_key_without_an_expiry_date_or_well_before_it(
    temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, days_off: int | None
) -> None:
    day = None if days_off is None else datetime.now(UTC).date() + timedelta(days=days_off)
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", day)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _key_warnings(caplog) == []


@pytest.mark.parametrize("key", [None, ""])
@pytest.mark.parametrize("days_off", [14, 0, -1])
def test_no_warning_about_the_expiry_of_a_sam_key_that_is_not_set(
    temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, days_off: int,
    key: str | None
) -> None:
    """A date left in the settings with no key beside it is the date of no key."""
    monkeypatch.setattr(get_settings(), "SAM_API_KEY", key)
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", datetime.now(UTC).date() + timedelta(days=days_off))
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _key_warnings(caplog) == []


@pytest.mark.parametrize("name", ["httpx", "httpcore"])
def test_the_http_client_logs_warnings_only_so_that_no_address_asked_for_is_logged(name: str) -> None:
    """httpx logs each request's address at INFO, and an address can carry what was asked (a vendor's name)."""
    assert app is not None                      # the application's module sets the levels where it sets up logging
    assert logging.getLogger(name).level == logging.WARNING
    assert not logging.getLogger(name).isEnabledFor(logging.INFO)
