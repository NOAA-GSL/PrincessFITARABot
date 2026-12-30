"""No total is raised by a fee: the 3% that the IGCE template added for NOAALink is gone.

The IGCE's totals are the plain totals, the template names neither NOAALink
nor a fee, and the officer named on the IT Compliance in Acquisition Checklist
is decided by the plain procurement total: the ITSO at $250,000 or more, the
ISSO below. A total between $242,718.45 and $250,000 named the ITSO while the
3% was added; it names the ISSO now. A package made earlier is served as it
was stored, and holds the plain totals once it is generated again.
"""
import json
import re
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import defaults
from app.config import get_settings
from app.processors import form_filler
from app.processors.form_filler import NOAAFormFiller

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
IGCE_TEMPLATE = TEMPLATES / "IGCE-template.xlsx"
# What a workbook says of the fee: its name, the word, and the rate it was added at.
FEE = re.compile(r"noaalink|\bfees?\b|1\.03", re.IGNORECASE)
YEAR_SHEETS = ("Base Year", "Option Year 1", "Option Year 2", "Option Year 3", "Option Year 4")


@pytest.fixture
def officers(example_defaults: Path) -> Path:
    settings = json.loads(example_defaults.read_text())
    settings["contacts"]["isso"].update(name="Ignatius Wolfram", phone="303-555-0101")
    settings["contacts"]["itso"].update(name="Hortensia Quill", phone="303-555-0102")
    example_defaults.write_text(json.dumps(settings))
    defaults.invalidate_cache()
    return example_defaults


def _signer(pdf: Path) -> tuple[str, str]:
    import pymupdf
    with pymupdf.open(pdf) as doc:
        fields = {w.field_name: w.field_value for page in doc for w in page.widgets() or []}
    assert fields["ISSO_Name"] == "Ignatius Wolfram"
    return fields["CISO_Name"], fields["CISO_Phone"]


def _what_a_workbook_says(path: Path) -> dict[str, str]:
    """Every part of the file as text: the shared strings if it has them, each sheet's cells and formulas, the rest."""
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name).decode("utf-8", "replace") for name in zf.namelist()}


ISSO, ITSO = ("Ignatius Wolfram", "303-555-0101"), ("Hortensia Quill", "303-555-0102")


@pytest.mark.parametrize(("total", "signer"), [
    (12_200.00, ISSO),
    (242_718.44, ISSO),
    (242_718.45, ISSO),     # with the 3% this came to $250,000.00 and named the ITSO
    (245_000.00, ISSO),     # with the 3%: $252,350.00, the ITSO
    (249_999.99, ISSO),
    (250_000.00, ITSO),     # at the threshold, as before: "at or above"
    (300_000.00, ITSO),
])
def test_the_officer_on_the_it_compliance_checklist_is_decided_by_the_plain_total(
        tmp_path: Path, officers: Path, total: float, signer: tuple[str, str]) -> None:
    by_lines = NOAAFormFiller({
        "requisition_number": "REQ-1", "procurement_name": "Rack servers", "is_it_purchase": True,
        "line_items": [{"description": "Rack server", "quantity": 1, "unit_price": total, "extended_price": total}],
    }, tmp_path / "lines", TEMPLATES)
    assert _signer(by_lines.fill_it_compliance_checklist()) == signer
    # With no line to add up, the total the intake holds decides, and is as plain.
    by_total = NOAAFormFiller({"requisition_number": "REQ-1", "procurement_name": "Rack servers",
                               "is_it_purchase": False, "total_amount": total}, tmp_path / "total", TEMPLATES)
    assert _signer(by_total.fill_it_compliance_checklist()) == signer


def test_the_lines_are_added_up_and_nothing_is_added_to_their_sum(tmp_path: Path, officers: Path) -> None:
    lines = [{"description": "Rack server", "quantity": 2, "unit_price": 100_000.0, "extended_price": 200_000.0},
             {"description": "Rails", "quantity": 1, "unit_price": 45_000.0, "total": 45_000.0},
             {"description": "No price yet", "quantity": 1, "extended_price": "not a number"}]
    form = NOAAFormFiller({"requisition_number": "REQ-1", "is_it_purchase": True, "line_items": lines,
                           "total_amount": 999_999.0}, tmp_path / "out", TEMPLATES)
    assert form._compute_procurement_total() == 245_000.0
    assert _signer(form.fill_it_compliance_checklist()) == ISSO


@pytest.mark.parametrize("prices", [
    (122_898.48, 74_148.37, 52_953.15),     # as binary fractions these add up to 249,999.99999999997
    (16_542.85, 77_358.04, 156_099.11),
])
def test_lines_that_add_up_to_the_threshold_to_the_cent_name_the_itso(
        tmp_path: Path, officers: Path, prices: tuple[float, ...]) -> None:
    """The total is one of dollars and cents, as the IGCE shows it: lines that come to $250,000.00 are at the
    threshold, whatever their sum is as binary fractions."""
    lines = [{"description": f"Item {n}", "quantity": 1, "unit_price": price, "extended_price": price}
             for n, price in enumerate(prices, 1)]
    form = NOAAFormFiller({"requisition_number": "REQ-1", "is_it_purchase": True, "line_items": lines},
                          tmp_path / "out", TEMPLATES)
    assert form._compute_procurement_total() == 250_000.00
    assert _signer(form.fill_it_compliance_checklist()) == ITSO


def test_lines_a_cent_under_the_threshold_name_the_isso(tmp_path: Path, officers: Path) -> None:
    lines = [{"description": f"Item {n}", "quantity": 1, "unit_price": price, "extended_price": price}
             for n, price in enumerate((122_898.48, 74_148.37, 52_953.14), 1)]
    form = NOAAFormFiller({"requisition_number": "REQ-1", "is_it_purchase": True, "line_items": lines},
                          tmp_path / "out", TEMPLATES)
    assert form._compute_procurement_total() == 249_999.99
    assert _signer(form.fill_it_compliance_checklist()) == ISSO


def test_nothing_in_the_form_filler_is_named_for_the_fee() -> None:
    named = [name for owner in (form_filler, NOAAFormFiller) for name in dir(owner)
             if "noaalink" in name.lower() or "fee" in name.lower()]
    assert named == []
    source = Path(form_filler.__file__).read_text(encoding="utf-8")
    assert not FEE.search(source), FEE.findall(source)


def test_the_igce_template_names_neither_noaalink_nor_a_fee_in_any_part() -> None:
    said = {name: FEE.findall(text) for name, text in _what_a_workbook_says(IGCE_TEMPLATE).items() if FEE.search(text)}
    assert said == {}


def test_the_igce_template_s_summary_has_one_column_of_totals_and_it_is_the_plain_one() -> None:
    from openpyxl import load_workbook
    book = load_workbook(IGCE_TEMPLATE)
    summary = book["Summary"]
    assert summary["A1"].value == "INDEPENDENT GOVERNMENT COST ESTIMATE"
    assert summary["A2"].value == "Recommended but not required IGCE format"
    assert summary["E15"].value == "TOTAL"
    assert [summary[f"E{row}"].value for row in range(16, 21)] == [f"='{name}'!D5" for name in YEAR_SHEETS]
    assert summary["E21"].value == "=SUM(E16:E20)"
    # The column the fee stood in holds nothing, and belongs to the totals' cells: no header of its own, no gap.
    assert [summary[f"F{row}"].value for row in range(15, 22)] == [None] * 7
    merged = {str(cells) for cells in summary.merged_cells.ranges}
    assert {f"E{row}:F{row}" for row in range(15, 22)} <= merged
    # No formula anywhere reads a cell of that column, multiplies by a number, or is broken.
    for sheet in book:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    assert "#REF" not in cell.value and "Summary!F" not in cell.value, (sheet.title, cell.coordinate)
                    assert not re.search(r"\*\s*\d", cell.value), (sheet.title, cell.coordinate, cell.value)
                    assert "noaalink" not in cell.value.lower(), (sheet.title, cell.coordinate)
        assert sheet["H6"].value is None, sheet.title          # where the labour categories were linked
    # Each year's total is the sum of its sections' subtotals, by the names the template gives them.
    for name in (*YEAR_SHEETS, "Sample"):
        sheet = book[name]
        total = sheet.defined_names["FY_Total"].attr_text.split("!")[1].replace("$", "")
        assert sheet["D5"].value == f"='{name}'!FY_Total" or sheet["D5"].value == f"={name}!FY_Total"
        assert re.fullmatch(r"=SUM\(([^()]*_Subtotal,? ?){6}\)", sheet[total].value), sheet[total].value


def test_a_generated_igce_says_nothing_of_noaalink_or_a_fee_and_its_total_is_the_sum_of_its_lines(
        tmp_path: Path, officers: Path) -> None:
    from openpyxl import load_workbook
    lines = [{"description": "Rack server", "quantity": 2, "unit_price": 100_000.0, "extended_price": 200_000.0},
             {"description": "Rails", "quantity": 3, "unit_price": 15_000.0, "extended_price": 45_000.0}]
    made = NOAAFormFiller({"requisition_number": "REQ-1", "procurement_name": "Rack servers", "contract_type": "FFP",
                           "is_it_purchase": True, "requirement_kind": "supply", "line_items": lines},
                          tmp_path / "out", TEMPLATES).fill_igce()
    assert made is not None
    parts = _what_a_workbook_says(made)
    # Wherever the text is kept: a part of shared strings, or within each sheet as openpyxl may write it.
    assert any("Rack server" in text for name, text in parts.items() if name.startswith("xl/"))
    said = {name: FEE.findall(text) for name, text in parts.items() if FEE.search(text)}
    assert said == {}

    book = load_workbook(made)
    summary, base = book["Summary"], book["Base Year"]
    assert summary["E21"].value == "=SUM(E16:E20)" and summary["E16"].value == "='Base Year'!D5"
    assert [summary[f"F{row}"].value for row in range(15, 22)] == [None] * 7
    # The chain from the lines to the grand total, worked out as the workbook's formulas say it.
    priced = [(row[3].value, row[4].value, row[5].value) for row in base.iter_rows(min_row=16, max_row=23)
              if row[2].value in ("Rack server", "Rails")]
    assert [(quantity, price) for quantity, price, _ in priced] == [(2, 100_000.0), (3, 15_000.0)]
    assert all(re.fullmatch(r"=\(D\d+\*E\d+\)", formula) for _, _, formula in priced)
    line_totals = sum(quantity * price for quantity, price, _ in priced)
    assert line_totals == 245_000.0
    assert base["F24"].value == "=SUM(F16:F23)" and base.defined_names["EP_Subtotal"].attr_text == "'Base Year'!$F$24"
    assert base["D5"].value == "='Base Year'!FY_Total"


def test_the_example_settings_and_the_readme_do_not_speak_of_a_fee() -> None:
    root = Path(__file__).resolve().parents[4]
    assert not FEE.search((root / "defaults.example.json").read_text(encoding="utf-8"))
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert not re.search(r"\bfees?\b|1\.03|3%", readme, re.IGNORECASE)


# ── what was made while the fee was added ───────────────────────────────────

def test_a_package_made_with_the_fee_is_served_as_stored_and_holds_plain_totals_once_made_again(
        client: TestClient, temp_output_dir: Path, officers: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing stored is read for a total that held the fee: the package's ``total_amount`` never did."""
    monkeypatch.setattr(get_settings(), "TEMPLATES_DIR", str(TEMPLATES))
    (temp_output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1", "status": "draft", "created_at": "2026-10-01T00:00:00", "updated_at": "2026-10-01T00:00:00",
        "requisition_number": "PR-1", "procurement_name": "Rack servers", "contract_type": "FFP",
        "requirement_kind": "supply", "is_sole_source": False, "is_it_purchase": True,
        "delivery_schedule": "2026-07-01", "checklist_provided": {}, "psc_code": "7025", "naics_code": "334111",
        "checked_agency_inventory": True, "checked_excess_property": True}))
    client.post("/api/estimates/PR-1/seed", json={})
    line = client.post("/api/estimates/PR-1/lines", json={"description": "Rack server", "quantity": 1}).json()
    assert client.post(f"/api/estimates/PR-1/lines/{line['lines'][0]['id']}/sources", json={
        "source_type": "gsa_advantage", "name": "GSA Advantage", "reference": "https://www.gsaadvantage.gov/item/123",
        "unit_price": 245_000.0, "as_of_date": "2026-09-30"}).status_code == 200
    first = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert first.status_code == 200, first.text
    package_id = first.json()["id"]
    folder = temp_output_dir / "packages" / package_id

    # The same package as it was left while the fee was added: the workbook with its fee column, and the ITSO.
    earlier = b"PK the workbook as it was made, WITH NOAALINK FEE $252,350.00"
    (folder / "IGCE-PR-1.xlsx").write_bytes(earlier)
    record = json.loads((folder / "package.json").read_text())
    assert record["total_amount"] == 245_000.0          # the plain total, then as now
    stored = client.get(f"/api/packages/{package_id}").json()
    assert stored["status"] == "completed" and stored["total_amount"] == 245_000.0
    assert client.get("/api/packages").status_code == 200
    served = client.get(f"/api/files/packages/{package_id}/IGCE-PR-1.xlsx")
    assert served.status_code == 200 and served.content == earlier

    again = client.post("/api/packages/generate", json={"intake_id": "PR-1"})
    assert again.status_code == 200, again.text
    remade = client.get(f"/api/packages/{again.json()['id']}").json()
    assert remade["status"] == "completed" and remade["total_amount"] == 245_000.0
    folder = temp_output_dir / "packages" / remade["id"]
    said = {name: FEE.findall(text) for name, text in _what_a_workbook_says(folder / "IGCE-PR-1.xlsx").items()
            if FEE.search(text)}
    assert said == {}
    assert _signer(folder / "IT_Compliance_Checklist-PR-1.pdf") == ISSO
    assert not FEE.search((folder / "PACKAGE_SUMMARY.md").read_text())
