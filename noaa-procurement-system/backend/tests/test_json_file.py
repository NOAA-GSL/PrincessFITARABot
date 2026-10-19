"""Atomic JSON writes keep the file's mode and write UTF-8."""
import os
import stat

from app import json_file


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_an_existing_file_keeps_its_mode(tmp_path):
    path = tmp_path / "a.json"
    path.write_text("{}")
    path.chmod(0o640)
    json_file.write_atomic(path, {"a": 1})
    assert _mode(path) == 0o640


def test_a_new_file_gets_the_umask_mode(tmp_path):
    path = tmp_path / "a.json"
    old = os.umask(0o027)
    try:
        json_file.write_atomic(path, {"a": 1})
    finally:
        os.umask(old)
    assert _mode(path) == 0o640


def test_writes_utf8_whatever_the_locale(tmp_path, monkeypatch):
    import tempfile

    real, seen = tempfile.NamedTemporaryFile, []

    def spy(*args, **kwargs):
        seen.append(kwargs.get("encoding"))
        return real(*args, **kwargs)

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", spy)
    json_file.write_atomic(tmp_path / "a.json", {"a": "é"})
    assert seen == ["utf-8"]
