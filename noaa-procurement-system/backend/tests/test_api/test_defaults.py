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


def test_itia_defaults_accepts_valid() -> None:
    from app.models.defaults import ItiaDefaults

    i = ItiaDefaults(default_number="ITIA-0-26-0001", threshold_usd=150000)
    assert i.threshold_usd == 150000


def test_itia_defaults_rejects_empty_default_number() -> None:
    from app.models.defaults import ItiaDefaults

    with pytest.raises(ValidationError):
        ItiaDefaults(default_number="", threshold_usd=150000)


def test_itia_defaults_rejects_negative_threshold() -> None:
    from app.models.defaults import ItiaDefaults

    with pytest.raises(ValidationError):
        ItiaDefaults(default_number="ITIA-0-26-0001", threshold_usd=-1)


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
    assert d.itia.default_number == "ITIA-0-26-0001"
    assert d.itia.threshold_usd == 150000


# ---------------- Route tests ----------------

import shutil


@pytest.fixture
def temp_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the defaults loader at a writeable copy of defaults.example.json."""
    from app import defaults as defaults_module

    repo_root = Path(__file__).resolve().parents[4]
    src = repo_root / "defaults.example.json"
    dst_dir = tmp_path / "repo"
    dst_dir.mkdir()
    # Copy example -> defaults.json (writeable target) AND keep example alongside it
    shutil.copy(src, dst_dir / "defaults.example.json")
    shutil.copy(src, dst_dir / "defaults.json")

    monkeypatch.setattr(defaults_module, "_repo_root", lambda: dst_dir)
    defaults_module.invalidate_cache()
    yield dst_dir / "defaults.json"
    defaults_module.invalidate_cache()


def _valid_payload() -> dict:
    return {
        "office": {"name": "NOAA Test Lab", "line_office": "OAR/GSL", "fisma_id": "NOAA0001"},
        "contacts": {
            "task_manager": {"name": "TM", "phone": "303-555-1212", "email": "tm@noaa.gov"},
            "requisitioner": {"name": "RQ", "phone": "303-555-1213", "email": "rq@noaa.gov"},
            "other_poc": {"name": "OP", "phone": "303-555-1214", "email": "op@noaa.gov"},
            "isso": {"name": "IS", "phone": "303-555-1215", "email": "isso@noaa.gov"},
            "itso": {"name": "IT", "phone": "303-555-1216", "email": "itso@noaa.gov"},
        },
        "iaa_attachment_b": {
            "poc_name": "Jane Doe",
            "poc_email": "jane@noaa.gov",
            "ppa_title": "Test PPA",
            "fy25_carryover": "No",
            "bil_ira_funds": "No",
            "solicitation_procedures": "SIMPLIFIED ACQUISITION",
            "protech_nmits": "No",
            "statutory_requirement": "Stat citation",
            "maintain_improve_operations": "Justification paragraph",
        },
        "itia": {
            "default_number": "ITIA-0-26-0001",
            "threshold_usd": 150000,
        },
    }


def test_get_defaults_returns_modeled_subset_without_comments(
    client: TestClient, temp_defaults: Path
) -> None:
    response = client.get("/api/defaults")
    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"office", "contacts", "iaa_attachment_b", "itia"}
    assert "_comment" not in body
    assert "_comment" not in body["contacts"]
    assert "_comment" not in body["iaa_attachment_b"]
    assert "_comment" not in body["itia"]
    assert set(body["contacts"].keys()) == {"task_manager", "requisitioner", "other_poc", "isso", "itso"}
    assert body["itia"]["default_number"] == "ITIA-0-26-0001"
    assert body["itia"]["threshold_usd"] == 150000


def test_put_defaults_writes_validated_payload(
    client: TestClient, temp_defaults: Path
) -> None:
    payload = _valid_payload()
    response = client.put("/api/defaults", json=payload)
    assert response.status_code == 200

    on_disk = json.loads(temp_defaults.read_text())
    assert on_disk["office"]["name"] == "NOAA Test Lab"
    assert on_disk["contacts"]["task_manager"]["email"] == "tm@noaa.gov"


def test_put_defaults_preserves_unknown_top_level_keys(
    client: TestClient, temp_defaults: Path
) -> None:
    """`deployment` and `_comment` keys must survive a PUT round-trip."""
    pre = json.loads(temp_defaults.read_text())
    pre["deployment"] = {"ingress_host": "procurement.example.noaa.gov"}
    pre["_comment"] = "hello"
    temp_defaults.write_text(json.dumps(pre))

    response = client.put("/api/defaults", json=_valid_payload())
    assert response.status_code == 200

    post = json.loads(temp_defaults.read_text())
    assert post["deployment"] == {"ingress_host": "procurement.example.noaa.gov"}
    assert post["_comment"] == "hello"


def test_put_defaults_rejects_invalid_payload_without_writing(
    client: TestClient, temp_defaults: Path
) -> None:
    pre_bytes = temp_defaults.read_bytes()
    bad = _valid_payload()
    bad["contacts"]["task_manager"]["phone"] = "5551212"  # invalid format
    response = client.put("/api/defaults", json=bad)
    assert response.status_code == 422
    assert temp_defaults.read_bytes() == pre_bytes


def test_get_defaults_backfills_itia_when_missing(
    client: TestClient, temp_defaults: Path
) -> None:
    """Older defaults.json files predate the `itia` block; GET should still return one."""
    from app import defaults as defaults_module

    on_disk = json.loads(temp_defaults.read_text())
    on_disk.pop("itia", None)
    temp_defaults.write_text(json.dumps(on_disk))
    defaults_module.invalidate_cache()

    response = client.get("/api/defaults")
    assert response.status_code == 200
    body = response.json()
    assert body["itia"] == {"default_number": "ITIA-0-26-0001", "threshold_usd": 150000}


def test_put_defaults_invalidates_cache(client: TestClient, temp_defaults: Path) -> None:
    """A subsequent GET reflects the just-PUT values (cache must be cleared)."""
    client.get("/api/defaults")  # warm the cache
    payload = _valid_payload()
    payload["office"]["name"] = "NOAA Refreshed Lab"
    client.put("/api/defaults", json=payload)

    response = client.get("/api/defaults")
    assert response.json()["office"]["name"] == "NOAA Refreshed Lab"


def test_contact_defaults_accepts_title() -> None:
    from app.models.defaults import ContactDefaults

    c = ContactDefaults(name="Jane Doe", title="Project Lead", phone="303-555-1212", email="jane.doe@noaa.gov")
    assert c.title == "Project Lead"


def test_contact_defaults_title_defaults_to_empty() -> None:
    from app.models.defaults import ContactDefaults

    c = ContactDefaults(name="Jane Doe", phone="303-555-1212", email="jane.doe@noaa.gov")
    assert c.title == ""


def test_office_defaults_accepts_abbreviation() -> None:
    from app.models.defaults import OfficeDefaults

    o = OfficeDefaults(name="NOAA Global Systems Laboratory", abbreviation="GSL", line_office="OAR/ GSL", fisma_id="NOAA3500")
    assert o.abbreviation == "GSL"


def test_office_defaults_abbreviation_defaults_to_empty() -> None:
    from app.models.defaults import OfficeDefaults

    o = OfficeDefaults(name="NOAA Global Systems Laboratory", line_office="OAR/ GSL", fisma_id="NOAA3500")
    assert o.abbreviation == ""
