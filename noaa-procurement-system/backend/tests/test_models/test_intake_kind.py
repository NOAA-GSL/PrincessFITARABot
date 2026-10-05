"""Intake models carry requirement_kind and checklist ticks; requirement_type is gone."""
import pytest
from pydantic import ValidationError

from app.models import IntakeCreate, IntakeData, IntakeUpdate
from app.models.checklist import ChecklistEntry, ProvidedMark


def test_intake_create_kind_is_optional_and_validated() -> None:
    assert IntakeCreate(requisition_number="PR-1", procurement_name="X").requirement_kind is None
    assert IntakeCreate(requisition_number="PR-1", procurement_name="X", requirement_kind="service").requirement_kind == "service"
    with pytest.raises(ValidationError):
        IntakeCreate(requisition_number="PR-1", procurement_name="X", requirement_kind="IT")


def test_intake_data_defaults() -> None:
    data = IntakeData(requisition_number="PR-1", procurement_name="X")
    assert data.requirement_kind == "supply"
    assert data.requirement_kind_reason is None
    assert data.checklist_provided == {}
    assert not hasattr(data, "requirement_type")


def test_intake_update_accepts_kind_and_reason() -> None:
    upd = IntakeUpdate(requirement_kind="service", requirement_kind_reason="Found 'license' in the title.")
    assert upd.model_dump(exclude_unset=True) == {
        "requirement_kind": "service",
        "requirement_kind_reason": "Found 'license' in the title.",
    }


def test_provided_mark_and_entry_shapes() -> None:
    mark = ProvidedMark(provided_at="2026-10-05T00:00:00+00:00")
    assert mark.note is None
    entry = ChecklistEntry(key="igce", title="IGCE", source="generated", applies=True, status="will_generate")
    assert entry.reason is None and entry.download_url is None
    with pytest.raises(ValidationError):
        ChecklistEntry(key="igce", title="IGCE", source="generated", applies=True, status="done")
