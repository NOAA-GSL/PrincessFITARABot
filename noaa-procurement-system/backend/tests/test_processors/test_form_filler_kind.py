"""Period of performance vs. delivery date, by requirement kind."""
from pathlib import Path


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
