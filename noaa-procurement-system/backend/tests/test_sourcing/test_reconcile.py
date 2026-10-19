"""Keeping sourcing entries in step with the estimate and the intake."""
from app.models.estimate import Estimate, EstimateLine
from app.models.sourcing import CheckResult, Decision, SamFinding
from app.sourcing.reconcile import NO_MANUFACTURER, reconcile

NOW = "2026-10-18T00:00:00+00:00"


def _estimate(*lines):
    return Estimate(intake_id="PR-1", lines=list(lines), created_at=NOW, updated_at=NOW)


def _line(id, description="UPS", part="SMT1500C", manufacturer="APC"):
    return EstimateLine(id=id, description=description, part_number=part, manufacturer=manufacturer)


SUPPLY = {"id": "PR-1", "requirement_kind": "supply"}
SERVICE = {"id": "PR-1", "requirement_kind": "service"}


def test_supply_lines_get_a_manufacturer_check():
    result = reconcile(None, SUPPLY, _estimate(_line("a"), _line("b", manufacturer=None)), None, NOW)
    assert [e.id for e in result.entries] == ["line-a", "line-b"]
    assert result.entries[0].item == ["UPS", "SMT1500C", "APC"]
    assert result.entries[0].checks["sam_manufacturer"].status == "idle"
    skipped = result.entries[1].checks["sam_manufacturer"]
    assert (skipped.status, skipped.note) == ("skipped", NO_MANUFACTURER)


def test_a_service_gets_a_vendor_check_and_no_line_entries():
    result = reconcile(None, SERVICE, _estimate(_line("a")), "Acme Support LLC", NOW)
    assert [e.id for e in result.entries] == ["vendor"]
    assert result.entries[0].vendor_name == "Acme Support LLC"
    assert result.entries[0].checks["sam_vendor"].status == "idle"


def test_a_service_without_a_vendor_has_no_entries():
    assert reconcile(None, SERVICE, None, None, NOW).entries == []


def test_results_survive_when_the_item_is_unchanged():
    first = reconcile(None, SUPPLY, _estimate(_line("a")), None, NOW)
    first.entries[0].checks["sam_manufacturer"] = CheckResult(
        status="done", sam=SamFinding(match="not_found"),
        decision=Decision(kind="noted", decided_at=NOW),
    )
    again = reconcile(first, SUPPLY, _estimate(_line("a")), None, NOW)
    assert again.entries[0].checks["sam_manufacturer"].decision.kind == "noted"


def test_an_item_change_resets_the_checks():
    first = reconcile(None, SUPPLY, _estimate(_line("a")), None, NOW)
    first.entries[0].checks["sam_manufacturer"] = CheckResult(status="done", sam=SamFinding(match="not_found"))
    again = reconcile(first, SUPPLY, _estimate(_line("a", manufacturer="Eaton")), None, NOW)
    check = again.entries[0].checks["sam_manufacturer"]
    assert check.status == "idle" and check.sam is None
    assert again.entries[0].item[2] == "Eaton"


def test_removed_lines_drop_their_entries():
    first = reconcile(None, SUPPLY, _estimate(_line("a"), _line("b")), None, NOW)
    again = reconcile(first, SUPPLY, _estimate(_line("b")), None, NOW)
    assert [e.id for e in again.entries] == ["line-b"]


def test_a_kind_change_swaps_the_checks():
    supply = reconcile(None, SUPPLY, _estimate(_line("a")), "Acme", NOW)
    service = reconcile(supply, SERVICE, _estimate(_line("a")), "Acme", NOW)
    assert [e.id for e in service.entries] == ["vendor"]
    back = reconcile(service, SUPPLY, _estimate(_line("a")), "Acme", NOW)
    assert [e.id for e in back.entries] == ["line-a"]


def test_a_new_vendor_resets_the_vendor_check():
    first = reconcile(None, SERVICE, None, "Acme", NOW)
    first.entries[0].checks["sam_vendor"] = CheckResult(status="done", sam=SamFinding(match="not_found"))
    again = reconcile(first, SERVICE, None, "Beta Corp", NOW)
    assert again.entries[0].checks["sam_vendor"].status == "idle"


def test_blank_manufacturer_counts_as_none():
    result = reconcile(None, SUPPLY, _estimate(_line("a", manufacturer="  ")), None, NOW)
    assert result.entries[0].checks["sam_manufacturer"].status == "skipped"


def test_reconcile_does_not_mutate_the_input():
    first = reconcile(None, SUPPLY, _estimate(_line("a"), _line("b", manufacturer=None)), None, NOW)
    first.entries[0].checks["sam_manufacturer"] = CheckResult(
        status="done", sam=SamFinding(match="not_found"),
        decision=Decision(kind="noted", decided_at=NOW),
    )
    before = first.model_dump()
    for kind, est in ((SUPPLY, _estimate(_line("a"), _line("b", manufacturer=None))),
                      (SUPPLY, _estimate(_line("a", manufacturer="Eaton"))),
                      (SERVICE, None)):
        result = reconcile(first, kind, est, "Acme", "2026-10-19T00:00:00+00:00")
        assert first.model_dump() == before
        assert result is not first
    # Editing the result must not reach back into the input either.
    same = reconcile(first, SUPPLY, _estimate(_line("a"), _line("b", manufacturer=None)), None, NOW)
    same.entries[0].checks["sam_manufacturer"].note = "changed"
    same.entries[0].checks["sam_manufacturer"].decision.kind = "other"
    assert first.model_dump() == before
