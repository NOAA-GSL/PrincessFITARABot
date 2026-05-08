"""Targeted unit tests for new portability fills in form_filler.

Each test runs a single fill_* method against a non-GSL (AOML) defaults
config and asserts the output contains AOML values, not GSL ones, and
that no <placeholder> strings survived.
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("aoml_defaults")


def _docx_text(path: Path) -> str:
    """Concatenate all paragraph + table-cell text in a .docx as one string."""
    from docx import Document
    doc = Document(path)
    chunks = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                chunks.extend(p.text for p in cell.paragraphs)
    return "\n".join(chunks)


def test_fill_brand_sole_source_replaces_new_placeholders(filler_factory) -> None:
    intake = {
        "requisition_number": "PR-AOML-001",
        "procurement_name": "Test Product",
        "is_sole_source": True,
        "sole_source_rationale_type": "2",
        "sole_source_rationale": "Compatibility reasoning.",
        "estimated_value": "10000",
        "delivery_schedule": "06/01/2026",
    }
    filler = filler_factory(intake)
    out = filler.fill_brand_sole_source()
    assert out is not None and out.exists()
    # The fill_brand_sole_source() result is normally a PDF (post _convert_to_pdf);
    # the converter may not be available in tests, so it falls back to the .docx.
    # If the path is .pdf, fall back to the same name with .docx extension.
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")
    text = _docx_text(docx_path)

    # New per-team values present
    assert "OAR/AOML" in text
    assert "Alice Tester" in text
    assert "Lead PM" in text

    # Old placeholders gone
    assert "<Line Office>" not in text
    assert "<Task Manager Name>" not in text
    assert "<Task Manager Title>" not in text

    # GSL leakage prevented
    assert "OAR/ GSL" not in text
    assert "Jenny Fox" not in text


def test_fill_statement_of_need_replaces_points_of_contact(filler_factory) -> None:
    intake = {
        "requisition_number": "PR-AOML-002",
        "procurement_name": "Test SoN",
    }
    filler = filler_factory(intake)
    out = filler.fill_statement_of_need()
    assert out is not None and out.exists()
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")
    text = _docx_text(docx_path)

    expected = "POINTS OF CONTACT: Alice Tester, Lead PM, NOAA Atlantic Oceanographic and Meteorological Laboratory"
    assert expected in text
    assert "[Insert Task Manager Name, Task Manager Title, Organization Name here]" not in text


def test_fill_statement_of_need_drops_empty_title(filler_factory, monkeypatch) -> None:
    """When task_manager.title is empty, no double comma in POINTS OF CONTACT."""
    from app import defaults as defaults_module

    # Patch contacts() to return an empty title for task_manager.
    real = defaults_module.contacts
    def _empty_title():
        c = {**real()}
        c["task_manager"] = {**c["task_manager"], "title": ""}
        return c
    monkeypatch.setattr(defaults_module, "contacts", _empty_title)

    intake = {"requisition_number": "PR-AOML-003", "procurement_name": "Test"}
    filler = filler_factory(intake)
    out = filler.fill_statement_of_need()
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")
    text = _docx_text(docx_path)

    expected = "POINTS OF CONTACT: Alice Tester, NOAA Atlantic Oceanographic and Meteorological Laboratory"
    assert expected in text
    assert ", , " not in text  # No empty-title double comma


def test_fill_iaa_attachment_b_replaces_new_placeholders(filler_factory) -> None:
    intake = {
        "requisition_number": "PR-AOML-004",
        "procurement_name": "IAA Test",
        "estimated_value": "5000",
        "base_year_start": "06/01/2026",
        "base_year_end": "05/31/2027",
        "vendor_name": "Test Vendor",
    }
    filler = filler_factory(intake)
    out = filler.fill_iaa_attachment_b()
    assert out is not None and out.exists()
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")
    text = _docx_text(docx_path)

    # New per-team values present
    assert "Dave POC" in text
    assert "dave@noaa.gov" in text
    assert "OAR/AOML" in text
    assert "NOAA Atlantic Oceanographic and Meteorological Laboratory" in text
    # Uppercase variant must also be filled
    assert "NOAA ATLANTIC OCEANOGRAPHIC AND METEOROLOGICAL LABORATORY" in text

    # Old placeholders gone
    assert "<IAA_POC Name>" not in text
    assert "<IAA_POC Email>" not in text
    assert "<Line Office>" not in text
    assert "<Organization Name>" not in text
    assert "<ORGANIZATION NAME>" not in text

    # GSL leakage prevented
    assert "OAR/ GSL" not in text
    assert "Melissa Petty" not in text


def test_fill_igce_sets_summary_contact_cells(filler_factory) -> None:
    from openpyxl import load_workbook

    intake = {
        "requisition_number": "PR-AOML-005",
        "procurement_name": "IGCE Test",
        "estimated_value": "1000",
        "requirement_type": "Supplies",
    }
    filler = filler_factory(intake)
    out = filler.fill_igce()
    assert out is not None and out.exists()
    wb = load_workbook(out, data_only=False)
    summary = wb["Summary"]
    assert summary["C9"].value == "Alice Tester"
    assert summary["C10"].value == "305-555-0101"


def test_fill_noaalink_uses_per_team_defaults(filler_factory) -> None:
    from pypdf import PdfReader

    intake = {
        "requisition_number": "PR-AOML-006",
        "procurement_name": "NOAALink Test",
        "estimated_value": "10000",
    }
    filler = filler_factory(intake)
    out = filler.fill_noaalink()
    assert out is not None and out.exists()

    # Read field values by walking page annotations directly. fillpdfs writes
    # to widget annotations on each page, but the AcroForm /Fields tree
    # (which pypdf.get_fields() walks) doesn't always carry page-2+ values —
    # they only live on the page annotation. Walking annotations is the
    # canonical way to verify what's actually in the rendered PDF.
    field_values: dict[str, str] = {}
    for page in PdfReader(out).pages:
        for annot_ref in (page.get("/Annots") or []):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") == "/Widget":
                name = annot.get("/T")
                value = annot.get("/V")
                if name is not None and value is not None:
                    # First occurrence wins (top-level form annotations match before kids).
                    field_values.setdefault(str(name), str(value))

    assert field_values.get("Text2") == "OAR/AOML"
    assert field_values.get("Text3") == "NOAA Atlantic Oceanographic and Meteorological Laboratory"
    assert field_values.get("Text4") == "Alice Tester"
    assert field_values.get("Text5") == "305-555-0101"
    assert field_values.get("Text22") == "NOAA9999"
    # ITIA empty (intake doesn't set it) — placeholder must NOT survive
    assert field_values.get("Text20", "") != "<ITIA Number>"


def test_fill_section_508_uses_per_team_defaults(filler_factory) -> None:
    from pypdf import PdfReader

    intake = {
        "requisition_number": "PR-AOML-007",
        "procurement_name": "508 Test Item",
        "is_it_purchase": True,
        "section_508_applicable": True,
        "ict_item_name": "Test Software",
    }
    filler = filler_factory(intake)
    out = filler.fill_section_508()
    assert out is not None and out.exists()

    # Walk page annotations to read field values (fillpdfs writes there;
    # pypdf.get_fields() only walks /AcroForm/Fields and may miss page 2+).
    field_values: dict[str, str] = {}
    for page in PdfReader(out).pages:
        for annot_ref in (page.get("/Annots") or []):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") == "/Widget":
                name = annot.get("/T")
                value = annot.get("/V")
                if name is not None and value is not None:
                    field_values.setdefault(str(name), str(value))

    assert field_values.get("Office") == "OAR/AOML/NOAA Atlantic Oceanographic and Meteorological Laboratory"
    assert field_values.get("Contact Person") == "Alice Tester"
    assert field_values.get("Telephone") == "305-555-0101"
    assert field_values.get("SystemProduct Name", "").startswith("NOAA9999 - ")
    assert field_values.get("SystemProduct Name", "").endswith("Test Software")
    # NOTE: the field name has TWO spaces between "Review" and "Name"
    assert field_values.get("Approving Official Review  Name") == "Alice Tester"
    assert "Jennifer Fox" not in (field_values.get("Approving Official Review  Name") or "")


def test_fill_fitara_uses_per_team_defaults(filler_factory) -> None:
    from pypdf import PdfReader

    intake = {
        "requisition_number": "PR-AOML-008",
        "procurement_name": "FITARA Test",
        "is_it_purchase": True,
        "estimated_value": "10000",
    }
    filler = filler_factory(intake)
    out = filler.fill_fitara()
    assert out is not None and out.exists()

    # Walk page annotations to read field values.
    field_values: dict[str, str] = {}
    for page in PdfReader(out).pages:
        for annot_ref in (page.get("/Annots") or []):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") == "/Widget":
                name = annot.get("/T")
                value = annot.get("/V")
                if name is not None and value is not None:
                    field_values.setdefault(str(name), str(value))

    assert field_values.get("POC Name") == "Alice Tester"
    assert field_values.get("LabBranchDN") == "OAR/AOML/AOML"
    assert field_values.get("FISMA System ID") == "NOAA9999"


def test_fill_fitara_leaves_signature_fields_blank(filler_factory) -> None:
    """The Senior IT Manager and ACIO signature fields must stay truly blank
    so Acrobat does not paint a 'Click to sign' placeholder over them.
    The template ships with a /TU "Click to sign" tooltip and an /AP stream;
    fill_fitara must strip those (along with /V) post-fill.
    """
    import fitz  # PyMuPDF

    intake = {
        "requisition_number": "PR-AOML-FITARA-SIG",
        "procurement_name": "Sig Field Test",
        "is_it_purchase": True,
        "estimated_value": "10000",
    }
    filler = filler_factory(intake)
    out = filler.fill_fitara()
    assert out is not None and out.exists()

    doc = fitz.open(str(out))
    sig_xrefs = []
    try:
        for page in doc:
            for w in page.widgets() or []:
                ft = doc.xref_get_key(w.xref, "FT")
                if not ft or ft[1] != "/Sig":
                    continue
                sig_xrefs.append((w.field_name, w.xref))
                for key in ("V", "AP", "TU"):
                    val = doc.xref_get_key(w.xref, key)
                    assert val == ("null", "null"), (
                        f"{w.field_name}: expected /{key} cleared, got {val!r}"
                    )
    finally:
        doc.close()

    # Sanity: the FITARA template ships with two signature fields.
    sig_names = {n for n, _ in sig_xrefs}
    assert "Senior IT MAnager Name" in sig_names
    assert "ACIO Name & Signature" in sig_names


def test_extract_office_abbreviation_helper_removed() -> None:
    """Regression test: the deprecated helper must be gone — callers should
    read defaults.office['abbreviation'] directly (PR 1 guarantees it's set).
    """
    from app.processors import form_filler

    assert not hasattr(form_filler.NOAAFormFiller, "_extract_office_abbreviation")
