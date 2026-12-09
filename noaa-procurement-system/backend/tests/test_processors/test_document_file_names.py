"""Generated documents are named after the requisition number, which is free text.

Whatever the number holds, every document is written directly inside the
package's own folder. Runs inside pytest's temporary directory only.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import app.processors.form_filler as form_filler

pytestmark = pytest.mark.usefixtures("aoml_defaults")

NUMBERS = ["PR 9/a", "../../evil", "/abs/evil", "a\\b", "..", "a\nb\tc", "a\x00b", "x/../../y", "\x1b[31mred"]


def _intake(number: str) -> dict:
    return {"requisition_number": number, "procurement_name": "Laptops", "estimated_value": "100"}


@pytest.mark.parametrize("number", NUMBERS)
def test_a_document_is_written_inside_the_package_folder_whatever_the_number(
    filler_factory, tmp_path: Path, number: str
) -> None:
    filler = filler_factory(_intake(number))
    out = tmp_path / "out"
    assert filler.output_dir == out and tmp_path in out.parents
    before = {p for p in tmp_path.rglob("*")}

    igce = filler.fill_igce()
    summary = filler.create_package_summary()

    assert igce is not None and igce.is_file() and igce.parent == out
    assert summary is not None and summary.parent == out
    assert not re.search(r"[/\\\x00-\x1f\x7f]", igce.name)
    made = {p for p in tmp_path.rglob("*")} - before
    assert made == {igce, summary}                          # nothing anywhere else, and no folder made on the way
    # The number itself is printed as it was typed; only the file name changes.
    assert number in summary.read_text() or "\x00" in number
    assert igce.name in summary.read_text()


def test_an_ordinary_number_names_its_documents_as_before(filler_factory) -> None:
    for number in ("PR-AOML-001", "PR 9 (rev 2)", "PR#9.b"):
        assert filler_factory(_intake(number)).fill_igce().name == f"IGCE-{number}.xlsx"
    assert filler_factory(_intake("PR 9/a")).fill_igce().name == "IGCE-PR 9-a.xlsx"


def test_no_document_name_is_built_from_the_number_as_typed() -> None:
    """Every name goes through the one safe form of the number."""
    source = Path(form_filler.__file__).read_text()
    assert not re.findall(r'f"[A-Za-z0-9_]+-\{(?:self\.req_num|req)\}', source)
    assert len(re.findall(r'self\.output_dir / f"[A-Za-z0-9_]+-\{self\.file_ref\}\.', source)) == 8
