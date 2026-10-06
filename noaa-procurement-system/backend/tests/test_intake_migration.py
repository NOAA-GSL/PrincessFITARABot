"""One-time migration of intake files from requirement_type to requirement_kind."""
from app.intake_migration import migrate_intake


def _legacy(**fields):
    return {"id": "PR-1", "requisition_number": "PR-1", "procurement_name": "Rack servers",
            "contract_type": "FFP", **fields}


def test_services_becomes_service() -> None:
    data = _legacy(requirement_type="Services")
    assert migrate_intake(data) is True
    assert data["requirement_kind"] == "service"
    assert "requirement_type" not in data
    assert data["requirement_kind_reason"] is None
    assert data["checklist_provided"] == {}


def test_supplies_becomes_supply() -> None:
    data = _legacy(requirement_type="Supplies")
    migrate_intake(data)
    assert data["requirement_kind"] == "supply"


def test_it_with_period_becomes_service_and_it() -> None:
    data = _legacy(requirement_type="IT", base_year_start="2026-06-01", base_year_end="2027-05-31",
                   no_period_of_performance=False, is_it_purchase=None)
    migrate_intake(data)
    assert data["requirement_kind"] == "service"
    assert data["is_it_purchase"] is True


def test_it_without_dates_or_with_override_becomes_supply() -> None:
    data = _legacy(requirement_type="IT", base_year_start="2026-06-01", base_year_end=None)
    migrate_intake(data)
    assert data["requirement_kind"] == "supply"
    assert data["is_it_purchase"] is True

    data = _legacy(requirement_type="IT", base_year_start="2026-06-01", base_year_end="2027-05-31",
                   no_period_of_performance=True)
    migrate_intake(data)
    assert data["requirement_kind"] == "supply"
    assert data["no_period_of_performance"] is True


def test_explicit_it_flag_is_kept() -> None:
    data = _legacy(requirement_type="IT", is_it_purchase=False)
    migrate_intake(data)
    assert data["is_it_purchase"] is False


def test_no_type_at_all_uses_the_title() -> None:
    data = _legacy(procurement_name="Adobe license renewal")
    migrate_intake(data)
    assert data["requirement_kind"] == "service"
    assert data["requirement_kind_reason"] == "Found 'license' in the title."


def test_current_file_is_untouched() -> None:
    data = _legacy(requirement_kind="service", requirement_kind_reason=None, checklist_provided={})
    before = dict(data)
    assert migrate_intake(data) is False
    assert data == before


def test_checklist_provided_that_is_not_a_dict_becomes_empty() -> None:
    for stored in (None, ["eo_14222"]):
        data = _legacy(requirement_kind="service", requirement_kind_reason=None, checklist_provided=stored)
        assert migrate_intake(data) is True
        assert data["checklist_provided"] == {}


def test_malformed_marks_are_dropped_and_good_ones_kept() -> None:
    good = {"note": "Drive link", "provided_at": "2026-10-01T00:00:00"}
    data = _legacy(
        requirement_kind="service", requirement_kind_reason=None,
        checklist_provided={
            "igce": good, "eo_14222": "yes", "sole_source": {"note": "x"},
            "section_508": {"note": 5, "provided_at": "2026-10-01"}, "other": {"provided_at": None},
        },
    )
    assert migrate_intake(data) is True
    assert data["checklist_provided"] == {"igce": good}


def test_well_formed_marks_report_no_change() -> None:
    marks = {"igce": {"note": None, "provided_at": "2026-10-01"}, "eo_14222": {"provided_at": "2026-10-02"}}
    data = _legacy(requirement_kind="service", requirement_kind_reason=None, checklist_provided=dict(marks))
    assert migrate_intake(data) is False
    assert data["checklist_provided"] == marks
