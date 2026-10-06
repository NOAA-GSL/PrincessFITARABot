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


@pytest.mark.parametrize("kind", ["supply", "service"])
def test_always_items(kind) -> None:
    by = _by_key(rules.build_checklist({**BASE, "requirement_kind": kind}))
    assert by["igce"].status == "will_generate" and by["igce"].document_name == "IGCE"
    assert by["it_checklist"].document_name == "IT Compliance Checklist"
    assert by["fitara"].document_name == "FITARA Checklist"
    assert by["other_procurement_information"].status == "needed"
    assert by["eo_14222"].status == "needed"


@pytest.mark.parametrize("kind", ["supply", "service"])
@pytest.mark.parametrize("flag,key,reason", [
    ("is_sole_source", "sole_source", "Not a sole-source procurement"),
    ("is_it_purchase", "section_508", "Marked as not an IT purchase"),
])
def test_conditional_items(flag, key, reason, kind) -> None:
    base = {**BASE, "requirement_kind": kind}
    off = _by_key(rules.build_checklist(base))[key]
    assert (off.applies, off.status, off.reason) == (False, "not_applicable", reason)
    on = _by_key(rules.build_checklist({**base, flag: True}))[key]
    assert (on.applies, on.status) == (True, "will_generate")


def test_ticks_mark_external_items_provided() -> None:
    intake = {**BASE, "checklist_provided": {"eo_14222": {"note": "Drive link", "provided_at": "2026-10-05T00:00:00+00:00"}}}
    e = _by_key(rules.build_checklist(intake))["eo_14222"]
    assert (e.status, e.note, e.provided_at) == ("provided", "Drive link", "2026-10-05T00:00:00+00:00")


@pytest.mark.parametrize("marks", [{"eo_14222": True}, {"eo_14222": "yes"}, ["eo_14222"]])
def test_malformed_ticks_are_not_ticks(marks) -> None:
    e = _by_key(rules.build_checklist({**BASE, "checklist_provided": marks}))["eo_14222"]
    assert e.status == "needed"


def test_tick_with_a_malformed_note_is_still_a_tick() -> None:
    intake = {**BASE, "checklist_provided": {"eo_14222": {"note": 5, "provided_at": "t"}}}
    e = _by_key(rules.build_checklist(intake))["eo_14222"]
    assert (e.status, e.note, e.provided_at) == ("provided", None, "t")


def test_ticks_on_generated_items_are_ignored() -> None:
    mark = {"note": None, "provided_at": "t"}
    intake = {**BASE, "checklist_provided": {"igce": mark, "requirements_document": mark}}
    by = _by_key(rules.build_checklist(intake))
    assert by["igce"].status == "will_generate"
    assert by["requirements_document"].status == "will_generate"
    docs = [{"name": "IGCE", "download_url": "/api/files/IGCE.xlsx"}]
    finalized = rules.finalize_checklist(rules.build_checklist(intake), docs)
    by = _by_key(rules.merge_ticks(finalized, intake))
    assert by["igce"].status == "generated"
    assert by["requirements_document"].status == "missing"


def test_finalize_marks_generated_and_missing() -> None:
    docs = [{"name": "IGCE", "download_url": "/api/files/packages/pkg-PR-1/IGCE.xlsx"},
            {"name": "Statement of Need (Word)", "download_url": "/api/files/x.docx"}]
    by = _by_key(rules.finalize_checklist(rules.build_checklist(BASE), docs))
    assert (by["igce"].status, by["igce"].download_url) == ("generated", "/api/files/packages/pkg-PR-1/IGCE.xlsx")
    assert by["requirements_document"].status == "missing"   # only the Word sibling was recorded
    assert by["fitara"].status == "missing"
    assert by["eo_14222"].status == "needed"                  # external items are untouched
    assert by["sole_source"].status == "not_applicable"


def test_finalize_links_the_primary_document_not_its_word_sibling() -> None:
    docs = [{"name": "Statement of Need (Word)", "download_url": "/api/files/son.docx"},
            {"name": "Statement of Need", "download_url": "/api/files/son.pdf"}]
    e = _by_key(rules.finalize_checklist(rules.build_checklist(BASE), docs))["requirements_document"]
    assert (e.status, e.download_url) == ("generated", "/api/files/son.pdf")


def test_refinalize_without_the_document_clears_its_link() -> None:
    docs = [{"name": "IGCE", "download_url": "/api/files/IGCE.xlsx"}]
    finalized = rules.finalize_checklist(rules.build_checklist(BASE), docs)
    e = _by_key(rules.finalize_checklist(finalized, []))["igce"]
    assert (e.status, e.download_url) == ("missing", None)


def test_merge_ticks_rereads_the_intake() -> None:
    stored = [e.model_dump() for e in rules.build_checklist(BASE)]
    intake = {**BASE, "checklist_provided": {"other_procurement_information": {"note": None, "provided_at": "t"}}}
    by = _by_key(rules.merge_ticks(stored, intake))
    assert by["other_procurement_information"].status == "provided"
    assert by["eo_14222"].status == "needed"


def test_merge_ticks_clears_a_removed_tick() -> None:
    ticked = {**BASE, "checklist_provided": {"eo_14222": {"note": "Drive link", "provided_at": "t"}}}
    stored = [e.model_dump() for e in rules.build_checklist(ticked)]
    e = _by_key(rules.merge_ticks(stored, BASE))["eo_14222"]
    assert (e.status, e.note, e.provided_at) == ("needed", None, None)


def test_finalize_and_merge_leave_their_inputs_alone() -> None:
    entries = rules.build_checklist(BASE)
    before = [e.model_dump() for e in entries]
    rules.finalize_checklist(entries, [{"name": "IGCE", "download_url": "/api/files/IGCE.xlsx"}])
    assert [e.model_dump() for e in entries] == before
    intake = {**BASE, "checklist_provided": {"eo_14222": {"note": None, "provided_at": "t"}}}
    merged = rules.merge_ticks(entries, intake)
    assert _by_key(merged)["eo_14222"].status == "provided"
    assert all(m is not e for m, e in zip(merged, entries, strict=True))
    assert [e.model_dump() for e in entries] == before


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


def test_section_508_reason_when_the_it_question_is_unanswered() -> None:
    for intake in ({**BASE, "is_it_purchase": None}, {k: v for k, v in BASE.items() if k != "is_it_purchase"}):
        e = _by_key(rules.build_checklist(intake))["section_508"]
        assert (e.applies, e.status) == (False, "not_applicable")
        assert e.reason == "The IT purchase question has not been answered"
