"""Who is signed in, and what they may see."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import identity
from app.config import get_settings


def _request(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw})


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, temp_output_dir: Path):
    s = get_settings()
    monkeypatch.setattr(s, "IDENTITY_HEADER", "X-User")
    monkeypatch.setattr(s, "ADMIN_EMAILS", ["Admin@noaa.gov"])
    return s


def test_identity_is_off_by_default() -> None:
    s = get_settings()
    assert s.IDENTITY_HEADER is None and s.SERVICE_API_TOKEN is None
    # Whatever the developer's environment or .env sets, tests start from the single-user defaults.
    assert s.ADMIN_EMAILS == [] and s.RETURN_URL_PREFIX is None
    assert identity.current_user(_request({}), s) is None
    assert identity.can_access({"owner_email": "a@noaa.gov"}, None, s) is True


def test_header_is_read_and_normalised(settings) -> None:
    assert identity.current_user(_request({"X-User": " Ann@NOAA.gov "}), settings) == "ann@noaa.gov"


def test_missing_header_is_401_when_identity_is_on(settings) -> None:
    with pytest.raises(HTTPException) as e:
        identity.current_user(_request({}), settings)
    assert e.value.status_code == 401


def test_owner_and_admin_may_see_others_may_not(settings) -> None:
    record = {"owner_email": "ann@noaa.gov"}
    assert identity.can_access(record, "ann@noaa.gov", settings)
    assert identity.can_access(record, "admin@noaa.gov", settings)
    assert not identity.can_access(record, "bob@noaa.gov", settings)
    assert not identity.can_access({}, "bob@noaa.gov", settings)          # no owner: admins only
    assert identity.can_access({}, "admin@noaa.gov", settings)


def test_a_stored_owner_is_compared_as_the_header_is_read(settings) -> None:
    """Owners are also written by the service API and by hand, not only from the header."""
    record = {"owner_email": "  Ann@NOAA.gov "}
    assert identity.owner_of(record) == "ann@noaa.gov"
    assert identity.can_access(record, "ann@noaa.gov", settings)
    assert not identity.can_access(record, "bob@noaa.gov", settings)
    for nobody in ({"owner_email": "  "}, {"owner_email": None}, {"owner_email": 7}, {}, None, []):
        assert identity.owner_of(nobody) is None
        assert not identity.can_access(nobody, "bob@noaa.gov", settings)
        assert not identity.can_access(nobody, "", settings)


def test_guard_intake_hides_other_peoples_intakes(settings, temp_output_dir: Path) -> None:
    """The guard answers with the route's own "not found", for someone else's intake and a missing one alike."""
    (temp_output_dir / "sessions" / "intake-A.json").write_text(json.dumps({"id": "A", "owner_email": "ann@noaa.gov"}))
    identity.guard_intake("A", "ann@noaa.gov", settings, "Nothing called A")
    identity.guard_intake("A", "admin@noaa.gov", settings, "Nothing called A")
    identity.guard_intake("missing", "admin@noaa.gov", settings, "x")      # the route reports its own 404
    for intake_id in ("A", "missing"):
        with pytest.raises(HTTPException) as e:
            identity.guard_intake(intake_id, "bob@noaa.gov", settings, f"Nothing called {intake_id}")
        assert (e.value.status_code, e.value.detail) == (404, f"Nothing called {intake_id}")


def test_guards_check_nothing_when_identity_is_off(temp_output_dir: Path) -> None:
    s = get_settings()
    (temp_output_dir / "sessions" / "intake-A.json").write_text(json.dumps({"id": "A", "owner_email": "ann@noaa.gov"}))
    identity.guard_intake("A", None, s, "x")
    identity.guard_intake("missing", None, s, "x")
    identity.guard_quote("missing", None, s, "x")
    identity.guard_package("pkg-missing", None, s, "x")
