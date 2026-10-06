"""Darrin's Requirements Package Checklist as rules over an intake.

One place answers "which items apply to this procurement and why". The
generator uses it to decide what to produce; the API uses it for the preview
and the package page. Document names must match the ``name`` the generator
records in ``create_document_record``.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.models.checklist import ChecklistEntry

Intake = dict[str, Any]

PWS_REASON = (
    "Provide a Performance Work Statement; the Statement of Need is generated "
    "as a starting point."
)


def _is_service(intake: Intake) -> bool:
    return intake.get("requirement_kind") == "service"


def _always(intake: Intake) -> tuple[bool, str | None]:
    return True, None


def _requirements_document(intake: Intake) -> tuple[bool, str | None]:
    return True, (PWS_REASON if _is_service(intake) else None)


def _sole_source(intake: Intake) -> tuple[bool, str | None]:
    if intake.get("is_sole_source"):
        return True, None
    return False, "Not a sole-source procurement"


def _section_508(intake: Intake) -> tuple[bool, str | None]:
    if intake.get("is_it_purchase"):
        return True, None
    if intake.get("is_it_purchase") is None:
        return False, "The IT purchase question has not been answered"
    return False, "Marked as not an IT purchase"


def _const(value):
    return lambda intake: value


@dataclass(frozen=True)
class ChecklistItem:
    key: str
    title: str
    applies: Callable[[Intake], tuple[bool, str | None]]
    source: Callable[[Intake], str]
    document_name: Callable[[Intake], str | None]


ITEMS: tuple[ChecklistItem, ...] = (
    ChecklistItem(
        "requirements_document", "Requirements document", _requirements_document,
        lambda i: "external" if _is_service(i) else "generated",
        lambda i: None if _is_service(i) else "Statement of Need",
    ),
    ChecklistItem("igce", "Independent Government Cost Estimate", _always, _const("generated"), _const("IGCE")),
    ChecklistItem("other_procurement_information", "Other Procurement Information", _always, _const("external"), _const(None)),
    ChecklistItem("eo_14222", "EO 14222 approval information", _always, _const("external"), _const(None)),
    ChecklistItem("sole_source", "Sole source justification", _sole_source, _const("generated"), _const("Brand/Sole Source")),
    ChecklistItem("it_checklist", "IT Checklist", _always, _const("generated"), _const("IT Compliance Checklist")),
    ChecklistItem("fitara", "FITARA", _always, _const("generated"), _const("FITARA Checklist")),
    ChecklistItem("section_508", "Section 508", _section_508, _const("generated"), _const("Section 508")),
)

KEYS: frozenset[str] = frozenset(item.key for item in ITEMS)
_BY_KEY = {item.key: item for item in ITEMS}


def _external_status(entry: ChecklistEntry, intake: Intake) -> None:
    # Stored data may be malformed; only a dict under the key is a tick.
    marks = intake.get("checklist_provided")
    mark = marks.get(entry.key) if isinstance(marks, dict) else None
    if isinstance(mark, dict):
        note, provided_at = mark.get("note"), mark.get("provided_at")
        entry.status = "provided"
        entry.note = note if isinstance(note, str) else None
        entry.provided_at = provided_at if isinstance(provided_at, str) else None
    else:
        entry.status = "needed"
        entry.note = None
        entry.provided_at = None


def build_checklist(intake: Intake) -> list[ChecklistEntry]:
    """Applicability of every item before generation."""
    entries: list[ChecklistEntry] = []
    for item in ITEMS:
        does_apply, reason = item.applies(intake)
        entry = ChecklistEntry(
            key=item.key, title=item.title, source=item.source(intake), applies=does_apply,
            reason=reason, status="not_applicable", document_name=item.document_name(intake),
        )
        if does_apply:
            if entry.source == "generated":
                entry.status = "will_generate"
            else:
                _external_status(entry, intake)
        entries.append(entry)
    return entries


def finalize_checklist(entries: list[ChecklistEntry], documents: list[dict]) -> list[ChecklistEntry]:
    """After generation: generated items either have their document or are missing."""
    by_name = {d["name"]: d for d in documents}
    out: list[ChecklistEntry] = []
    for entry in entries:
        entry = entry.model_copy()
        if entry.applies and entry.source == "generated":
            doc = by_name.get(entry.document_name or "")
            if doc:
                entry.status = "generated"
                entry.download_url = doc["download_url"]
            else:
                entry.status = "missing"
                entry.download_url = None
        out.append(entry)
    return out


def merge_ticks(stored: list[dict] | list[ChecklistEntry], intake: Intake) -> list[ChecklistEntry]:
    """Re-read the intake's ticks into a stored snapshot's external items."""
    out: list[ChecklistEntry] = []
    for raw in stored:
        entry = raw.model_copy() if isinstance(raw, ChecklistEntry) else ChecklistEntry(**raw)
        if entry.applies and entry.source == "external":
            _external_status(entry, intake)
        out.append(entry)
    return out


def applies(intake: Intake, key: str) -> bool:
    return _BY_KEY[key].applies(intake)[0]


def is_generated_key(intake: Intake, key: str) -> bool:
    return _BY_KEY[key].source(intake) == "generated"


def validation_warnings(intake: Intake) -> list[str]:
    """Date gaps worth flagging on the package. Never blocks generation."""
    if not _is_service(intake):
        return [] if intake.get("delivery_schedule") else ["No estimated delivery date; FITARA shows TBD."]
    if intake.get("no_period_of_performance"):
        return []
    if intake.get("base_year_start") and intake.get("base_year_end"):
        return []
    return ["Period of performance is incomplete."]
