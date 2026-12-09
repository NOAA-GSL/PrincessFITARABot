"""Which of Darrin's eight checklist items apply to an intake, and why."""
import json
from pathlib import Path

import pytest

from app import defaults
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


# --- purchase path -------------------------------------------------------------------------------

MICRO = {"purchase_path": "micropurchase", "requirement_kind": "supply"}
CARD_ALWAYS = ["Statement of Need", "Package Summary", "IT Compliance Checklist"]


def _set_forms_by_path(defaults_file: Path, value: object) -> None:
    """Rewrite the temporary defaults.json: ``value`` as its forms_by_path, or no such key for None."""
    data = json.loads(defaults_file.read_text())
    data.pop("forms_by_path", None)
    if value is not None:
        data["forms_by_path"] = value
    defaults_file.write_text(json.dumps(data))
    defaults.invalidate_cache()


def test_no_path_means_no_restriction(example_defaults: Path) -> None:
    assert rules.wanted_documents({"requirement_kind": "supply"}) is None
    assert rules.wants({"requirement_kind": "supply"}, "IGCE") is True
    assert rules.wanted_documents({"purchase_path": "over_micropurchase"}) is None
    assert rules.wants({"purchase_path": "over_micropurchase"}, "FITARA Checklist") is True


def test_no_path_does_not_read_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_reading() -> dict:
        raise AssertionError("an intake with no purchase path must not consult forms_by_path")

    monkeypatch.setattr(defaults, "forms_by_path", no_reading)
    for intake in (BASE, {**BASE, "purchase_path": None}, {**BASE, "purchase_path": ""}):
        assert rules.wanted_documents(intake) is None
        assert rules.wants(intake, "IGCE") is True


@pytest.mark.parametrize("kind", ["supply", "service"])
@pytest.mark.parametrize("is_it", [False, True, None])
def test_over_micropurchase_checklist_is_the_same_as_no_path(example_defaults: Path, kind: str, is_it: bool | None) -> None:
    intake = {**BASE, "requirement_kind": kind, "is_it_purchase": is_it, "is_sole_source": True}
    assert rules.build_checklist({**intake, "purchase_path": "over_micropurchase"}) == rules.build_checklist(intake)


def test_micropurchase_gets_the_card_set(example_defaults: Path) -> None:
    assert rules.wanted_documents({**MICRO, "is_it_purchase": False}) == {
        "Statement of Need", "Package Summary", "IT Compliance Checklist"}
    assert rules.wanted_documents({**MICRO, "is_it_purchase": True}) == {
        "Statement of Need", "Package Summary", "IT Compliance Checklist", "Section 508"}
    assert rules.wants({**MICRO, "is_it_purchase": False}, "IGCE") is False
    for is_it in (False, True):
        assert rules.wants({**MICRO, "is_it_purchase": is_it}, "FITARA Checklist") is False


def test_micropurchase_checklist_drops_what_is_not_wanted(example_defaults: Path) -> None:
    by = _by_key(rules.build_checklist({**MICRO, "is_it_purchase": False}))
    assert by["requirements_document"].status == "will_generate"
    assert by["requirements_document"].document_name == "Statement of Need"
    assert by["it_checklist"].status == "will_generate"
    for key in ("igce", "fitara", "section_508", "eo_14222", "other_procurement_information"):
        assert by[key].applies is False and by[key].status == "not_applicable", key
        assert by[key].reason == "Not required for a micropurchase"
    it = _by_key(rules.build_checklist({**MICRO, "is_it_purchase": True}))
    assert it["it_checklist"].status == "will_generate" and it["section_508"].status == "will_generate"
    assert it["fitara"].status == "not_applicable"


def test_a_micropurchase_service_still_gets_a_statement_of_need(example_defaults: Path) -> None:
    by = _by_key(rules.build_checklist({**MICRO, "requirement_kind": "service"}))
    assert by["requirements_document"].source == "generated"
    assert by["requirements_document"].document_name == "Statement of Need"
    assert by["requirements_document"].status == "will_generate"
    assert by["requirements_document"].reason is None


def test_a_sole_source_micropurchase_has_no_sole_source_form(example_defaults: Path) -> None:
    by = _by_key(rules.build_checklist({**MICRO, "is_sole_source": True}))
    assert (by["sole_source"].applies, by["sole_source"].status) == (False, "not_applicable")
    assert by["sole_source"].reason == "Not required for a micropurchase"


def test_the_card_set_is_built_in_when_defaults_json_has_no_block(example_defaults: Path) -> None:
    _set_forms_by_path(example_defaults, None)
    assert defaults.forms_by_path() == {"micropurchase": {"always": CARD_ALWAYS, "it": ["Section 508"]}}
    assert rules.wanted_documents({**MICRO, "is_it_purchase": True}) == {*CARD_ALWAYS, "Section 508"}


def test_the_example_file_is_in_step_with_the_built_in_set(example_defaults: Path) -> None:
    example = json.loads((example_defaults.parent / "defaults.example.json").read_text())["forms_by_path"]
    assert {k: v for k, v in example.items() if k != "_comment"} == defaults._FORMS_BY_PATH_FALLBACK


def test_defaults_json_can_change_a_paths_forms_or_add_a_path(example_defaults: Path) -> None:
    _set_forms_by_path(example_defaults, {
        "micropurchase": {"always": ["Package Summary"]},
        "over_micropurchase": {"always": ["IGCE"], "it": ["FITARA Checklist"]},
    })
    assert rules.wanted_documents({**MICRO, "is_it_purchase": True}) == {"Package Summary"}
    assert rules.wanted_documents({"purchase_path": "over_micropurchase", "is_it_purchase": True}) == {
        "IGCE", "FITARA Checklist"}


@pytest.mark.parametrize("value", ["everything", ["Statement of Need"], 3], ids=["a-string", "a-list", "a-number"])
def test_a_malformed_forms_by_path_falls_back_to_the_built_in_set(example_defaults: Path, value: object) -> None:
    _set_forms_by_path(example_defaults, value)
    assert rules.wanted_documents({**MICRO, "is_it_purchase": False}) == set(CARD_ALWAYS)


def test_a_path_block_with_malformed_lists_wants_only_the_names_it_can_read(example_defaults: Path) -> None:
    _set_forms_by_path(example_defaults, {"micropurchase": {"always": "Statement of Need", "it": ["Section 508", 7]}})
    assert rules.wanted_documents({**MICRO, "is_it_purchase": True}) == {"Section 508"}
