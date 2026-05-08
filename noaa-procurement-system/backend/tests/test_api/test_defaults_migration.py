"""Tests for defaults auto-migration: derive_abbreviation + load_defaults backfill."""
import json
from pathlib import Path

import pytest


@pytest.mark.parametrize("name,expected", [
    ("NOAA Global Systems Laboratory", "GSL"),
    ("Atlantic Oceanographic and Meteorological Laboratory", "AOML"),
    ("Pacific Marine Environmental Laboratory", "PMEL"),
    ("National Severe Storms Laboratory", "NSSL"),
    ("Geophysical Fluid Dynamics Laboratory", "GFDL"),
    ("Earth System Research Laboratories", "ESRL"),
    ("Office of Science and Technology", "OST"),
    ("NOAA", ""),  # only-skipped-words -> empty
    ("", ""),
    ("   ", ""),
    ("Single", "S"),
    ("Air Resources Laboratory", "ARL"),
])
def test_derive_abbreviation_table(name: str, expected: str) -> None:
    from app.defaults import derive_abbreviation
    assert derive_abbreviation(name) == expected


@pytest.fixture
def temp_repo_with_legacy_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with a defaults.json missing both new fields."""
    from app import defaults as defaults_module

    legacy = {
        "office": {
            "name": "NOAA Global Systems Laboratory",
            "line_office": "OAR/ GSL",
            "fisma_id": "NOAA3500",
        },
        "contacts": {
            "task_manager": {"name": "TM", "phone": "303-555-1212", "email": "tm@noaa.gov"},
            "requisitioner": {"name": "RQ", "phone": "303-555-1213", "email": "rq@noaa.gov"},
            "other_poc": {"name": "OP", "phone": "303-555-1214", "email": "op@noaa.gov"},
        },
        "iaa_attachment_b": {
            "poc_name": "PN", "poc_email": "pn@noaa.gov", "ppa_title": "T",
            "fy25_carryover": "No", "bil_ira_funds": "No",
            "solicitation_procedures": "SIMPLIFIED ACQUISITION",
            "protech_nmits": "No",
            "statutory_requirement": "S", "maintain_improve_operations": "M",
        },
        "itia": {"default_number": "ITIA-0-26-0001", "threshold_usd": 150000},
    }
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "defaults.json").write_text(json.dumps(legacy))
    (repo / "defaults.example.json").write_text(json.dumps(legacy))

    monkeypatch.setattr(defaults_module, "_repo_root", lambda: repo)
    defaults_module.invalidate_cache()
    yield repo
    defaults_module.invalidate_cache()


def test_load_defaults_injects_missing_abbreviation(temp_repo_with_legacy_defaults: Path) -> None:
    from app.defaults import load_defaults

    loaded = load_defaults()
    assert loaded["office"]["abbreviation"] == "GSL"


def test_load_defaults_injects_missing_titles(temp_repo_with_legacy_defaults: Path) -> None:
    from app.defaults import load_defaults

    loaded = load_defaults()
    for role in ("task_manager", "requisitioner", "other_poc"):
        assert loaded["contacts"][role]["title"] == ""


def test_load_defaults_writes_migrated_back_to_disk(temp_repo_with_legacy_defaults: Path) -> None:
    from app.defaults import load_defaults

    load_defaults()
    on_disk = json.loads((temp_repo_with_legacy_defaults / "defaults.json").read_text())
    assert on_disk["office"]["abbreviation"] == "GSL"
    assert on_disk["contacts"]["task_manager"]["title"] == ""


def test_load_defaults_preserves_existing_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Don't overwrite an explicitly-set abbreviation, even if it differs from the derived value."""
    from app import defaults as defaults_module

    repo = tmp_path / "repo"
    repo.mkdir()
    blob = {
        "office": {
            "name": "NOAA Global Systems Laboratory",
            "abbreviation": "MyCustomAcronym",
            "line_office": "OAR/ GSL", "fisma_id": "NOAA3500",
        },
        "contacts": {
            "task_manager": {"name": "TM", "title": "Lead", "phone": "303-555-1212", "email": "tm@noaa.gov"},
            "requisitioner": {"name": "RQ", "title": "Buyer", "phone": "303-555-1213", "email": "rq@noaa.gov"},
            "other_poc": {"name": "OP", "title": "Backup", "phone": "303-555-1214", "email": "op@noaa.gov"},
        },
        "iaa_attachment_b": {
            "poc_name": "PN", "poc_email": "pn@noaa.gov", "ppa_title": "T",
            "fy25_carryover": "No", "bil_ira_funds": "No",
            "solicitation_procedures": "SIMPLIFIED ACQUISITION", "protech_nmits": "No",
            "statutory_requirement": "S", "maintain_improve_operations": "M",
        },
        "itia": {"default_number": "ITIA-0-26-0001", "threshold_usd": 150000},
    }
    (repo / "defaults.json").write_text(json.dumps(blob))
    (repo / "defaults.example.json").write_text(json.dumps(blob))

    monkeypatch.setattr(defaults_module, "_repo_root", lambda: repo)
    defaults_module.invalidate_cache()

    loaded = defaults_module.load_defaults()
    assert loaded["office"]["abbreviation"] == "MyCustomAcronym"
    assert loaded["contacts"]["task_manager"]["title"] == "Lead"


def test_load_defaults_survives_unwriteable_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If we can't write the migrated dict back, in-memory result still has the new fields,
    AND the on-disk file is unchanged. Uses a forced PermissionError so the test is
    portable across UIDs (chmod-based read-only doesn't work as root)."""
    from app import defaults as defaults_module

    repo = tmp_path / "repo"
    repo.mkdir()
    blob = {
        "office": {"name": "NOAA Test Lab", "line_office": "OAR/X", "fisma_id": "NOAA0001"},
        "contacts": {
            "task_manager": {"name": "TM", "phone": "303-555-1212", "email": "tm@noaa.gov"},
            "requisitioner": {"name": "RQ", "phone": "303-555-1213", "email": "rq@noaa.gov"},
            "other_poc": {"name": "OP", "phone": "303-555-1214", "email": "op@noaa.gov"},
        },
        "iaa_attachment_b": {
            "poc_name": "PN", "poc_email": "pn@noaa.gov", "ppa_title": "T",
            "fy25_carryover": "No", "bil_ira_funds": "No",
            "solicitation_procedures": "SIMPLIFIED ACQUISITION", "protech_nmits": "No",
            "statutory_requirement": "S", "maintain_improve_operations": "M",
        },
        "itia": {"default_number": "ITIA-0-26-0001", "threshold_usd": 150000},
    }
    target = repo / "defaults.json"
    pre_disk_bytes = json.dumps(blob)
    target.write_text(pre_disk_bytes)

    monkeypatch.setattr(defaults_module, "_repo_root", lambda: repo)
    defaults_module.invalidate_cache()

    # Force the persist-back step in load_defaults() to fail. Patch the bound
    # method on the actual file Path so we exercise the OSError branch.
    real_write = Path.write_text

    def _fail_write(self: Path, *args, **kwargs):
        if self == target:
            raise PermissionError("simulated read-only fs")
        return real_write(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", _fail_write)

    loaded = defaults_module.load_defaults()
    # In-memory migrated dict is correct ("noaa" is in _SKIP_WORDS, so "NOAA Test Lab" -> "TL").
    assert loaded["office"]["abbreviation"] == "TL"
    for role in ("task_manager", "requisitioner", "other_poc"):
        assert loaded["contacts"][role]["title"] == ""

    # And — crucially — the on-disk file was NOT updated, because the write raised.
    assert target.read_text() == pre_disk_bytes
