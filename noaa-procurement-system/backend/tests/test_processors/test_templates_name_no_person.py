"""The Office templates the forms are made from carry no person's name or folder in their properties."""
import re
import zipfile
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
OFFICE = sorted(p for p in TEMPLATES.iterdir() if p.suffix in {".docx", ".xlsx"})


@pytest.mark.parametrize("template", OFFICE, ids=lambda p: p.name)
def test_an_office_template_names_no_author_and_no_folder_of_a_person(template: Path) -> None:
    with zipfile.ZipFile(template) as parts:
        core = parts.read("docProps/core.xml").decode("utf-8")
        everything = b"".join(parts.read(name) for name in parts.namelist()).decode("utf-8", "replace")
    assert re.findall(r"<(?:dc:creator|cp:lastModifiedBy)>([^<]+)<", core) == []
    assert "absPath" not in everything and "C:\\Users" not in everything


def test_there_are_office_templates_to_check() -> None:
    assert {p.suffix for p in OFFICE} == {".docx", ".xlsx"}
