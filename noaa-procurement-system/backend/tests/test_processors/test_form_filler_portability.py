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
