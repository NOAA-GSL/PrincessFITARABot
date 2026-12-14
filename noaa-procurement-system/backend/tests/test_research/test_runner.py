"""Tests for running research and writing its results."""
import asyncio
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.estimates import store
from app.llm.base import SearchCitation, SearchResult, SearchSupport
from app.models.estimate import Estimate, EstimateLine, PriceSource
from app.research import runner
from app.research.findings import ResearchContext

CONTEXT = ResearchContext(vendor_names=["Acme Reseller"])
RUN = "run-1"


NOTHING = "No reliable price found."


def _reply(domain: str = "cdw.com", price: float = 100.0) -> SearchResult:
    """One price sentence, attributed by the search to a page on ``domain``."""
    sentence = f"{domain} lists it at ${price:.2f} per unit."
    return SearchResult(
        text=sentence,
        citations=[SearchCitation(domain=domain, uri=None)],
        supports=[SearchSupport(text=sentence, citation_indices=[0])],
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


def _start(output_dir: Path, run_id: str = RUN, **kwargs: object) -> list[str]:
    started: list[str] = []

    def apply(current: Estimate | None) -> Estimate:
        assert current is not None
        started.extend(runner.mark_running(current.lines, run_id, **kwargs))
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
    assert line.research_run_id == RUN
    # A line that was not taken keeps whatever run it belonged to.
    assert _line(tmp_path, "running").research_run_id is None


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

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert line.research_note is None
    assert [(s.name, s.unit_price, s.found_by) for s in line.sources] == [("cdw.com", 100.0, "agent")]
    assert line.research_search_suggestions == "<div>g</div>"
    assert "Acme Reseller" in fake_provider.prompts[0]


async def test_nothing_found_is_done_with_a_note(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert line.research_note == "No independent pricing found"
    assert line.sources == []
    assert line.research_search_suggestions is None
    assert len(fake_provider.prompts) == 3


async def test_nothing_found_logs_the_length_of_the_reply_and_not_its_text(
    tmp_path: Path, fake_provider, caplog
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    reply = "Secret Corp lists it at $5.00 per unit."      # a price sentence the search tied to no page
    fake_provider.replies["Rack server"] = SearchResult(text=reply)
    started = _start(tmp_path)

    with caplog.at_level("DEBUG"):
        await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    messages = [r.getMessage() for r in caplog.records if r.name == "app.research.runner"]
    assert f"No sources for line l1 from a reply of {len(reply)} characters" in messages, messages
    # Nothing a model wrote reaches the log, from this module or the one that reads the reply.
    assert "Secret" not in caplog.text and "$5.00" not in caplog.text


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

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert _line(tmp_path, "bad").research_status == "failed"
    assert _line(tmp_path, "bad").research_note == "Research failed"
    assert _line(tmp_path, "unreadable").research_status == "failed"
    assert _line(tmp_path, "unreadable").research_note == "The research reply could not be read"
    assert _line(tmp_path, "good").research_status == "done"


async def test_a_slow_line_times_out(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def slow(prompt: str) -> SearchResult:
        prompts.append(prompt)
        await asyncio.sleep(1)
        return _reply()

    monkeypatch.setattr(fake_provider, "search", slow)
    monkeypatch.setattr(runner, "LINE_TIMEOUT_SECONDS", 0.01)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert (line.research_status, line.research_note) == ("failed", "Research timed out")
    # A timeout is the provider's problem, not the model's variance: no retry.
    assert len(prompts) == 1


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
    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert line.sources == []
    assert line.manual_unit_price == 42
    # Priced before its turn came: no search is spent on it.
    assert fake_provider.prompts == []


async def test_a_rerun_replaces_only_agent_sources(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", sources=[_source("agent", "old")],
    )])
    fake_provider.replies["Rack server"] = _reply(price=120.0)
    started = _start(tmp_path, force=True)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert [s.unit_price for s in _line(tmp_path, "l1").sources] == [120.0]


async def test_a_failed_rerun_keeps_the_earlier_findings(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", sources=[_source("agent", "old")],
    )])
    fake_provider.replies["Rack server"] = RuntimeError("boom")
    started = _start(tmp_path, force=True)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "failed"
    assert [s.id for s in line.sources] == ["old"]


async def test_a_line_or_estimate_deleted_meanwhile_is_skipped(
    tmp_path: Path, fake_provider
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", [*started, "gone"], RUN, fake_provider, CONTEXT)
    assert _line(tmp_path, "l1").research_status == "done"

    store.delete(tmp_path, "PR-1")
    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)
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
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", tracked)
    _save(tmp_path, [EstimateLine(id=f"l{i}", description=f"Item {i}") for i in range(7)])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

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

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(line.sources) == 1
    assert line.research_search_suggestions == ("x" * length if stored else None)


# --- edits while research runs ----------------------------------------------

def _edit(output_dir: Path, line_id: str, **fields: object) -> None:
    """Change a stored line the way a request from the user would."""
    def apply(current: Estimate | None) -> Estimate:
        assert current is not None
        line = next(ln for ln in current.lines if ln.id == line_id)
        for name, value in fields.items():
            setattr(line, name, value)
        return current

    store.mutate(output_dir, "PR-1", apply)


@pytest.mark.parametrize("field", ["description", "part_number", "manufacturer"])
async def test_an_item_edited_mid_run_is_researched_again_and_gets_no_stale_findings(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        if len(prompts) == 1:
            _edit(tmp_path, "l1", **{field: "Changed-77"})
            return _reply("cdw.com", 100.0)
        return _reply("dell.com", 200.0)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(prompts) == 2
    assert "Changed-77" in prompts[1]
    assert [(s.name, s.unit_price) for s in line.sources] == [("dell.com", 200.0)]
    assert line.research_status == "done"


async def test_a_failure_for_an_item_edited_mid_run_is_not_reported(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        if len(prompts) == 1:
            _edit(tmp_path, "l1", description="Tower server")
        if len(prompts) <= 2:
            raise RuntimeError("boom")
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    # The old item was searched once and failed; the new item failed once,
    # and was tried twice more and found nothing.
    assert [("Tower server" in p) for p in prompts] == [False, True, True, True]
    assert (line.research_status, line.research_note) == ("done", "No independent pricing found")


async def test_an_item_edited_during_both_runs_is_left_idle(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        _edit(tmp_path, "l1", description=f"Edit {len(prompts)}")
        return _reply()

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(prompts) == 2
    assert (line.research_status, line.research_note) == ("idle", None)
    assert line.sources == []


async def test_a_source_the_user_added_meanwhile_wins(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def search(prompt: str) -> SearchResult:
        _edit(tmp_path, "l1", sources=[_source("user", "mine")])
        return _reply()

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert [s.id for s in line.sources] == ["mine"]
    assert (line.research_status, line.research_note) == ("done", None)
    assert line.research_search_suggestions is None


@pytest.mark.parametrize("priced_with", ["manual price", "source"])
async def test_a_failure_on_a_line_the_user_priced_meanwhile_is_not_reported(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch, priced_with: str
) -> None:
    async def search(prompt: str) -> SearchResult:
        if priced_with == "source":
            _edit(tmp_path, "l1", sources=[_source("user", "mine")])
        else:
            _edit(tmp_path, "l1", manual_unit_price=42, manual_note="Phone quote")
        raise RuntimeError("quota exceeded")

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert (line.research_status, line.research_note) == ("done", None)


async def test_a_line_deleted_while_its_search_runs_is_skipped(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    def remove(current: Estimate | None) -> Estimate:
        assert current is not None
        current.lines = [ln for ln in current.lines if ln.id != "l1"]
        return current

    async def search(prompt: str) -> SearchResult:
        if "Rack server" in prompt:
            store.mutate(tmp_path, "PR-1", remove)
        return _reply()

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [
        EstimateLine(id="l1", description="Rack server"),
        EstimateLine(id="l2", description="Rail kit"),
    ])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    estimate = store.load(tmp_path, "PR-1")
    assert estimate is not None
    assert [ln.id for ln in estimate.lines] == ["l2"]
    assert estimate.lines[0].research_status == "done"


async def test_an_estimate_deleted_while_its_search_runs_stays_deleted(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def search(prompt: str) -> SearchResult:
        store.delete(tmp_path, "PR-1")
        return _reply()

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert store.load(tmp_path, "PR-1") is None


# --- one run at a time owns a line ------------------------------------------

@pytest.mark.parametrize("late", ["done", "failed"])
async def test_a_superseded_run_cannot_change_a_line_a_newer_run_finished(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch, late: str
) -> None:
    async def search(prompt: str) -> SearchResult:
        # While the old run waits for its reply, a newer run takes the line and finishes it.
        _edit(
            tmp_path, "l1", research_run_id="new-run", research_status="done",
            sources=[_source("agent", "newer")],
        )
        if late == "failed":
            raise RuntimeError("boom")
        return _reply(price=999.0)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path, run_id="old-run")

    await runner.run(tmp_path, "PR-1", started, "old-run", fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert [s.id for s in line.sources] == ["newer"]
    assert (line.research_status, line.research_note) == ("done", None)


async def test_a_superseded_run_cannot_finish_a_line_a_newer_run_is_researching(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def search(prompt: str) -> SearchResult:
        _edit(tmp_path, "l1", research_run_id="new-run")
        return _reply()

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path, run_id="old-run")

    await runner.run(tmp_path, "PR-1", started, "old-run", fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert (line.research_status, line.research_run_id) == ("running", "new-run")
    assert line.sources == []


async def test_a_run_does_not_research_a_line_it_no_longer_owns(
    tmp_path: Path, fake_provider
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path, run_id="old-run")
    _edit(tmp_path, "l1", research_run_id="new-run")

    await runner.run(tmp_path, "PR-1", started, "old-run", fake_provider, CONTEXT)

    assert fake_provider.prompts == []
    assert _line(tmp_path, "l1").research_status == "running"


# --- long runs --------------------------------------------------------------

async def test_queued_lines_do_not_go_stale_while_they_wait(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [datetime(2026, 10, 2, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(runner, "_now", lambda: clock[0])
    stale: list[str] = []

    async def search(prompt: str) -> SearchResult:
        # Every search takes a minute and a half and each line is searched
        # three times, so ten lines take far longer than the five minutes after
        # which a silent run is given up for lost.
        clock[0] += timedelta(seconds=90)
        estimate = store.load(tmp_path, "PR-1")
        assert estimate is not None
        stale.extend(ln.id for ln in estimate.lines if ln.research_is_stale(now=clock[0]))
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id=f"l{i}", description=f"Item {i}") for i in range(10)])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert clock[0] - datetime(2026, 10, 2, 12, 0, tzinfo=UTC) == timedelta(minutes=45)
    assert stale == []
    estimate = store.load(tmp_path, "PR-1")
    assert estimate is not None
    assert {ln.research_status for ln in estimate.lines} == {"done"}


async def test_the_heartbeat_leaves_other_runs_and_finished_lines_alone(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier = datetime(2026, 10, 2, 11, 0, tzinfo=UTC).isoformat()
    monkeypatch.setattr(runner, "_now", lambda: datetime(2026, 10, 2, 12, 0, tzinfo=UTC))
    _save(tmp_path, [
        EstimateLine(id="mine", description="Rack server"),
        EstimateLine(
            id="theirs", description="Rail kit", research_status="running",
            research_started_at=earlier, research_run_id="other-run",
        ),
        EstimateLine(
            id="finished", description="Cable", research_status="done",
            research_started_at=earlier, research_run_id=RUN,
            manual_unit_price=5, manual_note="why",
        ),
    ])
    started = _start(tmp_path, line_ids=["mine"])

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert _line(tmp_path, "theirs").research_started_at == earlier
    assert _line(tmp_path, "finished").research_started_at == earlier


@pytest.mark.parametrize("found", [True, False])
async def test_the_store_is_never_used_on_the_event_loop(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch, found: bool
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    if found:
        fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    loop_thread = threading.get_ident()
    on_the_loop: list[str] = []
    for name in ("exists", "load", "mutate"):
        def watched(*args: object, _real=getattr(store, name), _name: str = name) -> object:
            if threading.get_ident() == loop_thread:
                on_the_loop.append(_name)
            return _real(*args)

        monkeypatch.setattr(store, name, watched)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)
    monkeypatch.undo()

    assert on_the_loop == []
    assert _line(tmp_path, "l1").research_status == "done"
    assert len(fake_provider.prompts) == (1 if found else 3)


async def test_a_run_cannot_finish_a_line_that_was_reset_meanwhile(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def search(prompt: str) -> SearchResult:
        # Reset by an edit, as when the part number of a line with a lost run changes.
        _edit(tmp_path, "l1", research_status="idle")
        return _reply()

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "idle"
    assert line.sources == []


async def test_the_line_tells_findings_who_makes_the_item(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [
        EstimateLine(id="l1", description="Rack server", manufacturer="Dell"),
        EstimateLine(id="l2", description="Tower server"),
    ])
    fake_provider.replies["Rack server"] = _reply("dell.com")
    fake_provider.replies["Tower server"] = _reply("dell.com")
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert _line(tmp_path, "l1").sources[0].source_type == "manufacturer_list"
    assert _line(tmp_path, "l2").sources[0].source_type == "commercial_catalog"


# --- a second attempt ---------------------------------------------------------

def _replies_in_turn(fake_provider, monkeypatch: pytest.MonkeyPatch, replies: list) -> list[str]:
    """Answer successive searches with ``replies``; an exception is raised."""
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        reply = replies[len(prompts) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(fake_provider, "search", search)
    return prompts


async def test_a_miss_is_searched_once_more_and_the_second_result_is_stored(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = _replies_in_turn(fake_provider, monkeypatch, [SearchResult(text=NOTHING), _reply()])
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(prompts) == 2
    assert line.research_status == "done"
    assert [s.unit_price for s in line.sources] == [100.0]
    assert line.research_note is None


async def test_a_failure_is_searched_once_more(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = _replies_in_turn(fake_provider, monkeypatch, [RuntimeError("boom"), _reply()])
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert len(prompts) == 2
    assert [s.unit_price for s in _line(tmp_path, "l1").sources] == [100.0]


async def test_three_misses_are_reported_as_nothing_found(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = _replies_in_turn(
        fake_provider, monkeypatch, [SearchResult(text=NOTHING)] * 3
    )
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(prompts) == 3
    assert (line.research_status, line.research_note) == ("done", "No independent pricing found")


async def test_a_first_attempt_that_finds_a_price_is_not_repeated(
    tmp_path: Path, fake_provider
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert len(fake_provider.prompts) == 1


async def test_the_run_shows_it_is_alive_between_attempts(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [datetime(2026, 10, 2, 12, 0, tzinfo=UTC)]
    monkeypatch.setattr(runner, "_now", lambda: clock[0])
    seen: list[str | None] = []

    async def search(prompt: str) -> SearchResult:
        seen.append(_line(tmp_path, "l1").research_started_at)
        clock[0] += timedelta(seconds=200)
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    # Each later attempt starts from a fresh mark: 200 s after the one before.
    first, second, third = (datetime.fromisoformat(s) for s in seen if s)
    assert (second - first, third - second) == (timedelta(seconds=200), timedelta(seconds=200))


async def test_a_line_taken_by_a_newer_run_between_attempts_is_left_to_it(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        # A newer run takes the line while the first attempt is out.
        def take(current: Estimate | None) -> Estimate:
            assert current is not None
            current.lines[0].research_run_id = "run-2"
            return current

        store.mutate(tmp_path, "PR-1", take)
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(prompts) == 1
    assert (line.research_status, line.research_run_id) == ("running", "run-2")


async def test_a_line_the_user_priced_during_the_first_attempt_is_not_searched_again(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        _edit(tmp_path, "l1", manual_unit_price=5, manual_note="Phone quote")
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert len(prompts) == 1
    assert (line.research_status, line.research_note, line.manual_unit_price) == ("done", None, 5)


async def test_an_item_edited_during_the_first_attempt_is_not_searched_again_as_it_was(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        if len(prompts) == 1:
            _edit(tmp_path, "l1", description="Tower server")
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    # The old item once; then the new item, three times because nothing was found.
    assert [("Tower server" in p) for p in prompts] == [False, True, True, True]
    assert (line.research_status, line.research_note) == ("done", "No independent pricing found")


async def test_a_line_deleted_during_the_first_attempt_is_searched_once(
    tmp_path: Path, fake_provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    def remove(current: Estimate | None) -> Estimate:
        assert current is not None
        current.lines = [ln for ln in current.lines if ln.id != "l1"]
        return current

    async def search(prompt: str) -> SearchResult:
        prompts.append(prompt)
        store.mutate(tmp_path, "PR-1", remove)
        return SearchResult(text=NOTHING)

    monkeypatch.setattr(fake_provider, "search", search)
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    estimate = store.load(tmp_path, "PR-1")
    assert estimate is not None
    assert (len(prompts), estimate.lines) == (1, [])


async def test_the_second_attempt_is_logged(tmp_path: Path, fake_provider, caplog) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Rack server")])
    started = _start(tmp_path)

    with caplog.at_level("INFO", logger="app.research.runner"):
        await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    assert any("l1" in r.message and "again" in r.message for r in caplog.records), [
        r.message for r in caplog.records
    ]


async def test_nothing_found_clears_stale_search_suggestions(
    tmp_path: Path, fake_provider
) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", research_status="done",
        research_note="No independent pricing found", research_search_suggestions="<div>old</div>",
    )])
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.sources == []
    assert line.research_search_suggestions is None


# --- searching again ----------------------------------------------------------

async def test_an_empty_rerun_keeps_the_earlier_findings(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", sources=[_source("agent", "old")],
        research_status="done", research_search_suggestions="<div>old</div>",
    )])
    started = _start(tmp_path, force=True)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert [s.id for s in line.sources] == ["old"]
    assert line.research_status == "done"
    assert line.research_note == "Searched again and found nothing new"
    assert line.research_search_suggestions == "<div>old</div>"


async def test_sources_found_replace_a_price_taken_from_the_quote(
    tmp_path: Path, fake_provider
) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", quote_item_index=0, quote_unit_price=50,
        research_status="done", research_note="No independent pricing found",
    )])
    fake_provider.replies["Rack server"] = _reply()
    started = _start(tmp_path, force=True)
    assert started == ["l1"]

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.quote_unit_price is None
    assert line.resolve_basis() == "median"


async def test_an_empty_search_leaves_a_quote_price_in_place(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", quote_item_index=0, quote_unit_price=50,
        research_status="done", research_note="No independent pricing found",
    )])
    started = _start(tmp_path, force=True)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.quote_unit_price == 50
    assert line.research_note == "No independent pricing found"


def test_a_quote_priced_line_is_researched_only_when_forced(tmp_path: Path) -> None:
    _save(tmp_path, [EstimateLine(
        id="l1", description="Rack server", quote_item_index=0, quote_unit_price=50,
        research_status="done", research_note="No independent pricing found",
    )])
    assert _start(tmp_path) == []
    assert _start(tmp_path, force=True) == ["l1"]


# --- an item that is only described -----------------------------------------

def _naming_reply(product: str, domain: str = "cleartub.com", price: float = 478.0) -> SearchResult:
    """One sentence that names the product it prices, attributed by the search to a page on ``domain``."""
    sentence = f"{domain} lists {product} at ${price:.2f} per unit."
    return SearchResult(text=sentence, citations=[SearchCitation(domain=domain, uri=None)],
                        supports=[SearchSupport(text=sentence, citation_indices=[0])])


async def test_a_described_item_is_priced_by_a_named_product_which_is_kept(tmp_path: Path, fake_provider) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Hot tub hammock")])
    fake_provider.replies["Hot tub hammock"] = _naming_reply("the Zero Gravity Spa Hammock")
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.research_status == "done"
    assert [(s.name, s.unit_price, s.priced_product) for s in line.sources] == [
        ("cleartub.com", 478.0, "Zero Gravity Spa Hammock")]
    # The form that names the product is the one asked for.
    assert "lists <product name> at" in fake_provider.prompts[0]


@pytest.mark.parametrize("given", [{"part_number": "ZG-150"}, {"manufacturer": "Cleartub"}])
async def test_a_named_product_is_not_a_price_of_an_item_with_a_make_or_part_number(
    tmp_path: Path, fake_provider, given: dict[str, str]
) -> None:
    _save(tmp_path, [EstimateLine(id="l1", description="Hot tub hammock", **given)])
    fake_provider.replies["Hot tub hammock"] = _naming_reply("Another Hammock")
    started = _start(tmp_path)

    await runner.run(tmp_path, "PR-1", started, RUN, fake_provider, CONTEXT)

    line = _line(tmp_path, "l1")
    assert line.sources == []
    assert (line.research_status, line.research_note) == ("failed", "The research reply could not be read")
    assert "lists it at" in fake_provider.prompts[0]
    assert len(fake_provider.prompts) == runner.SEARCH_ATTEMPTS == 3
