"""Logs name what went wrong by type. The text of an error can carry what was in the record."""
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.estimates import quote_price, store
from app.models.estimate import Estimate, EstimateLine
from app.research import runner
from app.research.findings import ResearchContext

SECRET = "Secret Vendor 4411"


def _no_secret(caplog: pytest.LogCaptureFixture, logger_name: str, type_name: str) -> None:
    records = [r for r in caplog.records if r.name == logger_name]
    assert records, "nothing was logged"
    assert any(type_name in r.getMessage() for r in records)
    for record in caplog.records:
        assert not record.exc_info                         # a traceback ends with the error's text
    assert SECRET not in caplog.text


def test_an_unreadable_quote_is_skipped_without_logging_its_content(
    client: TestClient, temp_output_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (temp_output_dir / "quote-analysis" / "bad00001.json").write_text(json.dumps({
        "quote_id": "bad00001", "intake_id": "PR-1", "status": "completed", "filename": "q.pdf",
        "extracted_data": {"vendor_name": SECRET, "line_items": [{"description": SECRET}]}}))
    with caplog.at_level(logging.INFO):
        r = client.get("/api/quotes", params={"intake_id": "PR-1"})
    assert r.json() == {"quotes": [], "total": 0}
    _no_secret(caplog, "app.api.routes.quotes", "ValidationError")
    assert "bad00001.json" in caplog.text and "2 errors" in caplog.text


def test_an_unreadable_intake_is_skipped_without_logging_its_content(
    client: TestClient, temp_output_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (temp_output_dir / "sessions" / "intake-PR-1.json").write_text(json.dumps({
        "id": "PR-1", "requisition_number": "PR-1", "procurement_name": "x", "created_at": "a", "updated_at": "b",
        "contract_type": SECRET}))
    with caplog.at_level(logging.INFO):
        assert client.get("/api/intake").json()["total"] == 0
    _no_secret(caplog, "app.api.routes.intake", "ValidationError")


def test_an_unreadable_package_is_skipped_without_logging_its_content(
    client: TestClient, temp_output_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    pkg = temp_output_dir / "packages" / "pkg-PR-1"
    pkg.mkdir()
    (pkg / "package.json").write_text(json.dumps({
        "id": "pkg-PR-1", "intake_id": "PR-1", "requisition_number": "PR-1", "procurement_name": "x",
        "status": SECRET, "documents": [], "created_at": "2026-12-01T00:00:00"}))
    with caplog.at_level(logging.INFO):
        assert client.get("/api/packages").json()["total"] == 0
    _no_secret(caplog, "app.api.routes.packages", "ValidationError")


def test_an_unreadable_package_checklist_is_ignored_without_logging_its_content(
    client: TestClient, temp_output_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    pkg = temp_output_dir / "packages" / "pkg-PR-1"
    pkg.mkdir()
    (pkg / "package.json").write_text(json.dumps({
        "id": "pkg-PR-1", "intake_id": "PR-1", "requisition_number": "PR-1", "procurement_name": "x",
        "status": "completed", "documents": [], "created_at": "2026-12-01T00:00:00",
        "checklist": [{"key": SECRET}]}))
    with caplog.at_level(logging.INFO):
        assert client.get("/api/packages/pkg-PR-1").json()["checklist"] is None
    _no_secret(caplog, "app.api.routes.packages", "ValidationError")


def test_an_unreadable_estimate_is_reported_without_logging_its_content(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store.estimate_path(tmp_path, "PR-1").write_text(json.dumps({"intake_id": "PR-1", "lines": [{"id": SECRET}]}))
    with caplog.at_level(logging.INFO):
        assert store.derived_estimated_value(tmp_path, "PR-1") == (True, None)
    _no_secret(caplog, "app.estimates.store", "ValidationError")


def test_failing_quote_offers_are_logged_by_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*args: object) -> dict:
        raise RuntimeError(SECRET)

    monkeypatch.setattr(quote_price, "_offers", boom)
    estimate = Estimate(intake_id="PR-1", lines=[], created_at="a", updated_at="b")
    with caplog.at_level(logging.INFO):
        assert quote_price.offers(estimate, tmp_path) == {}
    _no_secret(caplog, "app.estimates.quote_price", "RuntimeError")


async def test_failed_research_is_logged_by_type(
    tmp_path: Path, fake_provider, caplog: pytest.LogCaptureFixture
) -> None:
    """The provider's error can quote the prompt, which holds the item and the vendor."""
    def put(current: Estimate | None) -> Estimate:
        return Estimate(intake_id="PR-1", lines=[EstimateLine(id="l1", description="Broken widget")],
                        created_at="2026-12-01T00:00:00", updated_at="2026-12-01T00:00:00")

    store.mutate(tmp_path, "PR-1", put)
    started: list[str] = []

    def mark(current: Estimate | None) -> Estimate:
        started.extend(runner.mark_running(current.lines, "run-1"))
        return current

    store.mutate(tmp_path, "PR-1", mark)
    fake_provider.replies["Broken widget"] = RuntimeError(f"quota exceeded while asking about {SECRET}")
    with caplog.at_level(logging.INFO):
        await runner.run(tmp_path, "PR-1", started, "run-1", fake_provider, ResearchContext(vendor_names=[]))
    assert store.load(tmp_path, "PR-1").lines[0].research_note == "Research failed"
    _no_secret(caplog, "app.research.runner", "RuntimeError")
    assert "l1" in caplog.text
