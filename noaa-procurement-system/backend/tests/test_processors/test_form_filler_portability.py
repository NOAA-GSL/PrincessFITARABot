"""Targeted unit tests for new portability fills in form_filler.

Each test runs a single fill_* method against a non-GSL (AOML) defaults
config and asserts the output contains AOML values, not GSL ones, and
that no <placeholder> strings survived.
"""
from __future__ import annotations

import re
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


def test_fill_statement_of_need_renders_quote_items_as_table(filler_factory) -> None:
    """The Technical Specifications quote-item details must render as a table
    (Item/Part Number, Description, Quantity) mirroring the quote line items,
    not as a text paragraph."""
    from docx import Document

    intake = {
        "requisition_number": "PR-AOML-SON-TBL",
        "procurement_name": "UPS Replacement",
        "line_items": [
            {"description": "APC Smart-UPS 3000VA", "quantity": 2, "part_number": "SMT3000", "unit_price": 1500, "total": 3000},
            {"description": "On-site installation", "quantity": 1, "part_number": "INSTALL-01", "unit_price": 500, "total": 500},
        ],
    }
    filler = filler_factory(intake)
    out = filler.fill_statement_of_need()
    assert out is not None and out.exists()
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")

    doc = Document(docx_path)
    # Find the quote-items table by its header row.
    target = None
    for table in doc.tables:
        header = [c.text.strip() for c in table.rows[0].cells]
        if header[:3] == ["Item/Part Number", "Description", "Quantity"]:
            target = table
            break
    assert target is not None, "quote-items table not found in Statement of Need"

    body = "\n".join(
        c.text for t in doc.tables for row in t.rows for c in row.cells
    )
    assert "SMT3000" in body
    assert "APC Smart-UPS 3000VA" in body
    assert "INSTALL-01" in body
    # The placeholder must be consumed.
    full = _docx_text(docx_path)
    assert "[Insert technical specifications here]" not in full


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


def test_fill_iaa_attachment_b_omits_vendor_when_competitive(filler_factory) -> None:
    """On a competitive (non-sole-source) procurement the reselling vendor's
    name must not appear anywhere in the IAA Attachment B. The product/brand
    name is kept."""
    intake = {
        "requisition_number": "PR-AOML-VENDOR-COMP",
        "procurement_name": "Network Switches",
        "vendor_name": "Acme Reseller Inc",
        "product_name": "Cisco Catalyst",
        "estimated_value": "5000",
        "base_year_start": "06/01/2026",
        "base_year_end": "05/31/2027",
        # is_sole_source omitted -> competitive
    }
    filler = filler_factory(intake)
    out = filler.fill_iaa_attachment_b()
    assert out is not None and out.exists()
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")
    text = _docx_text(docx_path)

    assert "Acme Reseller Inc" not in text
    # The <Vendor from Quote> placeholder must still be resolved (to the brand).
    assert "<Vendor from Quote>" not in text
    assert "Cisco Catalyst" in text


def test_fill_iaa_attachment_b_names_vendor_when_sole_source(filler_factory) -> None:
    """Sole-source procurements may name the reselling vendor."""
    intake = {
        "requisition_number": "PR-AOML-VENDOR-SS",
        "procurement_name": "Proprietary Widget",
        "vendor_name": "Acme Reseller Inc",
        "is_sole_source": True,
        "estimated_value": "5000",
        "base_year_start": "06/01/2026",
        "base_year_end": "05/31/2027",
    }
    filler = filler_factory(intake)
    out = filler.fill_iaa_attachment_b()
    assert out is not None and out.exists()
    docx_path = out if out.suffix == ".docx" else out.with_suffix(".docx")
    text = _docx_text(docx_path)

    assert "Acme Reseller Inc" in text


def test_brand_name_justification_omits_vendor(filler_factory) -> None:
    """A brand-name justification (sole_source_rationale_type == "1") specifies
    the brand, not a sole vendor — the reseller name must stay off the docs even
    though is_sole_source is True. Only genuine sole-source rationales name it."""
    brand = filler_factory({
        "requisition_number": "PR-AOML-BRAND",
        "procurement_name": "UPS Replacement",
        "vendor_name": "Colorado Uninterruptible Power Service",
        "is_sole_source": True,
        "sole_source_rationale_type": "1",  # Brand Name
        "product_description": "Toshiba UPS supplied by Colorado Uninterruptible Power Service",
    })
    assert brand._should_name_vendor() is False
    # Redaction at source must have scrubbed the reseller from quote text.
    assert "Colorado Uninterruptible Power Service" not in brand.data["product_description"]
    assert "Toshiba" in brand.data["product_description"]

    # A genuine sole-source rationale still names the vendor.
    sole = filler_factory({
        "requisition_number": "PR-AOML-SS3",
        "procurement_name": "Proprietary Widget",
        "vendor_name": "Acme Reseller Inc",
        "is_sole_source": True,
        "sole_source_rationale_type": "3",  # Exclusive licensing / authorized reseller
    })
    assert sole._should_name_vendor() is True


def test_fitara_requirements_description_omits_vendor_when_competitive(filler_factory) -> None:
    """FITARA requirements description must not append the reselling vendor on
    competitive procurements, but keeps procurement/product detail."""
    competitive = filler_factory({
        "requisition_number": "PR-AOML-FITARA-VENDOR",
        "procurement_name": "Network Switches",
        "vendor_name": "Acme Reseller Inc",
    })
    desc = competitive._generate_fitara_requirements_description()
    assert "Acme Reseller Inc" not in desc
    assert "Network Switches" in desc

    sole = filler_factory({
        "requisition_number": "PR-AOML-FITARA-VENDOR-SS",
        "procurement_name": "Proprietary Widget",
        "vendor_name": "Acme Reseller Inc",
        "is_sole_source": True,
    })
    assert "Acme Reseller Inc" in sole._generate_fitara_requirements_description()


def test_competitive_redacts_vendor_from_quote_derived_fields(filler_factory) -> None:
    """On a competitive procurement the reselling vendor must be scrubbed from
    the quote-derived free-text fields (product_description, raw_text, line-item
    descriptions) at the source, so no downstream form — including the LLM
    narrative — can surface it. The product/brand name is preserved."""
    intake = {
        "requisition_number": "PR-AOML-REDACT",
        "procurement_name": "Network Switches",
        "vendor_name": "Acme Reseller Inc",
        "product_name": "Cisco Catalyst",
        "product_description": "Cisco Catalyst 9300 switches supplied by Acme Reseller Inc",
        "raw_text": "QUOTE from Acme Reseller Inc\nVendor: Acme Reseller Inc\nCisco Catalyst 9300",
        "line_items": [{"description": "Cisco Catalyst from Acme Reseller Inc", "quantity": 2}],
        # competitive (is_sole_source omitted)
    }
    f = filler_factory(intake)

    assert "Acme Reseller Inc" not in f.data["product_description"]
    # Suffix-stripped variant must go too (so "Acme Reseller" alone is caught).
    assert "Acme Reseller" not in f.data["product_description"]
    assert "Cisco Catalyst" in f.data["product_description"]  # brand kept
    assert "Acme Reseller" not in f.data["raw_text"]
    assert "Acme Reseller" not in f.data["line_items"][0]["description"]
    assert "Cisco Catalyst" in f.data["line_items"][0]["description"]


def test_iaa_llm_prompt_excludes_vendor_when_competitive(filler_factory, monkeypatch) -> None:
    """The vendor name must never reach the LLM prompt on competitive
    procurements — instruction-only suppression is unreliable."""
    from app.llm import factory

    captured: list[str] = []

    class FakeLLM:
        async def generate_content(self, prompt, ctx, max_tokens=1500):
            captured.append(prompt)
            return "Generated narrative grounded only on the product."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: FakeLLM())

    intake = {
        "requisition_number": "PR-AOML-PROMPT",
        "procurement_name": "Network Switches",
        "vendor_name": "Acme Reseller Inc",
        "product_name": "Cisco Catalyst",
        "product_description": "Cisco Catalyst 9300 switches supplied by Acme Reseller Inc",
        "raw_text": "QUOTE from Acme Reseller Inc\nVendor: Acme Reseller Inc",
        "base_year_start": "06/01/2026",
        "base_year_end": "05/31/2027",
        "estimated_value": "5000",
    }
    f = filler_factory(intake)
    f._generate_iaa_ai_content()

    assert captured, "LLM provider was not invoked"
    for prompt in captured:
        assert "Acme Reseller Inc" not in prompt
        assert "Acme Reseller" not in prompt


def test_sole_source_keeps_vendor_in_quote_fields(filler_factory) -> None:
    """Sole-source procurements keep the vendor name in quote-derived fields."""
    intake = {
        "requisition_number": "PR-AOML-REDACT-SS",
        "procurement_name": "Proprietary Widget",
        "vendor_name": "Acme Reseller Inc",
        "product_description": "Widget supplied by Acme Reseller Inc",
        "is_sole_source": True,
    }
    f = filler_factory(intake)
    assert "Acme Reseller Inc" in f.data["product_description"]


def test_fill_igce_sets_summary_contact_cells(filler_factory) -> None:
    from openpyxl import load_workbook

    intake = {
        "requisition_number": "PR-AOML-005",
        "procurement_name": "IGCE Test",
        "estimated_value": "1000",
        "requirement_kind": "supply",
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


def _noaalink_category_states(path) -> dict:
    """Map NOAALink category labels -> checked(bool) by reading the worksheet."""
    import fitz
    field_to_label = {
        "Check Box15": "Software",
        "Check Box16": "Hardware",
        "Check Box17": "Services",
        "Check Box18": "SMS",
    }
    states = {label: False for label in field_to_label.values()}
    doc = fitz.open(str(path))
    try:
        for page in doc:
            for w in page.widgets() or []:
                if w.field_name in field_to_label:
                    states[field_to_label[w.field_name]] = (w.field_value == "Yes")
    finally:
        doc.close()
    return states


def test_noaalink_infers_hardware_and_services_not_software(filler_factory) -> None:
    """A hardware buy with installation must check Hardware + Services, not
    Software — even when classified IT (the old code always checked Software)."""
    intake = {
        "requisition_number": "PR-AOML-NL-HW",
        "procurement_name": "UPS Replacement",
        "requirement_kind": "supply",
        "is_it_purchase": True,
        "product_description": "APC Smart-UPS battery backup unit including on-site installation",
        "estimated_value": "12000",
    }
    filler = filler_factory(intake)
    out = filler.fill_noaalink()
    assert out is not None and out.exists()
    states = _noaalink_category_states(out)
    assert states["Hardware"] is True
    assert states["Services"] is True
    assert states["Software"] is False


def test_noaalink_explicit_categories_override_inference(filler_factory) -> None:
    """An explicit noaalink_categories list wins over keyword inference."""
    intake = {
        "requisition_number": "PR-AOML-NL-EXPLICIT",
        "procurement_name": "UPS Replacement",
        "product_description": "APC Smart-UPS battery backup unit",  # hardware keywords
        "noaalink_categories": ["Services"],
        "estimated_value": "12000",
    }
    filler = filler_factory(intake)
    out = filler.fill_noaalink()
    states = _noaalink_category_states(out)
    assert states["Services"] is True
    assert states["Hardware"] is False
    assert states["Software"] is False


def test_noaalink_infers_software(filler_factory) -> None:
    """A software/subscription buy checks Software."""
    intake = {
        "requisition_number": "PR-AOML-NL-SW",
        "procurement_name": "Oracle Linux Support Renewal",
        "requirement_kind": "supply",
        "is_it_purchase": True,
        "product_description": "Annual software subscription license renewal",
        "estimated_value": "9000",
    }
    filler = filler_factory(intake)
    out = filler.fill_noaalink()
    states = _noaalink_category_states(out)
    assert states["Software"] is True
    assert states["Hardware"] is False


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


def test_fill_fitara_yesno_dropdown_index_matches_value(filler_factory) -> None:
    """Every Yes/No dropdown's /I (selected index) must agree with its /V.

    The FITARA template ships each Yes/No combo box with /I [1] (index of
    "No" in /Opt = [Yes, No]). fillpdf updates /V but never /I, so a field
    set to "Yes" ends up /V=Yes but /I=[1]=No. Adobe honors /I for choice
    fields, so the dropdown displays/locks to "No". fill_fitara must rewrite
    /I to match /V (and drop the spurious /AS fillpdf adds to /Ch fields).
    """
    import fitz  # PyMuPDF

    intake = {
        "requisition_number": "PR-AOML-FITARA-YN",
        "procurement_name": "Yes/No Dropdown Test",
        "is_it_purchase": True,  # drives IT="Yes", IT Validation="Yes", etc.
        "estimated_value": "10000",
    }
    filler = filler_factory(intake)
    out = filler.fill_fitara()
    assert out is not None and out.exists()

    doc = fitz.open(str(out))
    try:
        checked = 0
        for xref in range(1, doc.xref_length()):
            ft = doc.xref_get_key(xref, "FT")
            if not ft or ft[1] != "/Ch":
                continue
            v = doc.xref_get_key(xref, "V")
            opt = doc.xref_get_key(xref, "Opt")
            i = doc.xref_get_key(xref, "I")
            t = doc.xref_get_key(xref, "T")
            name = t[1] if t else "?"
            if not v or v[0] != "string" or not opt or opt[0] != "array":
                continue
            # Parse the flat string /Opt array, e.g. "[(Yes)(No)]".
            options = re.findall(r"\(([^)]*)\)", opt[1])
            assert v[1] in options, f"{name}: value {v[1]!r} not in {options}"
            expected_idx = options.index(v[1])
            assert i and i[0] == "array", f"{name}: missing /I, got {i!r}"
            actual = [int(n) for n in re.findall(r"\d+", i[1])]
            assert actual == [expected_idx], (
                f"{name}: /I {actual} points to "
                f"{[options[j] for j in actual if j < len(options)]}, "
                f"but /V is {v[1]!r} (index {expected_idx})"
            )
            # /AS is invalid on a choice field and must not survive.
            as_key = doc.xref_get_key(xref, "AS")
            assert as_key == ("null", "null"), f"{name}: stray /AS {as_key!r}"
            checked += 1
        assert checked > 0, "no Yes/No dropdowns found to verify"
    finally:
        doc.close()


def test_fill_fitara_no_period_of_performance_shows_na(filler_factory) -> None:
    """When the procurement has no period of performance, FITARA's PoP field
    renders 'N/A' instead of a dangling 'to'."""
    from pypdf import PdfReader

    intake = {
        "requisition_number": "PR-AOML-NOPOP",
        "procurement_name": "UPS Replacement",
        "requirement_kind": "service",
        "is_it_purchase": True,
        "estimated_value": "10000",
        "no_period_of_performance": True,
    }
    filler = filler_factory(intake)
    out = filler.fill_fitara()
    assert out is not None and out.exists()

    field_values: dict[str, str] = {}
    for page in PdfReader(out).pages:
        for annot_ref in (page.get("/Annots") or []):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") == "/Widget":
                name = annot.get("/T")
                value = annot.get("/V")
                if name is not None and value is not None:
                    field_values.setdefault(str(name), str(value))

    assert field_values.get("Contract Period of Performance") == "N/A"


def test_fill_igce_no_period_of_performance_shows_na(filler_factory) -> None:
    """IGCE Summary PoP cell and Base Year header render 'N/A' when there is
    no period of performance (no dangling dash)."""
    from openpyxl import load_workbook

    intake = {
        "requisition_number": "PR-AOML-NOPOP-IGCE",
        "procurement_name": "UPS Replacement",
        "estimated_value": "1000",
        "requirement_kind": "supply",
    }
    filler = filler_factory(intake)
    out = filler.fill_igce()
    assert out is not None and out.exists()
    wb = load_workbook(out, data_only=False)
    assert wb["Summary"]["C12"].value == "N/A, estimated delivery TBD"
    assert wb["Base Year"]["B2"].value == "BASE YEAR: N/A"


def test_extract_office_abbreviation_helper_removed() -> None:
    """Regression test: the deprecated helper must be gone — callers should
    read defaults.office['abbreviation'] directly (PR 1 guarantees it's set).
    """
    from app.processors import form_filler

    assert not hasattr(form_filler.NOAAFormFiller, "_extract_office_abbreviation")
