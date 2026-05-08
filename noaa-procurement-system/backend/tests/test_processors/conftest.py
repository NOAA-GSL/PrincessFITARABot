"""Shared fixtures for form_filler portability tests.

Each test gets a non-GSL `defaults.json` so we can verify the fillers
substitute per-team values rather than the original GSL hardcoding.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


NON_GSL_DEFAULTS: dict[str, Any] = {
    "office": {
        "name": "NOAA Atlantic Oceanographic and Meteorological Laboratory",
        "abbreviation": "AOML",
        "line_office": "OAR/AOML",
        "fisma_id": "NOAA9999",
    },
    "contacts": {
        "task_manager":  {"name": "Alice Tester", "title": "Lead PM",  "phone": "305-555-0101", "email": "alice@noaa.gov"},
        "requisitioner": {"name": "Bob Buyer",    "title": "Buyer",    "phone": "305-555-0102", "email": "bob@noaa.gov"},
        "other_poc":     {"name": "Carol Other",  "title": "Backup",   "phone": "305-555-0103", "email": "carol@noaa.gov"},
    },
    "iaa_attachment_b": {
        "poc_name": "Dave POC",
        "poc_email": "dave@noaa.gov",
        "ppa_title": "AOML PPA Title",
        "fy25_carryover": "No",
        "bil_ira_funds": "No",
        "solicitation_procedures": "SIMPLIFIED ACQUISITION",
        "protech_nmits": "No",
        "statutory_requirement": "AOML statutory requirement.",
        "maintain_improve_operations": "AOML maintain/improve paragraph.",
    },
    "itia": {"default_number": "ITIA-AOML-26-0001", "threshold_usd": 150000},
}


@pytest.fixture
def aoml_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make `app.defaults` return AOML config instead of the local GSL one."""
    from app import defaults as defaults_module

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "defaults.json").write_text(json.dumps(NON_GSL_DEFAULTS))
    (repo / "defaults.example.json").write_text(json.dumps(NON_GSL_DEFAULTS))

    monkeypatch.setattr(defaults_module, "_repo_root", lambda: repo)
    defaults_module.invalidate_cache()
    yield repo
    defaults_module.invalidate_cache()


@pytest.fixture
def real_templates_dir() -> Path:
    """Path to the runtime templates directory (post-Task-1 rename)."""
    return Path(__file__).resolve().parents[2] / "templates"


@pytest.fixture
def filler_factory(tmp_path: Path, real_templates_dir: Path):
    """Build a NOAAFormFiller against a tmp output dir using real templates.

    Note: NOAAFormFiller.__init__ takes (intake_data, output_dir, templates_dir).
    req_num is derived internally from intake_data.get("requisition_number", "UNKNOWN").
    """
    from app.processors.form_filler import NOAAFormFiller

    def _make(intake: dict[str, Any]) -> NOAAFormFiller:
        out = tmp_path / "out"
        out.mkdir(exist_ok=True)
        return NOAAFormFiller(
            intake_data=intake,
            output_dir=out,
            templates_dir=real_templates_dir,
        )

    return _make
