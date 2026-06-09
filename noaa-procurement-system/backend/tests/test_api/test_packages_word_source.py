"""Tests for editable Word-original handling in package generation."""
from pathlib import Path

from app.config import get_settings
from app.api.routes.packages import (
    add_document_with_word_source,
    documents_for_zip,
)


def _make_pkg_files(output_dir: Path, *names: str) -> Path:
    """Create a package dir under OUTPUT_DIR and touch the given files in it."""
    pkg_dir = output_dir / "packages" / "pkg-PR1"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    for n in names:
        (pkg_dir / n).write_bytes(b"x")
    return pkg_dir


def test_add_word_source_records_pdf_and_docx(temp_output_dir: Path) -> None:
    settings = get_settings()
    pkg_dir = _make_pkg_files(
        temp_output_dir, "Statement_Of_Need-PR1.pdf", "Statement_Of_Need-PR1.docx"
    )
    documents: list = []

    add_document_with_word_source(
        documents, pkg_dir / "Statement_Of_Need-PR1.pdf", "Statement of Need", settings
    )

    assert len(documents) == 2
    assert documents[0]["name"] == "Statement of Need"
    assert documents[0]["file_type"] == "pdf"
    assert documents[1]["name"] == "Statement of Need (Word)"
    assert documents[1]["file_type"] == "docx"
    assert documents[1]["download_url"].endswith("Statement_Of_Need-PR1.docx")


def test_add_word_source_pdf_only_when_no_docx(temp_output_dir: Path) -> None:
    settings = get_settings()
    pkg_dir = _make_pkg_files(temp_output_dir, "Statement_Of_Need-PR1.pdf")
    documents: list = []

    add_document_with_word_source(
        documents, pkg_dir / "Statement_Of_Need-PR1.pdf", "Statement of Need", settings
    )

    assert len(documents) == 1
    assert documents[0]["file_type"] == "pdf"


def test_add_word_source_no_duplicate_when_primary_is_docx(temp_output_dir: Path) -> None:
    # PDF conversion failed: the filler returned the .docx itself.
    settings = get_settings()
    pkg_dir = _make_pkg_files(temp_output_dir, "Statement_Of_Need-PR1.docx")
    documents: list = []

    add_document_with_word_source(
        documents, pkg_dir / "Statement_Of_Need-PR1.docx", "Statement of Need", settings
    )

    assert len(documents) == 1
    assert documents[0]["name"] == "Statement of Need"
    assert documents[0]["file_type"] == "docx"


def test_add_word_source_ignores_none(temp_output_dir: Path) -> None:
    settings = get_settings()
    documents: list = []
    add_document_with_word_source(documents, None, "Statement of Need", settings)
    assert documents == []


def test_documents_for_zip_excludes_docx_with_sibling_pdf() -> None:
    documents = [
        {"filename": "Statement_Of_Need-PR1.pdf"},
        {"filename": "Statement_Of_Need-PR1.docx"},
        {"filename": "IGCE-PR1.xlsx"},
    ]
    included = documents_for_zip(documents)
    names = [d["filename"] for d in included]
    assert "Statement_Of_Need-PR1.pdf" in names
    assert "IGCE-PR1.xlsx" in names
    assert "Statement_Of_Need-PR1.docx" not in names


def test_documents_for_zip_keeps_orphan_docx() -> None:
    documents = [{"filename": "Statement_Of_Need-PR1.docx"}]
    included = documents_for_zip(documents)
    assert [d["filename"] for d in included] == ["Statement_Of_Need-PR1.docx"]
