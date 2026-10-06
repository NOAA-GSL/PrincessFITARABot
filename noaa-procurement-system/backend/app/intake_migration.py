"""Bring a stored intake record up to the current shape.

Intakes written before requirement_kind existed carry a three-value
``requirement_type`` (IT, Services, Supplies). The mapping lives here so every
reader (intake routes, package generation) sees one shape.
"""
from typing import Any

from app.classification import suggest_requirement_kind


def _kind_from_legacy(legacy: str | None, data: dict[str, Any]) -> tuple[str, str | None]:
    if legacy == "Services":
        return "service", None
    if legacy == "Supplies":
        return "supply", None
    if legacy == "IT":
        has_period = (
            bool(data.get("base_year_start"))
            and bool(data.get("base_year_end"))
            and not data.get("no_period_of_performance")
        )
        return ("service" if has_period else "supply"), None
    # No type at all: suggest from the title and keep the reason.
    return suggest_requirement_kind(data.get("procurement_name"))


def _is_well_formed_mark(mark: Any) -> bool:
    """True when ``mark`` is what ProvidedMark accepts: a string provided_at, a string or null note."""
    return (
        isinstance(mark, dict)
        and isinstance(mark.get("provided_at"), str)
        and (mark.get("note") is None or isinstance(mark["note"], str))
    )


def migrate_intake(data: dict[str, Any]) -> bool:
    """Mutate ``data`` into the current shape. Returns True when anything changed."""
    changed = False
    if "requirement_type" in data or "requirement_kind" not in data:
        legacy = data.pop("requirement_type", None)
        if "requirement_kind" not in data:
            kind, reason = _kind_from_legacy(legacy, data)
            data["requirement_kind"] = kind
            data["requirement_kind_reason"] = reason
        if legacy == "IT" and data.get("is_it_purchase") is None:
            data["is_it_purchase"] = True
        changed = True
    if "requirement_kind_reason" not in data:
        data["requirement_kind_reason"] = None
        changed = True
    # Missing, null or any other non-dict: start from no ticks.
    if not isinstance(data.get("checklist_provided"), dict):
        data["checklist_provided"] = {}
        changed = True
    # A mark the model would reject makes the whole intake unreadable: drop it.
    marks = data["checklist_provided"]
    for key in [k for k, m in marks.items() if not _is_well_formed_mark(m)]:
        del marks[key]
        changed = True
    return changed
