"""The PR number a requestor already has: kept on the intake, and given by the forms as the requisition number."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes.preparations import PreparationRequest
from app.processors.form_filler import NOAAFormFiller
from tests.test_api.test_preparations_api import BODY, on  # noqa: F401  (a fixture)
from tests.test_api.test_service_api import NEW, TOKEN

URL = "/api/service/intakes"


def stored(output_dir: Path) -> dict:
    return json.loads((output_dir / "sessions" / "intake-PROC-2026-0001.json").read_text())


def test_the_pr_number_is_kept_on_the_intake_and_the_reference_stays_its_id(
        client: TestClient, on: None, temp_output_dir: Path) -> None:  # noqa: F811
    assert client.post(URL, json={**NEW, "pr_number": "  PR-26-00417\x0b "}, headers=TOKEN).status_code == 200
    kept = stored(temp_output_dir)
    assert kept["pr_number"] == "PR-26-00417"
    assert kept["id"] == kept["requisition_number"] == "PROC-2026-0001"


def test_a_pr_number_taken_off_the_request_is_taken_off_the_intake(
        client: TestClient, on: None, temp_output_dir: Path) -> None:  # noqa: F811
    client.post(URL, json={**NEW, "pr_number": "PR-26-00417"}, headers=TOKEN)
    assert client.post(URL, json=NEW, headers=TOKEN).status_code == 200
    assert stored(temp_output_dir)["pr_number"] is None
    client.post(URL, json={**NEW, "pr_number": "   "}, headers=TOKEN)
    assert stored(temp_output_dir)["pr_number"] is None


@pytest.mark.parametrize("sent", ["x" * 101, 7, ["PR-1"]])
def test_a_pr_number_that_is_too_long_or_no_text_is_refused(sent: object, client: TestClient, on: None) -> None:  # noqa: F811
    assert client.post(URL, json={**NEW, "pr_number": sent}, headers=TOKEN).status_code == 422


def test_a_preparations_pr_number_goes_to_the_intake_and_not_to_the_brief() -> None:
    request = PreparationRequest(**{**BODY, "pr_number": " PR-26-00417 "})
    assert request.intake().pr_number == "PR-26-00417"
    assert "PR-26-00417" not in repr(request.brief())
    assert PreparationRequest(**BODY).intake().pr_number is None


@pytest.mark.parametrize(("intake", "shown", "in_file_names"), [
    ({"requisition_number": "PROC-2026-0001", "pr_number": "PR-26-00417"}, "PR-26-00417", "PR-26-00417"),
    # What a file name cannot hold becomes a dash; the forms give the number as typed.
    ({"requisition_number": "PROC-2026-0001", "pr_number": " NRMJ5000 26/00417: a\\b "}, "NRMJ5000 26/00417: a\\b",
     "NRMJ5000-26-00417-a-b"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": "../.."}, "../..", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": None}, "PROC-2026-0001", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": "  "}, "PROC-2026-0001", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001"}, "PROC-2026-0001", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": 7}, "PROC-2026-0001", "PROC-2026-0001"),
])
def test_the_forms_give_the_pr_number_and_the_files_are_named_for_it(
        intake: dict, shown: str, in_file_names: str, tmp_path: Path) -> None:
    filler = NOAAFormFiller(intake, tmp_path, tmp_path)
    assert filler.shown_number == shown and filler.file_ref == in_file_names


# ── what the forms say ───────────────────────────────────────────────────────
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
SERVICE = {"requisition_number": "PROC-2026-0001", "pr_number": "PR-26-00417", "procurement_name": "Plotting software",
           "requirement_kind": "service", "is_it_purchase": True, "ict_item_name": None,
           "base_year_start": "2027-01-01", "base_year_end": "2027-12-31", "purpose": "To plot.", "background": "Needed."}


def _statement(intake: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    from docx import Document
    filler = NOAAFormFiller(intake, tmp_path, TEMPLATES)
    monkeypatch.setattr(filler, "_convert_to_pdf", lambda path: None)    # the Word file is what is read here
    made = filler.fill_statement_of_need()
    assert made is not None
    return made, "\n".join(paragraph.text for paragraph in Document(made).paragraphs)


def test_the_statement_of_need_is_named_for_the_pr_number_and_gives_a_services_period(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made, text = _statement(SERVICE, tmp_path, monkeypatch)
    assert made.name == "Statement_Of_Need-PR-26-00417.docx"
    assert "Requisition Number:  PR-26-00417" in text
    assert "DELIVERY SCHEDULE:  Period of performance: 2027-01-01 to 2027-12-31" in text


@pytest.mark.parametrize(("changes", "schedule"), [
    ({"delivery_schedule": "2027-01-15"}, "Period of performance: 2027-01-01 to 2027-12-31. Delivery: 2027-01-15"),
    ({"base_year_end": None}, "Period of performance: TBD"),
    ({"no_period_of_performance": True}, "TBD"),
    ({"requirement_kind": "supply", "delivery_schedule": "2027-01-15"}, "2027-01-15"),
    ({"requirement_kind": "supply"}, "TBD"),
])
def test_the_statement_of_needs_schedule_follows_the_kind(
        changes: dict, schedule: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, text = _statement({**SERVICE, **changes}, tmp_path, monkeypatch)
    assert f"DELIVERY SCHEDULE:  {schedule}\n" in text + "\n"


@pytest.mark.parametrize(("named", "item"), [(None, "Plotting software"), ("", "Plotting software"),
                                             ("Plotter licence", "Plotter licence")])
def test_the_508_checklist_names_the_ict_item_when_the_intake_does_not(
        named: str | None, item: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An intake the workflow app made holds no ICT item name (None): the item is then what is being bought."""
    from fillpdf import fillpdfs
    written: dict = {}
    monkeypatch.setattr(fillpdfs, "write_fillable_pdf",
                        lambda template, output, data, *a, **k: written.update(data) or Path(output).write_bytes(b"%PDF"))
    made = NOAAFormFiller({**SERVICE, "ict_item_name": named}, tmp_path, TEMPLATES).fill_section_508()
    assert made is not None and made.name == "Section508_Checklist-PR-26-00417.pdf"
    assert written["Name of ICT Item"] == item and written["Requisition No"] == "PR-26-00417"
    assert "None" not in written["SystemProduct Name"] and item in written["SystemProduct Name"]
