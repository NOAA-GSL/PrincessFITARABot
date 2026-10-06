"""Which of Darrin's eight checklist items apply to an intake, and why."""
import pytest

from app import package_rules as rules

BASE = {"requisition_number": "PR-1", "procurement_name": "Rack servers", "requirement_kind": "supply",
        "is_sole_source": False, "is_it_purchase": False, "checklist_provided": {}}


def _by_key(entries):
    return {e.key: e for e in entries}


def test_keys_in_darrins_order() -> None:
    assert [e.key for e in rules.build_checklist(BASE)] == [
        "requirements_document", "igce", "other_procurement_information", "eo_14222",
        "sole_source", "it_checklist", "fitara", "section_508",
    ]


def test_supply_requirements_document_is_the_statement_of_need() -> None:
    e = _by_key(rules.build_checklist(BASE))["requirements_document"]
    assert (e.source, e.status, e.document_name, e.reason) == ("generated", "will_generate", "Statement of Need", None)


def test_service_requirements_document_is_an_external_pws() -> None:
    e = _by_key(rules.build_checklist({**BASE, "requirement_kind": "service"}))["requirements_document"]
    assert (e.source, e.status, e.document_name) == ("external", "needed", None)
    assert e.reason == rules.PWS_REASON


def test_always_items() -> None:
    by = _by_key(rules.build_checklist(BASE))
    assert by["igce"].status == "will_generate" and by["igce"].document_name == "IGCE"
    assert by["it_checklist"].document_name == "IT Compliance Checklist"
    assert by["fitara"].document_name == "FITARA Checklist"
    assert by["other_procurement_information"].status == "needed"
    assert by["eo_14222"].status == "needed"


@pytest.mark.parametrize("flag,key,reason", [
    ("is_sole_source", "sole_source", "Not a sole-source procurement"),
    ("is_it_purchase", "section_508", "Marked as not an IT purchase"),
])
def test_conditional_items(flag, key, reason) -> None:
    off = _by_key(rules.build_checklist(BASE))[key]
    assert (off.applies, off.status, off.reason) == (False, "not_applicable", reason)
    on = _by_key(rules.build_checklist({**BASE, flag: True}))[key]
    assert (on.applies, on.status) == (True, "will_generate")


def test_ticks_mark_external_items_provided() -> None:
    intake = {**BASE, "checklist_provided": {"eo_14222": {"note": "Drive link", "provided_at": "2026-10-05T00:00:00+00:00"}}}
    e = _by_key(rules.build_checklist(intake))["eo_14222"]
    assert (e.status, e.note, e.provided_at) == ("provided", "Drive link", "2026-10-05T00:00:00+00:00")


def test_finalize_marks_generated_and_missing() -> None:
    docs = [{"name": "IGCE", "download_url": "/api/files/packages/pkg-PR-1/IGCE.xlsx"},
            {"name": "Statement of Need (Word)", "download_url": "/api/files/x.docx"}]
    by = _by_key(rules.finalize_checklist(rules.build_checklist(BASE), docs))
    assert (by["igce"].status, by["igce"].download_url) == ("generated", "/api/files/packages/pkg-PR-1/IGCE.xlsx")
    assert by["requirements_document"].status == "missing"   # only the Word sibling was recorded
    assert by["fitara"].status == "missing"
    assert by["eo_14222"].status == "needed"                  # external items are untouched
    assert by["sole_source"].status == "not_applicable"


def test_merge_ticks_rereads_the_intake() -> None:
    stored = [e.model_dump() for e in rules.build_checklist(BASE)]
    intake = {**BASE, "checklist_provided": {"other_procurement_information": {"note": None, "provided_at": "t"}}}
    by = _by_key(rules.merge_ticks(stored, intake))
    assert by["other_procurement_information"].status == "provided"
    assert by["eo_14222"].status == "needed"


def test_applies_and_generated_key_helpers() -> None:
    assert rules.applies(BASE, "sole_source") is False
    assert rules.applies({**BASE, "is_sole_source": True}, "sole_source") is True
    assert rules.is_generated_key(BASE, "requirements_document") is True
    assert rules.is_generated_key({**BASE, "requirement_kind": "service"}, "requirements_document") is False
    assert rules.is_generated_key(BASE, "eo_14222") is False
    assert "igce" in rules.KEYS


def test_validation_warnings() -> None:
    assert rules.validation_warnings(BASE) == ["No estimated delivery date; FITARA shows TBD."]
    assert rules.validation_warnings({**BASE, "delivery_schedule": "2026-07-01"}) == []
    service = {**BASE, "requirement_kind": "service", "base_year_start": "2026-06-01"}
    assert rules.validation_warnings(service) == ["Period of performance is incomplete."]
    assert rules.validation_warnings({**service, "no_period_of_performance": True}) == []
    assert rules.validation_warnings({**service, "base_year_end": "2027-05-31"}) == []
