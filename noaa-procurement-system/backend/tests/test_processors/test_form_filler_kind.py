"""Period of performance vs. delivery date, by requirement kind."""
from pathlib import Path

import pytest


def _pdf_fields(path: Path) -> dict[str, str]:
    from pypdf import PdfReader
    values: dict[str, str] = {}
    for page in PdfReader(path).pages:
        for annot_ref in (page.get("/Annots") or []):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") == "/Widget":
                name, value = annot.get("/T"), annot.get("/V")
                if name is not None and value is not None:
                    values.setdefault(str(name), str(value))
    return values


SUPPLY = {"requisition_number": "PR-KIND-SUP", "procurement_name": "UPS Replacement",
          "requirement_kind": "supply", "is_it_purchase": True, "estimated_value": "10000",
          "delivery_schedule": "2026-07-01"}
SERVICE = {"requisition_number": "PR-KIND-SVC", "procurement_name": "Backup subscription",
           "requirement_kind": "service", "is_it_purchase": True, "estimated_value": "10000",
           "base_year_start": "2026-06-01", "base_year_end": "2027-05-31"}


def test_fitara_supply_prints_the_delivery_date(filler_factory) -> None:
    out = filler_factory(SUPPLY).fill_fitara()
    assert _pdf_fields(out)["Contract Period of Performance"] == "Estimated delivery: 2026-07-01"


def test_fitara_supply_without_date_prints_tbd(filler_factory) -> None:
    out = filler_factory({**SUPPLY, "delivery_schedule": None}).fill_fitara()
    assert _pdf_fields(out)["Contract Period of Performance"] == "Estimated delivery: TBD"


def test_fitara_service_prints_the_period_or_na_with_override(filler_factory) -> None:
    assert _pdf_fields(filler_factory(SERVICE).fill_fitara())["Contract Period of Performance"] == "2026-06-01 to 2027-05-31"
    override = filler_factory({**SERVICE, "no_period_of_performance": True}).fill_fitara()
    assert _pdf_fields(override)["Contract Period of Performance"] == "N/A"


def test_igce_cells_by_kind(filler_factory) -> None:
    from openpyxl import load_workbook
    wb = load_workbook(filler_factory(SUPPLY).fill_igce(), data_only=False)
    assert wb["Summary"]["C12"].value == "N/A, estimated delivery 2026-07-01"
    assert wb["Base Year"]["B2"].value == "BASE YEAR: N/A"
    wb = load_workbook(filler_factory(SERVICE).fill_igce(), data_only=False)
    assert wb["Summary"]["C12"].value == "2026-06-01 to 2027-05-31"
    assert wb["Base Year"]["B2"].value == "BASE YEAR: 2026-06-01 - 2027-05-31"


def test_it_determinations_read_only_the_flag_and_the_kind(filler_factory) -> None:
    non_it_supply = filler_factory({**SUPPLY, "is_it_purchase": False})
    assert non_it_supply._is_it_for_508() is False
    assert non_it_supply._is_it_for_fitara() is False
    non_it_service = filler_factory({**SERVICE, "is_it_purchase": False})
    assert non_it_service._is_it_for_508() is False
    assert non_it_service._is_it_for_fitara() is True
    assert filler_factory({**SUPPLY, "is_it_purchase": None})._is_it_for_508() is False


def test_igce_section_by_kind(filler_factory) -> None:
    assert filler_factory({**SUPPLY, "is_it_purchase": False})._select_igce_section() == "supplies"
    assert filler_factory(SUPPLY)._select_igce_section() == "equipment"
    assert filler_factory({**SUPPLY, "product_description": "Backup software"})._select_igce_section() == "software"
    assert filler_factory({**SERVICE, "product_description": "Janitorial"})._select_igce_section() == "other"
    assert filler_factory({**SERVICE, "product_description": "Annual license"})._select_igce_section() == "software"


def test_narrative_variant(filler_factory) -> None:
    assert "IT infrastructure" in filler_factory(SUPPLY)._templated_purpose()
    assert "These supplies" in filler_factory({**SUPPLY, "is_it_purchase": False})._templated_purpose()
    assert "These services" in filler_factory({**SERVICE, "is_it_purchase": False})._templated_purpose()
    assert "Software/System Requirements" in filler_factory(SERVICE)._templated_technical_specs()
    assert "General Requirements" in filler_factory({**SERVICE, "is_it_purchase": False})._templated_technical_specs()


def test_noaalink_inference_by_kind(filler_factory) -> None:
    # A keyword-free name: "UPS" in SUPPLY's own name is itself a hardware keyword.
    supply = {**SUPPLY, "procurement_name": "Office order"}
    assert "Hardware" in filler_factory({**supply, "product_description": "Cabinet"})._infer_noaalink_categories()
    assert "Hardware" not in filler_factory({**supply, "product_description": "Backup software"})._infer_noaalink_categories()
    assert "Services" in filler_factory({**SERVICE, "product_description": "Janitorial"})._infer_noaalink_categories()
    # With no keyword at all the kind alone decides, IT or not; never an empty list.
    for is_it in (True, False, None):
        assert filler_factory({**supply, "is_it_purchase": is_it})._infer_noaalink_categories() == ["Hardware"]
        service = {**SERVICE, "procurement_name": "Office order", "is_it_purchase": is_it}
        assert filler_factory(service)._infer_noaalink_categories() == ["Services"]


# ---- Review follow-ups: missing dates, stale dates, the override ----------

# Intake JSON stores a missing date as null, so the key is present with None.
SERVICE_NO_DATES = {**SERVICE, "base_year_start": None, "base_year_end": None}
SUPPLY_STALE_DATES = {**SUPPLY, "base_year_start": "2026-06-01", "base_year_end": "2027-05-31"}
OVERRIDE = {**SERVICE, "no_period_of_performance": True}
IAA_DATES = ("2026-06-01", "2027-05-31", "05/18/2026")


def _docx_text(out: Path) -> str:
    from docx import Document
    doc = Document(out if out.suffix == ".docx" else out.with_suffix(".docx"))
    chunks = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                chunks.extend(p.text for p in cell.paragraphs)
    return "\n".join(chunks)


def _igce_cells(filler) -> tuple[str, str]:
    from openpyxl import load_workbook
    wb = load_workbook(filler.fill_igce(), data_only=False)
    return wb["Summary"]["C12"].value, wb["Base Year"]["B2"].value


def _summary_period_line(filler) -> str:
    lines = filler.create_package_summary().read_text().splitlines()
    return next(line for line in lines if line.startswith("- **Period of Performance:**"))


@pytest.fixture
def stub_llm(monkeypatch) -> list[str]:
    """A canned narrative, so IAA text holds only the dates the filler prints."""
    from app.llm import factory

    prompts: list[str] = []

    class FakeLLM:
        async def generate_content(self, prompt, ctx, max_tokens=1500):
            prompts.append(prompt)
            return "Stub narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: FakeLLM())
    return prompts


@pytest.fixture
def no_llm(monkeypatch) -> None:
    """No provider at all: the narrative comes from the templated fallbacks."""
    from app.llm import factory

    def unavailable():
        raise RuntimeError("no LLM in tests")

    monkeypatch.setattr(factory, "get_llm_provider", unavailable)


def test_igce_service_with_override_prints_na(filler_factory) -> None:
    assert _igce_cells(filler_factory(OVERRIDE)) == ("N/A", "BASE YEAR: N/A")


def test_igce_service_with_missing_dates_prints_tbd(filler_factory) -> None:
    assert _igce_cells(filler_factory(SERVICE_NO_DATES)) == ("TBD", "BASE YEAR: TBD")
    assert _igce_cells(filler_factory({**SERVICE, "base_year_end": None})) == ("TBD", "BASE YEAR: TBD")


def test_igce_supply_ignores_stale_period_dates(filler_factory) -> None:
    assert _igce_cells(filler_factory(SUPPLY_STALE_DATES)) == (
        "N/A, estimated delivery 2026-07-01", "BASE YEAR: N/A")


def test_fitara_never_prints_none_or_stale_dates(filler_factory) -> None:
    fields = _pdf_fields(filler_factory(SERVICE_NO_DATES).fill_fitara())
    assert "None" not in fields.get("Contract Period of Performance", "")
    fields = _pdf_fields(filler_factory(SUPPLY_STALE_DATES).fill_fitara())
    assert fields["Contract Period of Performance"] == "Estimated delivery: 2026-07-01"


def test_iaa_service_prints_the_period_and_approval_date(filler_factory, stub_llm) -> None:
    text = _docx_text(filler_factory(SERVICE).fill_iaa_attachment_b())
    for date in IAA_DATES:
        assert date in text


def test_iaa_supply_ignores_stale_period_dates(filler_factory, stub_llm) -> None:
    text = _docx_text(filler_factory(SUPPLY_STALE_DATES).fill_iaa_attachment_b())
    for date in IAA_DATES:
        assert date not in text


def test_iaa_service_with_override_prints_no_dates(filler_factory, stub_llm) -> None:
    text = _docx_text(filler_factory(OVERRIDE).fill_iaa_attachment_b())
    for date in IAA_DATES:
        assert date not in text


def test_iaa_service_with_missing_dates_is_still_generated(filler_factory, stub_llm) -> None:
    out = filler_factory(SERVICE_NO_DATES).fill_iaa_attachment_b()
    assert out is not None
    text = _docx_text(out)
    assert "None" not in text
    assert "<Start" not in text and "<End" not in text and "<2 weeks" not in text
    # Only the end date missing: the start and its approval date still print.
    text = _docx_text(filler_factory({**SERVICE, "base_year_end": None}).fill_iaa_attachment_b())
    assert "2026-06-01" in text and "05/18/2026" in text and "None" not in text


def test_narrative_period_follows_the_kind(filler_factory, no_llm) -> None:
    # The templated narrative states the period in so many words.
    supply = filler_factory(SUPPLY_STALE_DATES)._generate_iaa_ai_content()
    assert "for the period N/A" in supply["description"]
    assert "2026-06-01" not in "".join(supply.values())
    service = filler_factory(SERVICE)._generate_iaa_ai_content()
    assert "for the period 2026-06-01 through 2027-05-31" in service["description"]


def test_narrative_prompt_period_follows_the_kind(filler_factory, stub_llm) -> None:
    filler_factory(SUPPLY_STALE_DATES)._generate_iaa_ai_content()
    assert stub_llm and all("Period of performance: N/A" in p for p in stub_llm)
    assert not any("2026-06-01" in p for p in stub_llm)


def test_statement_of_need_delivery_line_without_a_date(filler_factory) -> None:
    text = _docx_text(filler_factory({**SUPPLY, "delivery_schedule": None}).fill_statement_of_need())
    line = next(ln for ln in text.splitlines() if ln.startswith("DELIVERY SCHEDULE:"))
    assert "TBD" in line and "None" not in line
    text = _docx_text(filler_factory(SUPPLY).fill_statement_of_need())
    assert "2026-07-01" in next(ln for ln in text.splitlines() if ln.startswith("DELIVERY SCHEDULE:"))


def test_sole_source_delivery_line_without_a_date(filler_factory) -> None:
    sole = {**SUPPLY, "is_sole_source": True, "delivery_schedule": None}
    text = _docx_text(filler_factory(sole).fill_brand_sole_source())
    line = next(ln for ln in text.splitlines() if ln.startswith("Expected delivery date:"))
    assert "TBD" in line and "None" not in line


def test_legacy_requirement_type_does_not_make_it_an_it_purchase(filler_factory) -> None:
    legacy = filler_factory({**SUPPLY, "is_it_purchase": None, "requirement_type": "IT"})
    assert legacy._is_it_for_508() is False


def test_package_summary_period_line_by_kind(filler_factory) -> None:
    prefix = "- **Period of Performance:** "
    assert _summary_period_line(filler_factory(SUPPLY_STALE_DATES)) == prefix + "N/A, estimated delivery 2026-07-01"
    assert _summary_period_line(filler_factory({**SUPPLY, "delivery_schedule": None})) == prefix + "N/A, estimated delivery TBD"
    assert _summary_period_line(filler_factory(SERVICE)) == prefix + "2026-06-01 to 2027-05-31"
    assert _summary_period_line(filler_factory(SERVICE_NO_DATES)) == prefix + "TBD"
    assert _summary_period_line(filler_factory(OVERRIDE)) == prefix + "N/A"
