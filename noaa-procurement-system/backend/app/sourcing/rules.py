"""Warnings from an intake and its sourcing results.

Used by the sourcing endpoint (Sourcing section, quick-start review) and by
package generation (Validation card). No warning blocks generation.
"""
from app.models.sourcing import CheckResult, Sourcing, SourcingEntry
from app.sourcing import sam
from app.sourcing.reconcile import NO_MANUFACTURER

AGENCY_INVENTORY = "Agency inventory has not been confirmed as checked (FAR 8.002)."
EXCESS_PROPERTY = "Excess property (GSAXcess) has not been confirmed as checked (FAR 8.002)."
STILL_RUNNING = "Sourcing checks are still running."
SAM_NOT_SET_UP = "SAM lookups are not set up; check manufacturers and vendors at sam.gov."
DESCRIPTION_LIMIT = 40


def _short(text: str) -> str:
    return text if len(text) <= DESCRIPTION_LIMIT else text[:DESCRIPTION_LIMIT] + "..."


def _code_warnings(intake: dict) -> list[str]:
    psc, naics = (intake.get("psc_code") or "").strip(), (intake.get("naics_code") or "").strip()
    if not psc and not naics:
        return ["PSC and NAICS codes are missing."]
    if not psc:
        return ["The PSC code is missing."]
    if not naics:
        return ["The NAICS code is missing."]
    return []


def _sam_warning(entry: SourcingEntry, number: int | None, check: CheckResult) -> str | None:
    if check.status != "done" or check.sam is None or check.decision is not None:
        return None
    if entry.subject == "vendor":
        if check.sam.match == "not_found":
            return f'Vendor "{entry.vendor_name}" was not found in SAM.'
        if check.sam.match == "ambiguous":
            return f'Several SAM registrations could be vendor "{entry.vendor_name}"; pick the right one.'
        return None
    label = f"Line {number} ({_short(entry.item[0])})"
    manufacturer = entry.item[2]
    if check.sam.match == "not_found":
        return (
            f'{label}: manufacturer "{manufacturer}" was not found in SAM. '
            "It may be registered under a parent company's name."
        )
    if check.sam.match == "ambiguous":
        return f'{label}: several SAM registrations could be "{manufacturer}"; pick the right one.'
    return None


def warnings(intake: dict, sourcing: Sourcing | None) -> list[str]:
    found: list[str] = []
    if not intake.get("checked_agency_inventory"):
        found.append(AGENCY_INVENTORY)
    if not intake.get("checked_excess_property"):
        found.append(EXCESS_PROPERTY)
    found.extend(_code_warnings(intake))

    running = False
    failures: list[str] = []
    not_configured = False
    no_manufacturer = 0
    line_number = 0
    for entry in sourcing.entries if sourcing else []:
        if entry.subject == "line":
            line_number += 1
        for check in entry.checks.values():
            # An idle check is due to run (the GET starts it), so it counts as running.
            if check.status in ("running", "idle"):
                running = True
            elif check.status == "failed":
                note = check.note or "The check failed."
                if note not in failures:
                    failures.append(note)
            elif check.status == "skipped":
                if check.note == NO_MANUFACTURER:
                    no_manufacturer += 1
                elif check.note == sam.NOT_CONFIGURED:
                    not_configured = True
            else:
                warning = _sam_warning(entry, line_number if entry.subject == "line" else None, check)
                if warning:
                    found.append(warning)

    if running:
        found.append(STILL_RUNNING)
    found.extend(f"A sourcing check failed: {note}" for note in failures)
    if not_configured:
        found.append(SAM_NOT_SET_UP)
    if no_manufacturer == 1:
        found.append("1 line names no manufacturer, so SAM was not checked for it.")
    elif no_manufacturer > 1:
        found.append(f"{no_manufacturer} lines name no manufacturer, so SAM was not checked for them.")
    return found
