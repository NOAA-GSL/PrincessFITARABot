"""Darrin's Requirements Package Checklist as rules over an intake.

One place answers "which items apply to this procurement and why". The
generator uses it to decide what to produce; the API uses it for the preview
and the package page. Document names must match the ``name`` the generator
records in ``create_document_record``.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app import defaults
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
        return False, IT_UNANSWERED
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

IT_UNANSWERED = "The IT purchase question has not been answered"
# How a limited path is named where the checklist says an item is not on it.
_PATH_REASON = {"micropurchase": "Not required for a micropurchase"}


def not_on_path(intake: Intake) -> str:
    """The reason shown for an item the intake's purchase path leaves out."""
    return _PATH_REASON.get(intake.get("purchase_path"), "Not required on this purchase path")


def wanted_documents(intake: Intake) -> frozenset[str] | None:
    """Document names this intake's purchase path is limited to; None = no limit.

    An intake with no purchase path is never limited, whatever the defaults say.
    """
    path = intake.get("purchase_path")
    if not path or not isinstance(path, str):
        return None
    # Only well-formed entries come back (defaults.forms_by_path checks them).
    block = defaults.forms_by_path().get(path)
    if not isinstance(block, dict):
        return None
    names = _names(block.get("always"))
    if intake.get("is_it_purchase"):
        names |= _names(block.get("it"))
    return frozenset(names)


def _names(value: Any) -> set[str]:
    # Hand-edited settings: only a list of names counts.
    return {name for name in value if isinstance(name, str)} if isinstance(value, list) else set()


def wants(intake: Intake, document_name: str) -> bool:
    """Whether the intake's purchase path allows this document at all."""
    wanted = wanted_documents(intake)
    return wanted is None or document_name in wanted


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
    wanted = wanted_documents(intake)
    # What the path would add once the IT question is answered "yes".
    awaiting_answer: frozenset[str] = frozenset()
    if wanted is not None and intake.get("is_it_purchase") is None:
        awaiting_answer = (wanted_documents({**intake, "is_it_purchase": True}) or frozenset()) - wanted
    for item in ITEMS:
        does_apply, reason = item.applies(intake)
        source, document_name = item.source(intake), item.document_name(intake)
        if wanted is not None:
            # On a limited path the requirements document is always the generated Statement of Need.
            if item.key == "requirements_document":
                source, document_name, does_apply, reason = "generated", "Statement of Need", True, None
            if source == "generated" and document_name in awaiting_answer:
                # Not left out by the path: it waits on the IT answer, as it does
                # without a path. An item's own reason for not applying stands.
                if does_apply:
                    does_apply, reason = False, IT_UNANSWERED
            elif source != "generated" or document_name not in wanted:
                does_apply, reason = False, not_on_path(intake)
        entry = ChecklistEntry(
            key=item.key, title=item.title, source=source, applies=does_apply,
            reason=reason, status="not_applicable", document_name=document_name,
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


# Documents the checklist makes conditional, beyond what the purchase path allows.
_DOCUMENT_RULE = {"Brand/Sole Source": "sole_source", "Section 508": "section_508"}


def generates(intake: Intake, document_name: str) -> bool:
    """Whether a package for this intake gets the document.

    The one decision the generator and the Package Summary both use: the
    purchase path allows it, and its checklist rule (sole source, IT) applies.
    """
    if not wants(intake, document_name):
        return False
    key = _DOCUMENT_RULE.get(document_name)
    return key is None or applies(intake, key)


def tick_refusal(intake: Intake, key: str) -> str | None:
    """Why this item cannot be marked provided on this intake, or None when it can.

    Decided from the checklist as it is shown, so the purchase path counts: an
    item the path makes generated, or drops, is no more tickable than one that
    is always generated.
    """
    entry = next(e for e in build_checklist(intake) if e.key == key)
    if entry.source == "generated":
        return f"{key} is generated by the system and cannot be marked provided."
    if not entry.applies and wanted_documents(intake) is not None and entry.reason == not_on_path(intake):
        return f"{key} is not required for this purchase and cannot be marked provided."
    return None


def validation_warnings(intake: Intake) -> list[str]:
    """Date gaps worth flagging on the package. Never blocks generation."""
    if not _is_service(intake):
        return [] if intake.get("delivery_schedule") else ["No estimated delivery date; FITARA shows TBD."]
    if intake.get("no_period_of_performance"):
        return []
    if intake.get("base_year_start") and intake.get("base_year_end"):
        return []
    return ["Period of performance is incomplete."]
