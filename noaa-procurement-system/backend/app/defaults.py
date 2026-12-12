"""Per-team defaults loader for the backend.

Reads ``defaults.json`` from the repository root. If absent, falls back to
``defaults.example.json`` so the app still starts on a fresh clone (with
placeholder values). See ``defaults.example.json`` at the repo root for the
schema.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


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
    # Only the contacts that are read: any other entry is left exactly as it is stored.
    for role in CONTACT_ROLES:
        contact = contacts.get(role)
        if isinstance(contact, dict) and "title" not in contact:
            contact["title"] = ""
            changed = True
    return blob, changed


# The team's contacts the application reads, shows in Settings and saves: the Task Manager a
# new intake starts with and the forms name, and the two officers who sign the IT Compliance
# in Acquisition Checklist. A ``defaults.json`` may hold other entries under ``contacts``
# (one written while the NOAALink Worksheet was made holds ``requisitioner`` and
# ``other_poc``): nothing reads one, checks it or changes it, and a save keeps it as stored.
CONTACT_ROLES: tuple[str, ...] = ("task_manager", "isso", "itso")


def contacts() -> dict[str, dict[str, str]]:
    """Return the contacts by role (``CONTACT_ROLES``), with whatever else the file holds there."""
    return load_defaults().get("contacts", {})


def office() -> dict[str, str]:
    """Return office metadata (name, line_office, fisma_id)."""
    return load_defaults().get("office", {})


def iaa_attachment_b() -> dict[str, str]:
    """Return IAA Attachment B boilerplate."""
    return load_defaults().get("iaa_attachment_b", {})


# How the example's placeholders are known (defaults.example.json): text between angle brackets
# ("NOAA <YOUR-LAB-NAME>", "<XXX>", "<Your lab's PPA title>"), its telephone number, and its name
# for every contact.
_EXAMPLE_PLACEHOLDER = re.compile(r"<[^<>]+>|XXX-XXX-XXXX")
EXAMPLE_CONTACT_NAME = "First Last"


def _texts(value: Any) -> Iterator[str]:
    """Every text under ``value``, however deep; nothing under a key that begins with "_" (a comment)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            if not (isinstance(key, str) and key.startswith("_")):
                yield from _texts(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _texts(inner)


def holds_example_placeholders() -> bool:
    """Whether the defaults in use hold what looks like a placeholder of the example.

    Any text under the office, the contacts that are read (``CONTACT_ROLES``)
    or the IAA Attachment B settings that holds text between angle brackets or "XXX-XXX-XXXX", or
    that is the example's name for a contact. So with no ``defaults.json``
    at all (the example is then what is read), and with one that was copied
    from the example and not filled in throughout. A ``defaults.json`` that
    holds none of the three (``{}``) is not the example: what is read is
    that file, and nothing of the example stands in for what it lacks.
    """
    held = load_defaults()
    people = held.get("contacts")
    # A contact nothing reads is not looked into: nobody is asked to fill it in.
    read = [people.get(role) for role in CONTACT_ROLES] if isinstance(people, dict) else people
    return any(text.strip() == EXAMPLE_CONTACT_NAME or _EXAMPLE_PLACEHOLDER.search(text)
               for section in (held.get("office"), read, held.get("iaa_attachment_b")) for text in _texts(section))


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


# The documents a package can hold, by the name the generator decides and records
# each one under (the ``wants("...")`` calls in the packages route). These, spelt
# exactly so, are the only names ``forms_by_path`` may list.
DOCUMENT_NAMES: frozenset[str] = frozenset({
    "IGCE", "Statement of Need", "IAA Attachment B", "Brand/Sole Source", "Section 508",
    "FITARA Checklist", "IT Compliance Checklist", "Package Summary",
})
# Names ``forms_by_path`` could list once, of forms that are no longer made. A
# ``defaults.json`` written then may still hold one: it is left out of the list
# it stands in, and the rest of its entry is used as written.
RETIRED_DOCUMENT_NAMES: frozenset[str] = frozenset({"NOAALink"})
# The purchase paths an intake can have (IntakeData.purchase_path).
PURCHASE_PATHS: tuple[str, ...] = ("micropurchase", "over_micropurchase")

_LISTS = ("always", "it")


def _entry_fault(entry: Any) -> str | None:
    """What is wrong with one path's entry, in words that repeat none of it; None when it is usable."""
    if not isinstance(entry, dict):
        return "the entry is not an object"
    if any(key not in _LISTS and not key.startswith("_") for key in entry):
        return "the entry has a key other than 'always' and 'it'"
    if "always" not in entry:
        return "the entry has no 'always' list"
    for key in _LISTS:
        if key not in entry:
            continue
        names = entry[key]
        if not isinstance(names, list):
            return f"'{key}' is not a list"
        if not all(isinstance(name, str) for name in names):
            return f"'{key}' holds something that is not a document name"
        if not all(name in DOCUMENT_NAMES or name in RETIRED_DOCUMENT_NAMES for name in names):
            return f"'{key}' holds a name that is not a document's (names must be spelt exactly, capitals included)"
    return None


def _without_retired(entry: dict[str, Any]) -> dict[str, Any]:
    """A usable entry as written, but for the names of forms that are no longer made; itself when it has none."""
    if not any(name in RETIRED_DOCUMENT_NAMES for key in _LISTS for name in entry.get(key, ())):
        return entry
    return {key: [name for name in value if name not in RETIRED_DOCUMENT_NAMES] if key in _LISTS else value
            for key, value in entry.items()}


def _checked_forms(configured: Any) -> dict[str, Any]:
    """The built-in entries with each usable configured entry in place of its own. Warns about the rest."""
    forms = dict(_FORMS_BY_PATH_FALLBACK)
    if configured is None:
        return forms
    if not isinstance(configured, dict):
        logger.warning("defaults: forms_by_path is not an object; the built-in form sets are used")
        return forms
    for path, entry in configured.items():
        if path.startswith("_"):            # "_comment"
            continue
        if path not in PURCHASE_PATHS:
            logger.warning(
                "defaults: forms_by_path has an entry %r, which is not a purchase path (%s); it is ignored",
                path[:40], ", ".join(PURCHASE_PATHS),
            )
            continue
        fault = _entry_fault(entry)
        used = _without_retired(entry) if fault is None else None
        if used is not None and used is not entry and entry["always"] and not used["always"]:
            # Used so, the path would get no document on every request: a package of nothing.
            # (An ``always`` that was written empty is not this: it is used as written.)
            fault = "no document is left in 'always' without a form that is no longer made"
        if fault is None:
            forms[path] = used
            if used is not entry:
                logger.warning(
                    "defaults: forms_by_path entry %r names a form that is no longer made; "
                    "that name is ignored and the rest of the entry is used", path,
                )
        elif path in _FORMS_BY_PATH_FALLBACK:
            logger.warning("defaults: forms_by_path entry %r is ignored (%s); the built-in set for that path is used",
                           path, fault)
        else:
            logger.warning("defaults: forms_by_path entry %r is ignored (%s); that path gets the full package",
                           path, fault)
    return forms


# The last block checked and what it came to. The loader hands back the same
# object until the settings are read again, so a block is checked - and its
# faults warned about - once per read rather than on every checklist.
_checked: tuple[Any, dict[str, Any]] | None = None


def forms_by_path() -> dict[str, Any]:
    """Which documents a purchase path gets. A path with no entry gets everything the rules allow.

    ``always`` lists document names for every request on the path; ``it`` adds
    more when the intake is an IT purchase. Names are the ones in ``DOCUMENT_NAMES``.

    A path named in ``defaults.json`` replaces the built-in entry for that path
    whole, but only when its entry is well formed: an object with ``always``
    (and optionally ``it``) as lists of known document names. Hand-edited
    settings that are anything else - ``null`` included - would quietly change
    which forms a package gets, so such an entry is ignored with a warning and
    the path keeps its built-in set (or, having none, is not limited). An entry
    under a key that is not a purchase path is warned about too. The name of a
    form that is no longer made (``RETIRED_DOCUMENT_NAMES``) is not such a
    fault: the entry is used without that name, with a warning that names the
    path and nothing else. But an entry whose ``always`` holds nothing once
    such names are out is ignored like a faulty one, with that warning: used,
    it would ask for no document at all.
    """
    global _checked  # noqa: PLW0603 - one remembered result, replaced when the settings are read again
    configured = load_defaults().get("forms_by_path")
    if _checked is None or _checked[0] is not configured:
        _checked = (configured, _checked_forms(configured))
    return _checked[1]


def defaults_path() -> Path:
    """Path the writer targets (always defaults.json, never .example)."""
    return _repo_root() / "defaults.json"


def example_path() -> Path:
    return _repo_root() / "defaults.example.json"


def invalidate_cache() -> None:
    """Drop memoized defaults so the next read picks up freshly written values."""
    load_defaults.cache_clear()
