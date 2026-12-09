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
    (temp_output_dir / "sessions" / "intake-A.json").write_text(json.dumps({"id": "A", "owner_email": "ann@noaa.gov"}))
    identity.guard_intake("A", "ann@noaa.gov", settings)
    identity.guard_intake("missing", "bob@noaa.gov", settings)             # the route reports its own 404
    with pytest.raises(HTTPException) as e:
        identity.guard_intake("A", "bob@noaa.gov", settings)
    assert e.value.status_code == 404
