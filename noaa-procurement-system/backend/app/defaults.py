"""Per-team defaults loader for the backend.

Reads ``defaults.json`` from the repository root. If absent, falls back to
``defaults.example.json`` so the app still starts on a fresh clone (with
placeholder values). See ``defaults.example.json`` at the repo root for the
schema.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    """Walk up until we find the repo root (.git or defaults.example.json)."""
    here = Path(__file__).resolve().parent
    for candidate in [here, *here.parents]:
        if (candidate / ".git").exists() or (candidate / "defaults.example.json").exists():
            return candidate
    return here.parents[3]


_SKIP_WORDS = {"of", "and", "the", "for", "noaa"}


def derive_abbreviation(name: str) -> str:
    """Take the initial capital letter of each significant word in ``name``.

    Skips connectives (``of``, ``and``, ``the``, ``for``) and the ``NOAA`` prefix
    (case-insensitive). Returns an empty string when no significant words remain.

    Examples::

        "NOAA Global Systems Laboratory"                       -> "GSL"
        "Atlantic Oceanographic and Meteorological Laboratory" -> "AOML"
        "Office of Science and Technology"                     -> "OST"
    """
    parts = [p for p in name.split() if p.lower() not in _SKIP_WORDS]
    return "".join(p[0].upper() for p in parts if p)


@lru_cache(maxsize=1)
def load_defaults() -> dict[str, Any]:
    """Load defaults.json (preferred) or defaults.example.json (fallback).

    On load, inject any missing post-v1 keys (``office.abbreviation``,
    ``contacts.<role>.title``) and persist the migrated dict back to
    ``defaults.json`` so the next read is canonical and the user can
    edit derived values in Settings. Failure to write back (e.g. read-only
    filesystem) is logged and ignored — in-memory data is still correct
    for this session.
    """
    root = _repo_root()
    real = root / "defaults.json"
    example = root / "defaults.example.json"
    path = real if real.exists() else example
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    migrated, changed = _migrate_legacy_keys(raw)
    if changed and real.exists():
        try:
            real.write_text(json.dumps(migrated, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            import logging
            logging.getLogger(__name__).warning(
                "could not persist defaults.json migration: %s", exc
            )
    return migrated


def _migrate_legacy_keys(blob: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Add any missing post-v1 keys. Returns (migrated_dict, changed_flag)."""
    changed = False
    office = blob.setdefault("office", {})
    if "abbreviation" not in office:
        office["abbreviation"] = derive_abbreviation(office.get("name", ""))
        changed = True
    contacts = blob.setdefault("contacts", {})
    for contact in contacts.values():
        if isinstance(contact, dict) and "title" not in contact:
            contact["title"] = ""
            changed = True
    return blob, changed


def contacts() -> dict[str, dict[str, str]]:
    """Return the three NOAALink contacts (task_manager, requisitioner, other_poc)."""
    return load_defaults().get("contacts", {})


def office() -> dict[str, str]:
    """Return office metadata (name, line_office, fisma_id)."""
    return load_defaults().get("office", {})


def iaa_attachment_b() -> dict[str, str]:
    """Return IAA Attachment B boilerplate."""
    return load_defaults().get("iaa_attachment_b", {})


_ITIA_FALLBACK: dict[str, Any] = {"default_number": "ITIA-0-26-0001", "threshold_usd": 150000}


def get_itia() -> dict[str, Any]:
    """Return ITIA defaults (default_number + threshold_usd).

    Falls back to a built-in default if `defaults.json` predates the `itia` key,
    so existing per-team config files keep working without manual edits.
    """
    return {**_ITIA_FALLBACK, **load_defaults().get("itia", {})}


_FORMS_BY_PATH_FALLBACK: dict[str, Any] = {
    # The purchase card set (design 2026-12-07-prepare-purchase-design.md):
    # never an IGCE or a FITARA Checklist; Section 508 only for IT.
    # Keep ``forms_by_path`` in defaults.example.json in step with this.
    "micropurchase": {
        "always": ["Statement of Need", "Package Summary", "IT Compliance Checklist"],
        "it": ["Section 508"],
    },
}


def forms_by_path() -> dict[str, Any]:
    """Which documents a purchase path gets. A path with no entry gets everything the rules allow.

    ``always`` lists document names for every request on the path; ``it`` adds
    more when the intake is an IT purchase. Names are the ones the generator
    records (see ``create_document_record`` calls in the packages route).

    A path named in ``defaults.json`` replaces the built-in entry for that path
    whole. A ``forms_by_path`` that is not an object is ignored.
    """
    configured = load_defaults().get("forms_by_path")
    return {**_FORMS_BY_PATH_FALLBACK, **(configured if isinstance(configured, dict) else {})}


def defaults_path() -> Path:
    """Path the writer targets (always defaults.json, never .example)."""
    return _repo_root() / "defaults.json"


def example_path() -> Path:
    return _repo_root() / "defaults.example.json"


def invalidate_cache() -> None:
    """Drop memoized defaults so the next read picks up freshly written values."""
    load_defaults.cache_clear()
