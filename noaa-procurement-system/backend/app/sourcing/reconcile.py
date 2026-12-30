"""Which sourcing entries and checks an intake has, kept in step with its estimate.

Pure: given what is stored and what the intake and estimate look like now,
return what should be stored. Results are kept while an entry's item is
unchanged and reset when it changes, decisions included. The stored value
passed in is never modified, and nothing in the result is shared with it.
"""
from app.models.estimate import Estimate, EstimateLine
from app.models.sourcing import CheckKey, CheckResult, Sourcing, SourcingEntry

NO_MANUFACTURER = "No manufacturer on this line."
VENDOR_ENTRY_ID = "vendor"


def _text(value: str | None) -> str:
    return (value or "").strip()


def _line_item(line: EstimateLine) -> list[str]:
    return [_text(line.description), _text(line.part_number), _text(line.manufacturer)]


def _line_checks(kind: str, item: list[str]) -> dict[CheckKey, CheckResult]:
    if kind != "supply":
        return {}
    if not item[2]:
        return {"sam_manufacturer": CheckResult(status="skipped", note=NO_MANUFACTURER)}
    return {"sam_manufacturer": CheckResult()}


def _merge(existing: SourcingEntry | None, wanted: SourcingEntry) -> SourcingEntry:
    """Keep stored results for checks that still apply to an unchanged item."""
    if existing is None or existing.item != wanted.item:
        return wanted
    checks = {
        key: existing.checks[key].model_copy(deep=True) if key in existing.checks else fresh
        for key, fresh in wanted.checks.items()
    }
    return wanted.model_copy(update={"checks": checks})


def reconcile(
    current: Sourcing | None,
    intake: dict,
    estimate: Estimate | None,
    vendor_name: str | None,
    now: str,
) -> Sourcing:
    kind = intake.get("requirement_kind") or "supply"
    stored = {e.id: e for e in current.entries} if current else {}
    entries: list[SourcingEntry] = []

    for line in estimate.lines if estimate else []:
        item = _line_item(line)
        checks = _line_checks(kind, item)
        if not checks:
            continue
        wanted = SourcingEntry(
            id=f"line-{line.id}", subject="line", line_id=line.id, item=item, checks=checks
        )
        entries.append(_merge(stored.get(wanted.id), wanted))

    vendor = _text(vendor_name)
    if kind == "service" and vendor:
        wanted = SourcingEntry(
            id=VENDOR_ENTRY_ID, subject="vendor", vendor_name=vendor,
            item=[vendor, "", ""], checks={"sam_vendor": CheckResult()},
        )
        entries.append(_merge(stored.get(VENDOR_ENTRY_ID), wanted))

    if current is None:
        return Sourcing(intake_id=intake["id"], entries=entries, created_at=now, updated_at=now)
    return current.model_copy(update={"entries": entries}, deep=True)
