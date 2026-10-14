"""Tests for safe access to stored quote data."""
import json
from pathlib import Path

import pytest

from app.estimates.quote_data import load_quote_extracted


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))


def test_returns_extracted_data_for_a_known_quote(tmp_path: Path) -> None:
    _write(tmp_path / "quote-analysis" / "q-1.json", {"extracted_data": {"vendor_name": "Acme"}})
    assert load_quote_extracted(tmp_path, "q-1") == {"vendor_name": "Acme"}


@pytest.mark.parametrize("quote_id", [None, "", "missing"])
def test_returns_none_when_there_is_no_such_quote(tmp_path: Path, quote_id: str | None) -> None:
    assert load_quote_extracted(tmp_path, quote_id) is None


def test_returns_none_for_a_quote_that_has_not_been_analysed(tmp_path: Path) -> None:
    _write(tmp_path / "quote-analysis" / "q-1.json", {"status": "uploaded", "extracted_data": None})
    assert load_quote_extracted(tmp_path, "q-1") is None


def test_returns_none_for_unreadable_or_unexpected_files(tmp_path: Path) -> None:
    (tmp_path / "quote-analysis").mkdir()
    (tmp_path / "quote-analysis" / "bad.json").write_text("{not json")
    _write(tmp_path / "quote-analysis" / "list.json", ["not", "a", "dict"])
    assert load_quote_extracted(tmp_path, "bad") is None
    assert load_quote_extracted(tmp_path, "list") is None


def test_returns_none_for_a_directory_or_undecodable_bytes(tmp_path: Path) -> None:
    (tmp_path / "quote-analysis" / "dir.json").mkdir(parents=True)
    (tmp_path / "quote-analysis" / "bytes.json").write_bytes(b"\xff\xfe{}")
    assert load_quote_extracted(tmp_path, "dir") is None
    assert load_quote_extracted(tmp_path, "bytes") is None


def test_ids_cannot_escape_the_quote_directory(tmp_path: Path) -> None:
    secret = {"extracted_data": {"vendor_name": "SECRET"}}
    _write(tmp_path / "secret.json", secret)
    _write(tmp_path / "quote-analysis" / "q-1.json", {"extracted_data": {}})

    assert load_quote_extracted(tmp_path, "../secret") is None
    assert load_quote_extracted(tmp_path, str(tmp_path / "secret")) is None
    assert load_quote_extracted(tmp_path, "sub/../../secret") is None


def test_an_overlong_id_is_not_a_quote_id(tmp_path: Path) -> None:
    """Longer than a file name may be; must not reach the file system."""
    (tmp_path / "quote-analysis").mkdir()
    assert load_quote_extracted(tmp_path, "a" * 300) is None
