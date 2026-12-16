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
    ({"requisition_number": "PROC-2026-0001", "pr_number": "PR-26-00417"}, "PR-26-00417", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": None}, "PROC-2026-0001", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": "  "}, "PROC-2026-0001", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001"}, "PROC-2026-0001", "PROC-2026-0001"),
    ({"requisition_number": "PROC-2026-0001", "pr_number": 7}, "PROC-2026-0001", "PROC-2026-0001"),
])
def test_the_forms_give_the_pr_number_and_the_files_keep_the_reference(
        intake: dict, shown: str, in_file_names: str, tmp_path: Path) -> None:
    filler = NOAAFormFiller(intake, tmp_path, tmp_path)
    assert filler.shown_number == shown and filler.file_ref == in_file_names
