"""What startup warns about: a trusted identity header, a service token too short to be used, a SAM.gov key
about to expire."""
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import EXAMPLE_DEFAULTS_IN_USE, app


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


# No token here is a letter or a word that a startup message of another kind could hold: the
# test looks for the token in everything logged, and the defaults in use decide what else is said.
@pytest.mark.parametrize("setting", ["hunter2-is-too-short", "  hunter2-is-too-short\n", "Zq7", "z" * 31])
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


@pytest.mark.parametrize("name", ["httpx", "httpcore", "httpx2", "httpcore2"])
def test_the_http_client_logs_warnings_only_so_that_no_address_asked_for_is_logged(name: str) -> None:
    """httpx logs each request's address at INFO, and an address can carry what was asked (a vendor's name)."""
    assert app is not None                      # the application's module sets the levels where it sets up logging
    assert logging.getLogger(name).level == logging.WARNING
    assert not logging.getLogger(name).isEnabledFor(logging.INFO)


EXAMPLE_DEFAULTS = EXAMPLE_DEFAULTS_IN_USE


def _defaults_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "app.main" and "defaults" in r.getMessage()]


def _set_defaults(path: Path, change) -> None:
    import json

    from app import defaults
    settings = json.loads(path.read_text())
    change(settings)
    path.write_text(json.dumps(settings))
    defaults.invalidate_cache()


def _real(settings: dict) -> None:
    """An office's own values in every place the example has a placeholder; the example's comments stay."""
    settings["office"].update(name="NOAA Tidewater Research Laboratory", abbreviation="TRL", fisma_id="NOAA8888")
    for contact in settings["contacts"].values():
        if isinstance(contact, dict):
            contact.update(name="Ignatius Wolfram", phone="757-555-0100", email="ignatius.wolfram@noaa.gov")
    settings["iaa_attachment_b"].update(
        poc_name="Hortensia Quill", poc_email="hortensia.quill@noaa.gov", ppa_title="Tidewater Research",
        statutory_requirement="15 U.S.C. 313", maintain_improve_operations="It keeps the tide gauges running.")


def test_the_example_holds_a_comment_with_angle_brackets_that_an_office_s_own_copy_keeps() -> None:
    """Else the test of no warning for an office's own defaults would not see that comments are passed over."""
    import json
    example = json.loads((Path(__file__).resolve().parents[4] / "defaults.example.json").read_text())
    assert "<line_office>/<abbreviation>" in example["office"]["_comment"]


def test_one_warning_at_startup_when_the_defaults_are_still_the_example_s(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    found = _defaults_warnings(caplog)
    assert len(found) == 1 and found[0].levelno == logging.WARNING
    assert found[0].getMessage() == EXAMPLE_DEFAULTS
    assert EXAMPLE_DEFAULTS == (
        "The defaults in use hold what looks like placeholders of the example (text in angle brackets such as <...>, "
        "XXX-XXX-XXXX, or a name that is the one in defaults.example.json) among the office, the contacts or the "
        "IAA Attachment B settings: forms can carry that text as it stands until it is replaced in a defaults.json "
        "at the repository root. An intake made before then keeps the office's name and the contact it was made "
        "with.")
    # No value of the defaults is in the log. (The sentence itself says "XXX-XXX-XXXX", as the kind of text it
    # looks for: that is in the log once, whatever the defaults hold.)
    for value in ("YOUR-LAB-NAME", "First Last", "first.last", "Your lab", "NOAA<"):
        assert value not in caplog.text
    assert caplog.text.count("XXX-XXX-XXXX") == 1


def test_the_example_is_what_is_in_use_when_there_is_no_defaults_file_at_all(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    from app import defaults
    example_defaults.unlink()
    defaults.invalidate_cache()
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert len(_defaults_warnings(caplog)) == 1


@pytest.mark.parametrize(("section", "key", "left"), [
    ("office", "name", "NOAA <YOUR-LAB-NAME>"), ("contacts", "isso.name", "First Last"),
    ("iaa_attachment_b", "poc_name", "First Last"),
    # Placeholders the example holds in other places than the names.
    ("office", "abbreviation", "<XXX>"), ("office", "fisma_id", "NOAA<XXXX>"),
    ("contacts", "itso.phone", "XXX-XXX-XXXX"), ("contacts", "task_manager.phone", "Call XXX-XXX-XXXX ext. 2"),
    ("iaa_attachment_b", "ppa_title", "<Your lab's PPA title>"),
    ("iaa_attachment_b", "statutory_requirement", "<Your lab's authorizing statute, including citation>"),
    ("iaa_attachment_b", "maintain_improve_operations",
     "<Your lab's standard 'maintain or improve operations' justification paragraph>"),
    # Anywhere under the three, however deep, and in a list.
    ("contacts", "isso.deputies", [{"name": "Petra Vane", "phone": "XXX-XXX-XXXX"}]),
    ("office", "also", {"known_as": ["TRL", "<XXX>"]}),
])
def test_a_warning_when_one_placeholder_of_the_example_is_left(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture, section: str, key: str,
        left: object) -> None:
    def change(settings: dict) -> None:
        _real(settings)
        at = settings[section]
        *above, last = key.split(".")
        for name in above:
            at = at[name]
        at[last] = left

    _set_defaults(example_defaults, change)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    [found] = _defaults_warnings(caplog)
    assert found.getMessage() == EXAMPLE_DEFAULTS
    for value in ("YOUR-LAB-NAME", "First Last", "Your lab", "Petra", "Tidewater", "Wolfram", "ext. 2"):
        assert value not in caplog.text


@pytest.mark.parametrize(("section", "key", "value"), [
    ("office", "name", "NOAA Tide < Wave Laboratory"), ("office", "name", "NOAA Tide > Wave Laboratory"),
    ("office", "name", "NOAA Tide <> Laboratory"), ("contacts", "isso.phone", "XXX-XXX-XXX"),
    ("contacts", "isso.name", "First Lastname"), ("iaa_attachment_b", "ppa_title", "Less > more < most"),
])
def test_no_warning_for_text_that_only_resembles_a_placeholder(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture, section: str, key: str,
        value: str) -> None:
    def change(settings: dict) -> None:
        _real(settings)
        at = settings[section]
        *above, last = key.split(".")
        for name in above:
            at = at[name]
        at[last] = value

    _set_defaults(example_defaults, change)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _defaults_warnings(caplog) == []


def test_no_warning_for_a_placeholder_outside_the_three_sections_or_in_a_comment(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    def change(settings: dict) -> None:
        _real(settings)
        settings["_comment"] = "Copy <this> and call XXX-XXX-XXXX."
        settings["contacts"]["isso"]["_comment"] = "First Last, <name>, XXX-XXX-XXXX"
        settings["itia"]["_note"] = "<number>"

    _set_defaults(example_defaults, change)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _defaults_warnings(caplog) == []


def test_an_empty_defaults_file_is_not_the_example_and_is_not_said_to_hold_its_placeholders(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A defaults.json of {} is what is read, with nothing in it: the example's values are not used in its place."""
    from app import defaults
    example_defaults.write_text("{}")
    defaults.invalidate_cache()
    assert defaults.office().get("name") is None and defaults.contacts() == {}
    assert defaults.holds_example_placeholders() is False
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _defaults_warnings(caplog) == []


def test_no_warning_about_the_defaults_when_they_are_an_office_s_own(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    _set_defaults(example_defaults, _real)
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    assert _defaults_warnings(caplog) == []


def test_defaults_that_cannot_be_read_do_not_stop_the_application_and_are_said_by_the_type_of_the_error(
        temp_output_dir: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    from app import defaults
    example_defaults.write_text('{"office": {"name": "Secret Lab zqxj"')
    defaults.invalidate_cache()
    with caplog.at_level(logging.DEBUG), TestClient(app):
        pass
    [found] = _defaults_warnings(caplog)
    assert found.getMessage() == "The defaults could not be checked at startup (JSONDecodeError)"
    assert "zqxj" not in caplog.text

