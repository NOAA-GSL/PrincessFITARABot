"""A document is recorded under the name of a file that was written.

The package's record lists what the form filler returns. The three Word-based
forms return the PDF made from them when the conversion says it worked.
LibreOffice can end with exit code 0 and have written nothing (another copy
of it holds the profile, or it could not load the file): the record would
then list a PDF that was never in the folder, the ZIP would leave it out, and
the service API would report the package as failed for good, since a ready
package that lacks a document it lists is not handed on.
"""
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("aoml_defaults")

INTAKE = {
    "requisition_number": "PR-AOML-001", "procurement_name": "Test Product", "is_sole_source": True,
    "sole_source_rationale_type": "2", "sole_source_rationale": "Compatibility reasoning.",
    "estimated_value": "10000", "delivery_schedule": "06/01/2026",
}


def _libreoffice(
    monkeypatch: pytest.MonkeyPatch, *, exit_code: int, writes: bool, content: bytes = b"%PDF-1.4",
    raises: Exception | None = None,
) -> list[list[str]]:
    """Stand in for LibreOffice: it ends with that exit code (or that way), having written the PDF or not."""
    calls: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        calls.append(command)
        if writes:
            # Where it was told to write (--outdir), under the name of the file it was given.
            folder = Path(command[command.index("--outdir") + 1])
            (folder / Path(command[-1]).with_suffix(".pdf").name).write_bytes(content)
        if raises is not None:
            raise raises
        return subprocess.CompletedProcess(command, exit_code, b"", b"")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_a_conversion_that_says_it_worked_and_wrote_nothing_is_a_conversion_that_failed(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    calls = _libreoffice(monkeypatch, exit_code=0, writes=False)
    assert filler_factory(INTAKE)._convert_to_pdf(source) is None
    assert len(calls) == 1


def test_a_conversion_that_wrote_the_pdf_returns_it(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    _libreoffice(monkeypatch, exit_code=0, writes=True)
    assert filler_factory(INTAKE)._convert_to_pdf(source) == source.with_suffix(".pdf")
    _libreoffice(monkeypatch, exit_code=1, writes=True)     # it said it failed: what it left is not the document
    assert filler_factory(INTAKE)._convert_to_pdf(source) is None


def test_a_form_whose_conversion_wrote_nothing_is_recorded_as_the_word_file_that_is_there(
    filler_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes.packages import add_document_with_word_source
    from app.config import get_settings

    _libreoffice(monkeypatch, exit_code=0, writes=False)
    filler = filler_factory(INTAKE)
    monkeypatch.setattr(get_settings(), "OUTPUT_DIR", str(filler.output_dir))
    made = filler.fill_brand_sole_source()
    assert made is not None and made.suffix == ".docx" and made.is_file()
    documents: list[dict] = []
    add_document_with_word_source(documents, made, "Brand/Sole Source", get_settings())
    assert [doc["filename"] for doc in documents] == [made.name]
    assert all((filler.output_dir / doc["filename"]).is_file() and doc["file_size"] > 0 for doc in documents)


# ── B-N2: what was written must be a PDF, and what is not accepted does not stay ──

@pytest.mark.parametrize("content", [b"", b"%PDF", b"PK\x03\x04 a Word file", b"\n%PDF-1.4"],
                         ids=["empty", "cut short", "another kind of file", "not at the start"])
def test_a_conversion_that_says_it_worked_and_wrote_no_pdf_is_a_conversion_that_failed(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    """An empty file under the PDF's name was recorded as the document, and handed on as it."""
    source = tmp_path / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    _libreoffice(monkeypatch, exit_code=0, writes=True, content=content)
    assert filler_factory(INTAKE)._convert_to_pdf(source) is None
    # Nothing stays under the PDF's name: the folder is moved into the package whole.
    assert sorted(entry.name for entry in tmp_path.iterdir() if entry.suffix in (".pdf", ".docx")) == [source.name]


@pytest.mark.parametrize("how", ["said it failed", "ran out of time"])
def test_what_a_conversion_that_failed_left_under_the_pdfs_name_is_removed(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    source = tmp_path / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    if how == "said it failed":
        _libreoffice(monkeypatch, exit_code=1, writes=True)
    else:
        _libreoffice(monkeypatch, exit_code=0, writes=True, content=b"%PDF-1.4 part of a",
                     raises=subprocess.TimeoutExpired("libreoffice", 30))
    assert filler_factory(INTAKE)._convert_to_pdf(source) is None
    assert not source.with_suffix(".pdf").exists() and source.read_bytes() == b"docx"


def test_a_pdf_that_was_made_stays_and_is_returned(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    _libreoffice(monkeypatch, exit_code=0, writes=True, content=b"%PDF-1.7\n...")
    made = filler_factory(INTAKE)._convert_to_pdf(source)
    assert made == source.with_suffix(".pdf") and made.read_bytes() == b"%PDF-1.7\n..."


def test_a_form_whose_conversion_wrote_an_empty_file_is_recorded_as_the_word_file_alone(
    filler_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes.packages import add_document_with_word_source
    from app.config import get_settings

    _libreoffice(monkeypatch, exit_code=0, writes=True, content=b"")
    filler = filler_factory(INTAKE)
    monkeypatch.setattr(get_settings(), "OUTPUT_DIR", str(filler.output_dir))
    made = filler.fill_brand_sole_source()
    assert made is not None and made.suffix == ".docx" and made.is_file()
    documents: list[dict] = []
    add_document_with_word_source(documents, made, "Brand/Sole Source", get_settings())
    assert [doc["filename"] for doc in documents] == [made.name]
    assert not list(filler.output_dir.glob("*.pdf"))


# ── B-R8: what a conversion that ran out of time writes later ───────────────

def test_a_conversion_that_ran_out_of_time_cannot_write_its_pdf_beside_the_documents_later(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopping LibreOffice stops the program that was started; the one doing the work can go on and write.

    Written into the folder the package is built in, after the PDF was given
    up on, the file was moved into the package's folder with the documents,
    listed by no record.
    """
    folder = tmp_path / "building"
    folder.mkdir()
    source = folder / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    told: list[Path] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        told.append(Path(command[command.index("--outdir") + 1]))
        assert told[-1].is_dir()
        raise subprocess.TimeoutExpired("libreoffice", 30)

    monkeypatch.setattr(subprocess, "run", run)
    assert filler_factory(INTAKE)._convert_to_pdf(source) is None
    # The work that was left running finishes now, and writes where it was told to.
    [outdir] = told
    assert outdir != folder and not outdir.exists()
    with pytest.raises(FileNotFoundError):
        (outdir / "Statement_Of_Need-PR-1.pdf").write_bytes(b"%PDF-1.4 late")
    assert [entry.name for entry in folder.iterdir()] == [source.name]


@pytest.mark.parametrize("ends", ["a PDF", "no PDF", "an error"])
def test_nothing_but_the_pdf_is_left_of_the_folder_a_conversion_wrote_into(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    folder = tmp_path / "building"
    folder.mkdir()
    source = folder / "Statement_Of_Need-PR-1.docx"
    source.write_bytes(b"docx")
    _libreoffice(monkeypatch, exit_code=0, writes=True, content=b"%PDF-1.7" if ends == "a PDF" else b"",
                 raises=RuntimeError("it broke") if ends == "an error" else None)
    made = filler_factory(INTAKE)._convert_to_pdf(source)
    assert made == (source.with_suffix(".pdf") if ends == "a PDF" else None)
    assert sorted(entry.name for entry in folder.iterdir()) == sorted(
        [source.name] + ([source.with_suffix(".pdf").name] if ends == "a PDF" else []))


# ── a template that cannot be looked at just now is not a template that is missing ──

def test_a_template_that_cannot_be_looked_at_fails_the_form_and_one_that_is_missing_leaves_it_out(
    filler_factory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taken for missing (``Path.exists()`` from Python 3.13 on), the package was completed without the form."""
    from tests import faults

    filler = filler_factory(INTAKE)
    filler.templates_dir = tmp_path / "templates"
    filler.templates_dir.mkdir()
    assert filler.fill_igce() is None and filler.fill_statement_of_need() is None       # missing: left out, as before
    (filler.templates_dir / "IGCE-template.xlsx").write_bytes(b"not looked into")
    fault = faults.fail(monkeypatch, "stat", lambda p: p.parent == filler.templates_dir)
    for fill in (filler.fill_igce, filler.fill_statement_of_need, filler.fill_iaa_attachment_b,
                 filler.fill_brand_sole_source, filler.fill_section_508, filler.fill_noaalink, filler.fill_fitara,
                 filler.fill_it_compliance_checklist):
        with pytest.raises(OSError, match="Input/output error"):
            fill()
    assert fault.calls == 8
