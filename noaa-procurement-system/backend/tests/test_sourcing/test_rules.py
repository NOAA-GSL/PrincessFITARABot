"""Warnings from sourcing results."""
from app.models.sourcing import (
    CheckResult,
    Decision,
    SamEntity,
    SamFinding,
    Sourcing,
    SourcingEntry,
)
from app.sourcing import rules, sam
from app.sourcing.reconcile import NO_MANUFACTURER

NOW = "2026-10-18T00:00:00+00:00"
DONE_INTAKE = {"checked_agency_inventory": True, "checked_excess_property": True,
               "psc_code": "7025", "naics_code": "334111"}


def _sourcing(*entries):
    return Sourcing(intake_id="PR-1", entries=list(entries), created_at=NOW, updated_at=NOW)


def _line(id, manufacturer="APC", description="Smart-UPS 1500", **check):
    return SourcingEntry(id=f"line-{id}", subject="line", line_id=id,
                         item=[description, "", manufacturer], checks={"sam_manufacturer": CheckResult(**check)})


def test_nothing_to_say():
    registered = SamFinding(match="registered", candidates=[SamEntity(legal_name="APC", uei="U1")])
    assert rules.warnings(DONE_INTAKE, _sourcing(_line("a", status="done", sam=registered))) == []


def test_person_checks_and_codes():
    assert rules.warnings({}, None) == [
        rules.AGENCY_INVENTORY, rules.EXCESS_PROPERTY, "PSC and NAICS codes are missing.",
    ]
    assert rules.warnings({**DONE_INTAKE, "naics_code": None}, None) == ["The NAICS code is missing."]
    assert rules.warnings({**DONE_INTAKE, "psc_code": ""}, None) == ["The PSC code is missing."]


def test_not_found_and_ambiguous_until_decided():
    entries = _sourcing(
        _line("a", status="done", sam=SamFinding(match="not_found")),
        _line("b", manufacturer="Acme", description="Widget", status="done",
              sam=SamFinding(match="ambiguous", candidates=[SamEntity(legal_name="Acme", uei="U2")])),
    )
    assert rules.warnings(DONE_INTAKE, entries) == [
        (
            'Line 1 (Smart-UPS 1500): manufacturer "APC" was not found in SAM. '
            "It may be registered under a parent company's name."
        ),
        'Line 2 (Widget): several SAM registrations could be "Acme"; pick the right one.',
    ]
    for entry, kind in zip(entries.entries, ("noted", "sam_pick")):
        entry.checks["sam_manufacturer"].decision = Decision(kind=kind, decided_at=NOW)
    assert rules.warnings(DONE_INTAKE, entries) == []


def _vendor(match):
    return SourcingEntry(id="vendor", subject="vendor", vendor_name="Acme LLC", item=["Acme LLC", "", ""],
                         checks={"sam_vendor": CheckResult(status="done", sam=SamFinding(match=match))})


def test_vendor_not_found():
    assert rules.warnings(DONE_INTAKE, _sourcing(_vendor("not_found"))) == [
        'Vendor "Acme LLC" was not found in SAM.'
    ]


def test_vendor_ambiguous_keeps_the_vendor_name_case():
    assert rules.warnings(DONE_INTAKE, _sourcing(_vendor("ambiguous"))) == [
        'Several SAM registrations could be vendor "Acme LLC"; pick the right one.'
    ]


def test_running_failed_skipped_are_summarised_once():
    entries = _sourcing(
        _line("a", status="running"), _line("b", status="running"),
        _line("c", status="failed", note=sam.LIMIT_REACHED), _line("d", status="failed", note=sam.LIMIT_REACHED),
        _line("e", status="skipped", note=sam.NOT_CONFIGURED), _line("f", status="skipped", note=sam.NOT_CONFIGURED),
        _line("g", manufacturer="", status="skipped", note=NO_MANUFACTURER),
        _line("h", manufacturer="", status="skipped", note=NO_MANUFACTURER),
    )
    assert rules.warnings(DONE_INTAKE, entries) == [
        "Sourcing checks are still running.",
        f"A sourcing check failed: {sam.LIMIT_REACHED}",
        "SAM lookups are not set up; check manufacturers and vendors at sam.gov.",
        "2 lines name no manufacturer, so SAM was not checked for them.",
    ]


def test_idle_counts_as_still_running():
    assert rules.warnings(DONE_INTAKE, _sourcing(_line("a", status="idle"))) == [rules.STILL_RUNNING]


def test_long_descriptions_are_cut():
    long = "x" * 80
    found = rules.warnings(DONE_INTAKE, _sourcing(_line("a", description=long, status="done",
                                                         sam=SamFinding(match="not_found"))))
    assert found[0].startswith("Line 1 (" + "x" * 40 + "...):")


def test_a_check_running_again_with_a_kept_decision_only_counts_as_running():
    kept = _line("a", status="running", sam=SamFinding(match="not_found"),
                 decision=Decision(kind="noted", decided_at=NOW))
    assert rules.warnings(DONE_INTAKE, _sourcing(kept)) == [rules.STILL_RUNNING]
