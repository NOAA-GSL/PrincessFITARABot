"""Background SAM lookups for sourcing checks."""
import asyncio
import logging
from datetime import UTC, datetime

import pytest

from app.models.sourcing import (
    CheckResult,
    Decision,
    SamEntity,
    SamFinding,
    Sourcing,
    SourcingEntry,
)
from app.sourcing import runner, sam, store
from app.sourcing.reconcile import NO_MANUFACTURER

NOW = datetime.now(UTC).isoformat()
REGISTERED = SamFinding(match="registered", candidates=[SamEntity(legal_name="APC Inc", uei="UEI1")])


class FakeSam:
    def __init__(self, answers=None, delay=0.0):
        self.answers = answers or {}
        self.names = []
        self.fresh = []
        self.delay = delay

    async def lookup(self, name, *, fresh=False):
        self.names.append(name)
        self.fresh.append(fresh)
        await asyncio.sleep(self.delay)
        answer = self.answers.get(name, SamFinding(match="not_found"))
        if isinstance(answer, Exception):
            raise answer
        return answer


def _seed(tmp_path, *entries):
    store.mutate(tmp_path, "PR-1", lambda current: Sourcing(
        intake_id="PR-1", entries=list(entries), created_at=NOW, updated_at=NOW))


def _line(id="a", manufacturer="APC", **check):
    return SourcingEntry(id=f"line-{id}", subject="line", line_id=id,
                         item=["UPS", "", manufacturer], checks={"sam_manufacturer": CheckResult(**check)})


def _vendor(name="Acme LLC", **check):
    return SourcingEntry(id="vendor", subject="vendor", vendor_name=name,
                         item=[name, "", ""], checks={"sam_vendor": CheckResult(**check)})


def _start(tmp_path, **kwargs):
    started = []

    def apply(current):
        started.extend(runner.mark_running(current, "run-1", **kwargs))
        return current

    store.mutate(tmp_path, "PR-1", apply)
    return started


def _check(tmp_path, entry_id="line-a", key="sam_manufacturer"):
    entry = next(e for e in store.load(tmp_path, "PR-1").entries if e.id == entry_id)
    return entry.checks[key]


def test_mark_running_picks_idle_and_stale_checks(tmp_path):
    _seed(tmp_path, _line("a"), _line("b", status="done"),
          _line("c", status="running", started_at="2000-01-01T00:00:00+00:00"),
          _line("d", manufacturer="", status="skipped", note=NO_MANUFACTURER))
    assert _start(tmp_path) == [("line-a", "sam_manufacturer"), ("line-c", "sam_manufacturer")]
    assert _check(tmp_path).run_id == "run-1"


def test_force_picks_finished_checks_but_not_a_line_without_manufacturer(tmp_path):
    _seed(tmp_path, _line("b", status="done"), _line("e", status="skipped", note=sam.NOT_CONFIGURED),
          _line("d", manufacturer="", status="skipped", note=NO_MANUFACTURER))
    assert [t[0] for t in _start(tmp_path, force=True)] == ["line-b", "line-e"]


def test_mark_running_can_be_limited_to_entries(tmp_path):
    _seed(tmp_path, _line("a"), _line("b"))
    assert _start(tmp_path, entry_ids=["line-b"]) == [("line-b", "sam_manufacturer")]


async def test_run_stores_findings(tmp_path):
    _seed(tmp_path, _line("a"), _vendor())
    targets = _start(tmp_path)
    client = FakeSam({"APC": REGISTERED})
    await runner.run(tmp_path, "PR-1", targets, "run-1", client)
    assert sorted(client.names) == ["APC", "Acme LLC"]
    done = _check(tmp_path)
    assert (done.status, done.sam.match, done.run_id) == ("done", "registered", "run-1")
    assert done.checked_at
    assert _check(tmp_path, "vendor", "sam_vendor").sam.match == "not_found"


async def test_no_client_skips(tmp_path):
    _seed(tmp_path, _line("a"))
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", None)
    check = _check(tmp_path)
    assert (check.status, check.note) == ("skipped", sam.NOT_CONFIGURED)


async def test_a_sam_error_fails_the_check_with_its_note(tmp_path):
    _seed(tmp_path, _line("a"))
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1",
                     FakeSam({"APC": sam.SamError(sam.LIMIT_REACHED), "APC Inc.": sam.SamError(sam.LIMIT_REACHED)}))
    check = _check(tmp_path)
    assert (check.status, check.note) == ("failed", sam.LIMIT_REACHED)


async def test_a_timeout_fails_the_check(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "SAM_TIMEOUT_SECONDS", 0.01)
    _seed(tmp_path, _line("a"))
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", FakeSam(delay=0.1))
    check = _check(tmp_path)
    assert (check.status, check.note) == ("failed", runner.TIMED_OUT)


async def test_an_unexpected_error_fails_the_check(tmp_path):
    _seed(tmp_path, _line("a"))
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", FakeSam({"APC": RuntimeError("x")}))
    assert _check(tmp_path).status == "failed"


async def test_a_superseded_run_writes_nothing(tmp_path):
    _seed(tmp_path, _line("a"))
    targets = _start(tmp_path)

    def take_over(current):
        current.entries[0].checks["sam_manufacturer"].started_at = "2000-01-01T00:00:00+00:00"
        runner.mark_running(current, "run-2")
        return current

    store.mutate(tmp_path, "PR-1", take_over)
    await runner.run(tmp_path, "PR-1", targets, "run-1", FakeSam({"APC": REGISTERED}))
    check = _check(tmp_path)
    assert (check.status, check.run_id) == ("running", "run-2")


async def test_an_item_changed_meanwhile_writes_nothing_and_frees_the_check(tmp_path):
    _seed(tmp_path, _line("a"))
    targets = _start(tmp_path)

    def edit(current):
        current.entries[0].item = ["UPS", "", "Eaton"]
        return current

    class EditsDuringLookup(FakeSam):
        async def lookup(self, name, *, fresh=False):
            store.mutate(tmp_path, "PR-1", edit)  # the person edits while SAM is asked
            return await super().lookup(name, fresh=fresh)

    await runner.run(tmp_path, "PR-1", targets, "run-1", EditsDuringLookup({"APC": REGISTERED}))
    check = _check(tmp_path)
    assert check.sam is None
    # Idle, not left running until stale, so the next read starts it again.
    assert (check.status, check.run_id) == ("idle", None)


async def test_a_lookup_keeps_the_runs_other_checks_from_going_stale(tmp_path):
    _seed(tmp_path, _line("a"), _line("b"))
    targets = _start(tmp_path)

    def age(current):
        current.entries[1].checks["sam_manufacturer"].started_at = "2000-01-01T00:00:00+00:00"
        return current

    store.mutate(tmp_path, "PR-1", age)
    await runner.run(tmp_path, "PR-1", targets[:1], "run-1", FakeSam())
    waiting = _check(tmp_path, "line-b")
    assert waiting.status == "running" and not waiting.is_stale()


async def test_a_deleted_store_is_left_alone(tmp_path):
    _seed(tmp_path, _line("a"))
    targets = _start(tmp_path)
    store.delete(tmp_path, "PR-1")
    await runner.run(tmp_path, "PR-1", targets, "run-1", FakeSam())
    assert store.load(tmp_path, "PR-1") is None


async def test_a_failing_store_write_does_not_stop_the_other_checks(tmp_path, monkeypatch, caplog):
    _seed(tmp_path, _line("a"), _line("b", manufacturer="Eaton"))
    targets = _start(tmp_path)
    real_finish = runner._finish

    def flaky(output_dir, intake_id, target, *args):
        if target == ("line-a", "sam_manufacturer"):
            raise OSError("disk full")
        return real_finish(output_dir, intake_id, target, *args)

    monkeypatch.setattr(runner, "_finish", flaky)
    await runner.run(tmp_path, "PR-1", targets, "run-1", FakeSam())
    assert _check(tmp_path, "line-b").status == "done"
    assert _check(tmp_path, "line-a").status == "running"
    assert any("OSError" in r.getMessage() for r in caplog.records)


async def test_the_log_never_carries_the_exception_text(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    _seed(tmp_path, _line("a"))
    error = RuntimeError("https://api.sam.gov/?api_key=SECRET")
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", FakeSam({"APC": error}))
    assert caplog.records
    assert "SECRET" not in caplog.text and "api_key" not in caplog.text
    assert all(not r.exc_info for r in caplog.records)


async def test_names_that_normalise_alike_share_one_lookup(tmp_path):
    _seed(tmp_path, _line("a"), _line("b", manufacturer="APC Inc."), _line("c", manufacturer="Eaton"))
    # Either spelling may be the one asked, so both are answered.
    client = FakeSam({"APC": REGISTERED, "APC Inc.": REGISTERED})
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", client)
    assert len(client.names) == 2
    assert [_check(tmp_path, f"line-{i}").status for i in "abc"] == ["done"] * 3
    assert _check(tmp_path, "line-b").sam.match == "registered"


def _alike(tmp_path):
    _seed(tmp_path, _line("a"), _line("b", manufacturer="APC Inc."))
    return _start(tmp_path)


async def test_a_shared_lookup_error_fails_every_check_that_waited(tmp_path):
    client = FakeSam({"APC": sam.SamError(sam.LIMIT_REACHED), "APC Inc.": sam.SamError(sam.LIMIT_REACHED)})
    await runner.run(tmp_path, "PR-1", _alike(tmp_path), "run-1", client)
    assert len(client.names) == 1
    for i in "ab":
        check = _check(tmp_path, f"line-{i}")
        assert (check.status, check.note) == ("failed", sam.LIMIT_REACHED)


async def test_a_shared_lookup_timeout_fails_every_check_that_waited(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "SAM_TIMEOUT_SECONDS", 0.01)
    client = FakeSam(delay=0.1)
    await runner.run(tmp_path, "PR-1", _alike(tmp_path), "run-1", client)
    assert len(client.names) == 1
    for i in "ab":
        check = _check(tmp_path, f"line-{i}")
        assert (check.status, check.note) == ("failed", runner.TIMED_OUT)


async def test_a_name_that_normalises_to_nothing_needs_no_lookup(tmp_path):
    _seed(tmp_path, _line("a", manufacturer="&"))
    client = FakeSam()
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", client)
    check = _check(tmp_path)
    assert (check.status, check.sam.match) == ("done", "not_found")
    assert client.names == []


async def test_a_forced_run_asks_sam_afresh(tmp_path):
    _seed(tmp_path, _line("a", status="done", sam=REGISTERED), _line("b", manufacturer="APC Inc."))
    client = FakeSam({"APC": REGISTERED})
    await runner.run(tmp_path, "PR-1", _start(tmp_path, force=True), "run-1", client, fresh=True)
    assert client.fresh == [True]  # both lines share the one lookup, and it is fresh
    client = FakeSam({"APC": REGISTERED})
    _seed(tmp_path, _line("a"))
    await runner.run(tmp_path, "PR-1", _start(tmp_path), "run-1", client)
    assert client.fresh == [False]


def test_mark_running_keeps_the_decision_and_its_finding(tmp_path):
    decision = Decision(kind="noted", decided_at=NOW)
    _seed(tmp_path, _line("a", status="done", sam=NOT_FOUND, decision=decision))
    _start(tmp_path, force=True)
    check = _check(tmp_path)
    assert (check.status, check.decision, check.sam) == ("running", decision, NOT_FOUND)


def test_mark_running_without_a_decision_keeps_no_finding(tmp_path):
    _seed(tmp_path, _line("a", status="done", sam=REGISTERED))
    _start(tmp_path, force=True)
    assert _check(tmp_path).sam is None


NOT_FOUND = SamFinding(match="not_found")
AMBIGUOUS = SamFinding(match="ambiguous", candidates=[
    SamEntity(legal_name="APC Inc", uei="UEI1"), SamEntity(legal_name="APC Corp", uei="UEI2")])
OTHER_AMBIGUOUS = SamFinding(match="ambiguous", candidates=[
    SamEntity(legal_name="APC Inc", uei="UEI1"), SamEntity(legal_name="APC Ltd", uei="UEI3")])


def _decided(kind, sam_finding, uei=None):
    return CheckResult(status="running", run_id="run-1", sam=sam_finding,
                       decision=Decision(kind=kind, uei=uei, decided_at=NOW))


def _done(sam_finding):
    return CheckResult(status="done", run_id="run-1", sam=sam_finding, checked_at=NOW)


@pytest.mark.parametrize("previous,result,keeps", [
    (_decided("noted", NOT_FOUND), _done(NOT_FOUND), True),
    (_decided("noted", NOT_FOUND), _done(REGISTERED), False),
    (_decided("noted", NOT_FOUND), _done(AMBIGUOUS), False),
    (_decided("sam_pick", AMBIGUOUS, "UEI2"), _done(AMBIGUOUS), True),
    (_decided("sam_pick", AMBIGUOUS, "UEI1"), _done(OTHER_AMBIGUOUS), True),
    (_decided("sam_pick", AMBIGUOUS, "UEI2"), _done(OTHER_AMBIGUOUS), False),
    (_decided("sam_pick", AMBIGUOUS, "UEI2"), _done(NOT_FOUND), False),
    (_decided("sam_pick", AMBIGUOUS, None), _done(AMBIGUOUS), True),
    (_decided("sam_pick", AMBIGUOUS, None), _done(SamFinding(
        match="ambiguous", candidates=list(reversed(AMBIGUOUS.candidates)))), True),
    (_decided("sam_pick", AMBIGUOUS, None), _done(OTHER_AMBIGUOUS), False),
    (_decided("sam_pick", AMBIGUOUS, None), _done(REGISTERED), False),
    (_decided("sam_pick", None, None), _done(AMBIGUOUS), False),
    (_decided("noted", NOT_FOUND), CheckResult(status="failed", note=runner.FAILED), False),
    (_decided("noted", NOT_FOUND), CheckResult(status="skipped", note=sam.NOT_CONFIGURED), False),
    (CheckResult(status="running"), _done(NOT_FOUND), False),
])
def test_keeps_decision(previous, result, keeps):
    assert runner.keeps_decision(previous, result) is keeps


async def test_a_decision_that_still_fits_survives_the_run(tmp_path):
    _seed(tmp_path, _line("a", status="done", sam=AMBIGUOUS,
                          decision=Decision(kind="sam_pick", uei="UEI2", decided_at=NOW)))
    await runner.run(tmp_path, "PR-1", _start(tmp_path, force=True), "run-1", FakeSam({"APC": AMBIGUOUS}))
    check = _check(tmp_path)
    assert (check.status, check.decision.uei, check.sam) == ("done", "UEI2", AMBIGUOUS)


async def test_a_decision_that_no_longer_fits_is_dropped(tmp_path):
    _seed(tmp_path, _line("a", status="done", sam=AMBIGUOUS,
                          decision=Decision(kind="sam_pick", uei="UEI2", decided_at=NOW)))
    await runner.run(tmp_path, "PR-1", _start(tmp_path, force=True), "run-1", FakeSam({"APC": REGISTERED}))
    check = _check(tmp_path)
    assert (check.status, check.decision, check.sam) == ("done", None, REGISTERED)


@pytest.mark.parametrize("client, note", [
    (FakeSam({"APC": sam.SamError(sam.LIMIT_REACHED)}), sam.LIMIT_REACHED),
    (None, sam.NOT_CONFIGURED),
])
async def test_a_failed_check_again_keeps_the_decision_and_its_finding(tmp_path, client, note):
    """No new finding to judge it by, so the decision stands, beside the failure."""
    decision = Decision(kind="noted", decided_at=NOW)
    _seed(tmp_path, _line("a", status="done", sam=NOT_FOUND, decision=decision))
    await runner.run(tmp_path, "PR-1", _start(tmp_path, force=True), "run-1", client)
    check = _check(tmp_path)
    assert (check.status, check.note, check.decision, check.sam) == (
        "skipped" if client is None else "failed", note, decision, NOT_FOUND)


async def test_a_failed_check_without_a_decision_keeps_no_finding(tmp_path):
    _seed(tmp_path, _line("a", status="done", sam=NOT_FOUND))
    await runner.run(tmp_path, "PR-1", _start(tmp_path, force=True), "run-1",
                     FakeSam({"APC": sam.SamError(sam.LIMIT_REACHED)}))
    check = _check(tmp_path)
    assert (check.status, check.decision, check.sam) == ("failed", None, None)
