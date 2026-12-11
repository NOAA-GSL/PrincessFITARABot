"""A form that could not be made is logged by the type of its error, never by the error's text.

The text can hold what the form was being made from: an error of the disk
names the file, and the name of a document holds the requisition number;
a library's error quotes the value it could not take, which is what a
person typed. What a log may say of an error is app.log_detail's to decide.
"""
import errno
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from app.processors.form_filler import NOAAFormFiller
from tests.test_preparation.test_what_reaches_a_model import TEMPLATES

TYPED = "Secret title zqxj"


class _Intake(dict):
    """An intake that fails whoever reads it, once ``error`` is set: every form begins by reading it.

    All but whether the form is wanted at all, which two of the forms ask before they begin.
    """
    error: Exception | None = None

    def get(self, key: str, default: Any = None) -> Any:
        if self.error is not None and key not in ("is_sole_source", "is_it_purchase"):
            raise self.error
        return super().get(key, default)


def _filler(tmp_path: Path) -> NOAAFormFiller:
    intake = _Intake(requisition_number="REQ-1", procurement_name=TYPED, estimated_value="300.00", office="Lab",
                     is_sole_source=True, sole_source_rationale_type="2")
    return NOAAFormFiller(intake, tmp_path / "out", TEMPLATES)


FORMS = {
    "fill_igce": "Failed to fill IGCE",
    "fill_statement_of_need": "Failed to fill Statement of Need",
    "fill_iaa_attachment_b": "Failed to fill IAA Attachment B",
    "fill_brand_sole_source": "Failed to fill Brand/Sole Source",
    "fill_section_508": "Failed to fill Section 508",
    "fill_noaalink": "Failed to fill NOAALink",
    "fill_fitara": "Failed to fill FITARA Checklist",
    "fill_it_compliance_checklist": "Failed to fill IT Compliance Checklist",
}


@pytest.mark.parametrize("method", FORMS)
def test_a_form_that_fails_with_an_error_s_own_words_is_logged_by_the_error_s_type(
        tmp_path: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture, method: str) -> None:
    form = _filler(tmp_path)
    form.data.error = ValueError(f"{TYPED!r} cannot be used in worksheets.")
    with caplog.at_level(logging.DEBUG):
        assert getattr(form, method)() is None
    said = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said == [f"{FORMS[method]} (ValueError)"]
    assert "zqxj" not in caplog.text and not any(record.exc_info for record in caplog.records)


@pytest.mark.parametrize("method", FORMS)
def test_a_form_that_fails_for_the_disk_is_logged_with_the_error_s_number_and_not_the_file_s_name(
        tmp_path: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture, method: str) -> None:
    form = _filler(tmp_path)
    form.data.error = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), f"/out/{TYPED}.docx")
    with caplog.at_level(logging.DEBUG):
        assert getattr(form, method)() is None
    said = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said == [f"{FORMS[method]} (OSError, errno {errno.ENOSPC}: {os.strerror(errno.ENOSPC)})"]
    assert "zqxj" not in caplog.text and "/out/" not in caplog.text


@pytest.mark.parametrize(("method", "begins"), [
    ("_sync_choice_indices", "Failed to sync choice indices in form.pdf ("),
    ("_clear_signature_fields", "Failed to clear signature fields in form.pdf ("),
    ("_add_signature_fields_to_sole_source", "Failed to add signature fields to PDF ("),
])
def test_a_pdf_that_cannot_be_opened_is_logged_by_its_own_name_and_the_error_s_type(
        tmp_path: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture, method: str, begins: str) -> None:
    """The library's error says the whole path. The log says the file's name, as the lines beside it do."""
    missing = tmp_path / "folder zqxj" / "form.pdf"
    with caplog.at_level(logging.DEBUG):
        getattr(_filler(tmp_path), method)(missing)
    [said] = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said.startswith(begins) and said.endswith(")"), said
    assert "zqxj" not in said and "/" not in said.removeprefix("Failed to add signature fields to PDF")


def test_radio_buttons_that_cannot_be_set_are_logged_by_the_file_s_name_and_the_error_s_type(
        tmp_path: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    missing = tmp_path / "folder zqxj" / "form.pdf"
    with caplog.at_level(logging.DEBUG):
        _filler(tmp_path)._set_radio_buttons(missing, {"A field": "Yes"})
    [said] = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said.startswith("Failed to set radio buttons in form.pdf (") and "zqxj" not in said


def test_a_conversion_to_pdf_that_fails_is_logged_by_the_error_s_type_and_not_by_the_command(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    """An error of the program that was started repeats its command, and in it the path of the document."""
    def ran_out(command: list[str], **_: Any) -> None:
        raise subprocess.TimeoutExpired(command, 30)

    monkeypatch.setattr(subprocess, "run", ran_out)
    document = tmp_path / f"{TYPED}.docx"
    document.write_bytes(b"not a document")
    with caplog.at_level(logging.DEBUG):
        assert _filler(tmp_path)._convert_to_pdf(document) is None
    said = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said == ["PDF conversion failed (TimeoutExpired)"]
    assert "zqxj" not in caplog.text


class _NoCellValue:
    """Something a cell cannot take; what it says of itself is what a person typed."""

    def __repr__(self) -> str:
        return "Secret title zqxj"

    __str__ = __repr__


def test_a_cell_that_cannot_be_set_is_logged_by_the_type_of_the_error_and_the_cell_s_place(
        tmp_path: Path, example_defaults: Path, caplog: pytest.LogCaptureFixture) -> None:
    sheet = openpyxl.Workbook().active
    with caplog.at_level(logging.DEBUG):
        _filler(tmp_path)._set_cell(sheet, "C6", _NoCellValue())
    said = [record.getMessage() for record in caplog.records if "Could not set cell" in record.getMessage()]
    assert said == ["Could not set cell C6 (ValueError)"]
    assert "zqxj" not in caplog.text and sheet["C6"].value is None


def test_the_it_compliance_checklist_is_logged_without_the_signer_s_name_and_without_the_amount(
        tmp_path: Path, caplog: pytest.LogCaptureFixture, example_defaults: Path) -> None:
    """The line said "CISO=<name>" and "total_with_fee=$...": a person's name and what the purchase costs."""
    import json

    from app import defaults
    settings = json.loads(example_defaults.read_text())
    settings["contacts"]["isso"]["name"] = "Ignatius Wolfram"
    settings["contacts"]["itso"]["name"] = "Hortensia Quill"
    example_defaults.write_text(json.dumps(settings))
    defaults.invalidate_cache()
    form = NOAAFormFiller({"requisition_number": "REQ-1", "procurement_name": "Printer", "estimated_value": "4321.99",
                           "is_it_purchase": True}, tmp_path / "out", TEMPLATES)
    with caplog.at_level(logging.DEBUG):
        made = form.fill_it_compliance_checklist()
    assert made is not None
    assert "Created IT Compliance Checklist: " in caplog.text
    for unsaid in ("Wolfram", "Quill", "CISO=", "4321", "4,321", "4,451", "total_with_fee"):
        assert unsaid not in caplog.text, unsaid

