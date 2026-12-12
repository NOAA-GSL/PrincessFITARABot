"""Defaults editor endpoints — read & write defaults.json.

Notes on durability:
  defaults.json is bind-mounted as a single file in the Docker setup, so
  tempfile+os.replace would not propagate to the host. We rely instead on
  validate-first (Pydantic) + a single open-write-close to keep the on-disk
  file structurally valid for any concurrent reader (the CLI wizard).
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from app import defaults as defaults_module
from app import identity
from app.models.defaults import Defaults

router = APIRouter()


def _strip_comments(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_comments(v) for k, v in obj.items() if k != "_comment"}
    if isinstance(obj, list):
        return [_strip_comments(v) for v in obj]
    return obj


@router.get("/defaults", dependencies=[Depends(identity.current_user)])
async def get_defaults() -> dict[str, Any]:
    """Return the modeled subset of defaults.json with `_comment` keys stripped.

    With sign-in on, for signed-in people only (401 without the header): the
    settings hold names, phone numbers and addresses.

    NOTE: this endpoint does NOT validate the on-disk values against `Defaults`.
    A fresh checkout has placeholder values in `defaults.example.json` (e.g.
    "XXX-XXX-XXXX" phones) that legitimately exist before the user edits them
    via PUT. We keep GET permissive so the Settings page can display whatever
    is on disk; PUT remains strict so only valid payloads can be saved.
    """
    raw = defaults_module.load_defaults()
    cleaned = _strip_comments(raw)
    # Return only the modeled subset — drop unknown top-level keys (deployment, etc.)
    modeled_keys = {"office", "contacts", "iaa_attachment_b", "itia"}
    out = {k: v for k, v in cleaned.items() if k in modeled_keys}
    # Of the contacts, those that are read: a file may hold others (see ``CONTACT_ROLES``).
    if isinstance(out.get("contacts"), dict):
        out["contacts"] = {role: person for role, person in out["contacts"].items()
                           if role in defaults_module.CONTACT_ROLES}
    # Backfill `itia` for older defaults.json files that predate this section,
    # so the Settings UI always has a value to render.
    if "itia" not in out:
        out["itia"] = defaults_module.get_itia()
    return out


@router.put("/defaults", response_model=Defaults, dependencies=[Depends(identity.require_admin)])
async def update_defaults(payload: Defaults) -> Defaults:
    target = defaults_module.defaults_path()

    # Read the existing file (may be defaults.example.json on a fresh checkout)
    # so we can preserve unmodeled top-level keys (_comment, deployment, ...).
    if target.exists():
        existing = json.loads(target.read_text(encoding="utf-8"))
    elif defaults_module.example_path().exists():
        existing = json.loads(defaults_module.example_path().read_text(encoding="utf-8"))
    else:
        existing = {}

    merged = dict(existing)
    merged["office"] = payload.office.model_dump()
    # The contacts that are read are replaced, each in its place; whatever else the file holds
    # under ``contacts`` (a contact of an earlier version, a comment) stays exactly as stored.
    saved = {k: v.model_dump() for k, v in payload.contacts.items()}
    stored = existing.get("contacts")
    kept = {k: v for k, v in stored.items() if k not in saved} if isinstance(stored, dict) else {}
    order = [*(stored if isinstance(stored, dict) else ()), *saved]
    merged["contacts"] = {k: saved[k] if k in saved else kept[k] for k in dict.fromkeys(order)}
    merged["iaa_attachment_b"] = payload.iaa_attachment_b.model_dump()
    merged["itia"] = payload.itia.model_dump()

    target.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    defaults_module.invalidate_cache()

    return payload
