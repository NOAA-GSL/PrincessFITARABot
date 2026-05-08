"""Per-team defaults loader for the CLI scripts.

Reads ``defaults.json`` from the repository root. If that file does not exist
(fresh clone before the deployer has copied the template), falls back to
``defaults.example.json`` so scripts still parse and tests still run — but
the values will obviously be placeholders.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    """Walk up from this file until we find the repo root (.git or defaults.example.json)."""
    here = Path(__file__).resolve().parent
    for candidate in [here, *here.parents]:
        if (candidate / ".git").exists() or (candidate / "defaults.example.json").exists():
            return candidate
    return here.parents[1]


_SKIP_WORDS = {"of", "and", "the", "for", "noaa"}


def derive_abbreviation(name: str) -> str:
    """Initial capital of each significant word; skips connectives + NOAA prefix.

    Mirrors ``noaa-procurement-system/backend/app/defaults.derive_abbreviation``
    so CLI and web app produce the same value for the same office name.
    """
    parts = [p for p in name.split() if p.lower() not in _SKIP_WORDS]
    return "".join(p[0].upper() for p in parts if p)


def _migrate_legacy_keys(blob: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Add any missing post-v1 keys in place. Returns (same dict, changed_flag)."""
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


@lru_cache(maxsize=1)
def load_defaults() -> dict[str, Any]:
    """Load defaults.json (preferred) or defaults.example.json (fallback).

    Auto-migrates legacy keys (``office.abbreviation``, ``contacts.<role>.title``)
    in memory and persists back to ``defaults.json`` if writeable. Failure to
    write back is silently ignored — in-memory data is still correct.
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
            import sys
            print(f"warning: could not persist defaults.json migration: {exc}", file=sys.stderr)
    return migrated


def contacts() -> dict[str, dict[str, str]]:
    """Return the three NOAALink contacts (task_manager, requisitioner, other_poc)."""
    return load_defaults().get("contacts", {})


def office() -> dict[str, str]:
    """Return office metadata (name, line_office, fisma_id)."""
    return load_defaults().get("office", {})


def iaa_attachment_b() -> dict[str, str]:
    """Return IAA Attachment B boilerplate."""
    return load_defaults().get("iaa_attachment_b", {})


_ITIA_FALLBACK = {"default_number": "ITIA-0-26-0001", "threshold_usd": 150000}


def get_itia() -> dict[str, Any]:
    """Return ITIA defaults (default_number + threshold_usd).

    Falls back to a built-in default if `defaults.json` predates the `itia` key,
    so existing per-team config files keep working without manual edits.
    """
    return {**_ITIA_FALLBACK, **load_defaults().get("itia", {})}
