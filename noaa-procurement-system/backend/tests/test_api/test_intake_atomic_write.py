"""Intake files are replaced whole or not at all."""
import json

import pytest

from app.api.routes.intake import save_intake
from app.sourcing import service

ORIGINAL = {"id": "PR-1", "procurement_name": "Original"}


def _sessions(tmp_path):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "intake-PR-1.json").write_text(json.dumps(ORIGINAL))
    return sessions


def _left_intact(sessions):
    assert json.loads((sessions / "intake-PR-1.json").read_text()) == ORIGINAL
    assert sorted(p.name for p in sessions.iterdir()) == ["intake-PR-1.json"]


def test_save_intake_writes_the_file(tmp_path):
    sessions = _sessions(tmp_path)
    save_intake("PR-1", {"id": "PR-1", "procurement_name": "New"}, sessions)
    assert json.loads((sessions / "intake-PR-1.json").read_text())["procurement_name"] == "New"
    assert sorted(p.name for p in sessions.iterdir()) == ["intake-PR-1.json"]


def test_save_intake_that_fails_to_serialise_leaves_the_original(tmp_path):
    sessions = _sessions(tmp_path)
    with pytest.raises(TypeError):
        save_intake("PR-1", {"id": "PR-1", "bad": object()}, sessions)
    _left_intact(sessions)


def test_save_intake_that_fails_to_replace_leaves_the_original(tmp_path, monkeypatch):
    sessions = _sessions(tmp_path)

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(OSError):
        save_intake("PR-1", {"id": "PR-1", "procurement_name": "New"}, sessions)
    _left_intact(sessions)


@pytest.mark.parametrize("data", [{"id": "PR-1", "bad": object()}, {"id": "PR-1", "procurement_name": "New"}])
def test_service_write_that_fails_leaves_the_original(tmp_path, monkeypatch, data):
    sessions = _sessions(tmp_path)

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises((TypeError, OSError)):
        service._write_intake(tmp_path, "PR-1", data)
    _left_intact(sessions)
