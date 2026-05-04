"""Tests for defaults models, GET /api/defaults, and PUT /api/defaults."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError


# ---------------- Model tests ----------------

def test_contact_defaults_accepts_valid() -> None:
    from app.models.defaults import ContactDefaults

    c = ContactDefaults(name="Jane Doe", phone="303-555-1212", email="jane.doe@noaa.gov")
    assert c.phone == "303-555-1212"


def test_contact_defaults_rejects_bad_phone() -> None:
    from app.models.defaults import ContactDefaults

    with pytest.raises(ValidationError):
        ContactDefaults(name="X", phone="3035551212", email="x@noaa.gov")


def test_contact_defaults_rejects_bad_email() -> None:
    from app.models.defaults import ContactDefaults

    with pytest.raises(ValidationError):
        ContactDefaults(name="X", phone="303-555-1212", email="not-an-email")


def test_iaa_defaults_yes_no_fields_validated() -> None:
    from app.models.defaults import IaaAttachmentBDefaults

    base = {
        "poc_name": "Jane Doe",
        "poc_email": "jane.doe@noaa.gov",
        "ppa_title": "PPA",
        "fy25_carryover": "No",
        "bil_ira_funds": "No",
        "solicitation_procedures": "SIMPLIFIED ACQUISITION",
        "protech_nmits": "No",
        "statutory_requirement": "stuff",
        "maintain_improve_operations": "stuff",
    }

    IaaAttachmentBDefaults(**base)  # ok
    with pytest.raises(ValidationError):
        IaaAttachmentBDefaults(**{**base, "fy25_carryover": "maybe"})


def test_iaa_defaults_solicitation_procedures_enum() -> None:
    from app.models.defaults import IaaAttachmentBDefaults

    base = {
        "poc_name": "Jane Doe",
        "poc_email": "jane.doe@noaa.gov",
        "ppa_title": "PPA",
        "fy25_carryover": "No",
        "bil_ira_funds": "No",
        "solicitation_procedures": "OTHER",
        "protech_nmits": "No",
        "statutory_requirement": "stuff",
        "maintain_improve_operations": "stuff",
    }
    with pytest.raises(ValidationError):
        IaaAttachmentBDefaults(**base)


def test_defaults_root_round_trips_example() -> None:
    """The defaults.example.json (minus _comment keys) round-trips through Defaults."""
    from app.models.defaults import Defaults

    repo_root = Path(__file__).resolve().parents[4]
    with (repo_root / "defaults.example.json").open() as f:
        raw = json.load(f)

    def strip_comments(obj):
        if isinstance(obj, dict):
            return {k: strip_comments(v) for k, v in obj.items() if k != "_comment"}
        return obj

    cleaned = strip_comments(raw)
    # The example uses placeholder values like "First Last" (valid) and
    # "XXX-XXX-XXXX" (invalid phone). Patch the placeholder phones for this test.
    for c in cleaned["contacts"].values():
        c["phone"] = "303-555-1212"
        c["email"] = "first.last@noaa.gov"
    cleaned["iaa_attachment_b"]["poc_email"] = "first.last@noaa.gov"

    d = Defaults(**cleaned)
    assert d.office.name.startswith("NOAA")
    assert "task_manager" in d.contacts
