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


@lru_cache(maxsize=1)
def load_defaults() -> dict[str, Any]:
    """Load defaults.json (preferred) or defaults.example.json (fallback)."""
    root = _repo_root()
    real = root / "defaults.json"
    example = root / "defaults.example.json"
    path = real if real.exists() else example
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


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
