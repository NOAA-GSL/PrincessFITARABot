"""Tests for running research and writing its results."""
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.estimates import store
from app.llm.base import SearchCitation, SearchResult
from app.models.estimate import Estimate, EstimateLine, PriceSource
from app.research import runner
from app.research.findings import ResearchContext

CONTEXT = ResearchContext(vendor_names=["Acme Reseller"])


def _reply(domain: str = "cdw.com", price: float = 100.0) -> SearchResult:
    return SearchResult(
        text=json.dumps([{
            "source_name": domain, "url": f"https://{domain}/p/1", "unit_price": price,
            "source_type": "commercial_catalog", "note": "List price",
        }]),
        citations=[SearchCitation(domain=domain, uri=None)],
        search_suggestions_html="<div>g</div>",
    )


def _source(found_by: str, source_id: str = "s1") -> PriceSource:
    return PriceSource(
        id=source_id, found_by=found_by, source_type="gsa_advantage", name="GSA",
        reference="https://www.gsaadvantage.gov/1", unit_price=50, as_of_date="2026-09-30",
    )


def _save(output_dir: Path, lines: list[EstimateLine]) -> None:
    store.mutate(output_dir, "PR-1", lambda current: Estimate(
        intake_id="PR-1", lines=lines,
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    ))


def _line(output_dir: Path, line_id: str) -> EstimateLine:
    estimate = store.load(output_dir, "PR-1")
    assert estimate is not None
    return next(ln for ln in estimate.lines if ln.id == line_id)


def _start(output_dir: Path, **kwargs: object) -> list[str]:
    started: list[str] = []

    def apply(current: Estimate | None) -> Estimate:
        assert current is not None
        started.extend(runner.mark_running(current.lines, **kwargs))
        return current

    store.mutate(output_dir, "PR-1", apply)
    return started


# --- choosing lines ---------------------------------------------------------

def test_default_targets_are_lines_with_no_price_evidence(tmp_path: Path) -> None:
    _save(tmp_path, [
        EstimateLine(id="empty", description="A"),
        EstimateLine(id="user-source", description="B", sources=[_source("user")]),
        EstimateLine(id="agent-source", description="C", sources=[_source("agent")]),
        EstimateLine(id="manual", description="D", manual_unit_price=5, manual_note="why"),
        EstimateLine(
            id="running", description="E", research_status="running",
            research_started_at=datetime.now(UTC).isoformat(),
        ),
        EstimateLine(
            id="stale", description="F", research_status="running",
            research_started_at=(datetime.now(UTC) - timedelta(minutes=6)).isoformat(),
        ),
    ])
    assert _start(tmp_path) == ["empty", "stale"]
    line = _line(tmp_path, "empty")
    assert line.research_status == "running"
    assert line.research_started_at is not None


def test_force_reruns_a_line_with_agent_sources_but_never_a_user_priced_one(
    tmp_path: Path,
) -> None:
    _save(tmp_path, [
        EstimateLine(id="agent-source", description="C", sources=[_source("agent")]),
        EstimateLine(id="user-source", description="B", sources=[_source("user")]),
        EstimateLine(id="manual", description="D", manual_unit_price=5, manual_note="why"),
    ])
    assert _start(tmp_path, force=True) == ["agent-source"]


def test_line_ids_limit_the_targets(tmp_path: Path) -> None:
    _save(tmp_path, [EstimateLine(id="a", description="A"), EstimateLine(id="b", description="B")])
    assert _start(tmp_path, line_ids=["b", "missing"]) == ["b"]


# --- running ----------------------------------------------------------------

async def test_findings_become_the_lines_sources(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert line.research_note is None
    assert [(s.name, s.unit_price, s.found_by) for s in line.sources] == [("cdw.com", 100.0, "agent")]
    assert line.research_search_suggestions == "<div>g</div>"
    assert "Acme Reseller" in fake_provider.prompts[0]


async def test_nothing_found_is_done_with_a_note(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert line.research_note == "No independent pricing found"
    assert line.sources == []
    assert line.research_search_suggestions is None


async def test_one_failing_line_does_not_stop_the_others(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [
        EstimateLine(id="bad", description="Broken widget"),
        EstimateLine(id="unreadable", description="Odd widget"),
        EstimateLine(id="good", description="Rack server"),
    ])
    fake_provider.replies["Broken widget"] = RuntimeError("quota exceeded")
    fake_provider.replies["Odd widget"] = SearchResult(text="I could not find anything.")
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    assert _line(tmp_path, "bad").research_status == "failed"
    assert _line(tmp_path, "bad").research_note == "Research failed"
    assert _line(tmp_path, "unreadable").research_status == "failed"
    assert _line(tmp_path, "unreadable").research_note == "The research reply could not be read"
    assert _line(tmp_path, "good").research_status == "done"


async def test_a_slow_line_times_out(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(prompt: str) -> SearchResult:
        await asyncio.sleep(1)
        return _reply()

    monkeypatch.setattr(fake_provider, "search", slow)
    monkeypatch.setattr(runner, "LINE_TIMEOUT_SECONDS", 0.01)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert (line.research_status, line.research_note) == ("failed", "Research timed out")


async def test_a_price_the_user_entered_meanwhile_wins(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    def user_prices_it(current: Estimate | None) -> Estimate:
        assert current is not None
        current.lines[0].manual_unit_price = 42
        current.lines[0].manual_note = "No pricing found"
        return current

    store.mutate(tmp_path, "PR-1", user_prices_it)
    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert line.sources == []
    assert line.manual_unit_price == 42


async def test_a_rerun_replaces_only_agent_sources(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", sources=[_source("agent", "old")],
    )])
    fake_provider.replies["Rack server"] = _reply(price=120.0)
    started = _start(tmp_path, force=True)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    assert [s.unit_price for s in _line(tmp_path, "l1").sources] == [120.0]


async def test_a_failed_rerun_keeps_the_earlier_findings(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", sources=[_source("agent", "old")],
    )])
    fake_provider.replies["Rack server"] = RuntimeError("boom")
    started = _start(tmp_path, force=True)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "failed"
    assert [s.id for s in line.sources] == ["old"]


async def test_a_line_or_estimate_deleted_meanwhile_is_skipped(
    tmp_path: Path, fake_provider
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", [*started, "gone"], fake_provider, CONTEXT)
    assert _line(tmp_path, "l1").research_status == "done"

    store.delete(tmp_path, "PR-1")
    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)
    assert store.load(tmp_path, "PR-1") is None


async def test_at_most_three_lines_run_at_once(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    running = 0
    peak = 0

    async def tracked(prompt: str) -> SearchResult:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        return SearchResult(text="[]")

    monkeypatch.setattr(fake_provider, "search", tracked)
    _save(tmp_path, [EstimateLine(id=f"l{i}", description=f"Item {i}") for i in range(7)])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    assert peak == 3


def _estimate(seeded_from: str | None) -> Estimate:
    return Estimate(
        intake_id="PR-1", seeded_from_quote_id=seeded_from,
        created_at="2026-10-01T00:00:00+00:00", updated_at="2026-10-01T00:00:00+00:00",
    )


def _write_quote(output_dir: Path, quote_id: str, vendor: object) -> None:
    (output_dir / "quote-analysis").mkdir(exist_ok=True)
    (output_dir / "quote-analysis" / f"{quote_id}.json").write_text(json.dumps({
        "extracted_data": {"vendor_name": vendor},
    }))


def _write_intake(output_dir: Path, text: str) -> None:
    (output_dir / "sessions").mkdir(exist_ok=True)
    (output_dir / "sessions" / "intake-PR-1.json").write_text(text)


def test_context_names_the_vendor_of_the_quote_the_estimate_was_seeded_from(
    tmp_path: Path,
) -> None:
    _write_quote(tmp_path, "q-1", "Acme Reseller")
    assert runner.context_for(tmp_path, "PR-1", _estimate("q-1")).vendor_names == ["Acme Reseller"]
    assert runner.context_for(tmp_path, "PR-1", _estimate(None)).vendor_names == []
    assert runner.context_for(tmp_path, "PR-1", _estimate("missing")).vendor_names == []


def test_context_names_the_vendor_of_the_intakes_current_quote_too(tmp_path: Path) -> None:
    _write_quote(tmp_path, "q-1", "Acme Reseller")
    _write_quote(tmp_path, "q-2", "Other Vendor LLC")
    _write_intake(tmp_path, json.dumps({"id": "PR-1", "quote_id": "q-2"}))

    assert runner.context_for(tmp_path, "PR-1", _estimate(None)).vendor_names == ["Other Vendor LLC"]
    both = runner.context_for(tmp_path, "PR-1", _estimate("q-1")).vendor_names
    assert sorted(both) == ["Acme Reseller", "Other Vendor LLC"]


def test_context_vendors_are_distinct_and_non_empty(tmp_path: Path) -> None:
    _write_quote(tmp_path, "q-1", "Acme Reseller")
    _write_quote(tmp_path, "q-2", " Acme Reseller ")
    _write_quote(tmp_path, "q-3", "  ")
    _write_quote(tmp_path, "q-4", 12)
    _write_intake(tmp_path, json.dumps({"id": "PR-1", "quote_id": "q-2"}))
    assert runner.context_for(tmp_path, "PR-1", _estimate("q-1")).vendor_names == ["Acme Reseller"]

    for quote_id in ("q-3", "q-4"):
        _write_intake(tmp_path, json.dumps({"id": "PR-1", "quote_id": quote_id}))
        assert runner.context_for(tmp_path, "PR-1", _estimate(None)).vendor_names == []


@pytest.mark.parametrize("text", ["not json", "[1, 2]", "{\"quote_id\": 7}", "{\"quote_id\": \"../x\"}"])
def test_context_survives_an_unusable_intake_record(tmp_path: Path, text: str) -> None:
    _write_quote(tmp_path, "q-1", "Acme Reseller")
    _write_intake(tmp_path, text)
    assert runner.context_for(tmp_path, "PR-1", _estimate("q-1")).vendor_names == ["Acme Reseller"]


@pytest.mark.parametrize(("length", "stored"), [(20_000, True), (20_001, False)])
async def test_oversized_search_suggestions_are_not_stored(
    tmp_path: Path, fake_provider, length: int, stored: bool
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    reply = _reply()
    reply.search_suggestions_html = "x" * length
    fake_provider.replies["Rack server"] = reply
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(line.sources) == 1
    assert line.research_search_suggestions == ("x" * length if stored else None)
