"""No test reaches a real model, and a model call that stalls holds nothing up.

The developer's ``.env`` may configure a real provider. A test that puts no
fake in its place is given none (tests/conftest.py), whichever way the code
under test asks for one: the forms then carry their templated narratives, as
they do where no provider is configured. Nothing here leaves the machine: the
provider classes are stand-ins.
"""
import asyncio
import io
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm import factory
from app.processors import form_filler
from tests.test_api.test_quote_persistence import _fake_pdf_bytes

IAA_INTAKE = {"requisition_number": "PR-NARRATIVE-1", "procurement_name": "Proprietary Widget",
              "vendor_name": "Acme Reseller Inc", "is_sole_source": True, "estimated_value": "5000",
              "base_year_start": "06/01/2026", "base_year_end": "05/31/2027"}


def _filler(tmp_path: Path) -> form_filler.NOAAFormFiller:
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return form_filler.NOAAFormFiller(intake_data=dict(IAA_INTAKE), output_dir=out,
                                      templates_dir=Path(__file__).resolve().parents[2] / "templates")


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Settings as a developer's ``.env`` gives them, with a recorder for the provider class. Returns what it was asked."""
    asked: list[str] = []

    class Recorder:
        def __init__(self, **_: object) -> None:
            pass

        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            asked.append(prompt)
            return "Narrative."

        async def extract_quote_data(self, text: str) -> object:
            asked.append(text)
            raise RuntimeError("a model was asked")

    monkeypatch.setattr(get_settings(), "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(get_settings(), "VERTEX_PROJECT_ID", "made-up-project")
    monkeypatch.setattr("app.llm.gemini.GeminiProvider", Recorder)
    return asked


def test_a_form_filled_by_a_test_that_replaces_nothing_asks_no_model_whatever_the_settings_say(
        tmp_path: Path, example_defaults: Path, configured: list[str]) -> None:
    filler = _filler(tmp_path)
    assert filler.fill_iaa_attachment_b() is not None
    assert configured == [], f"{len(configured)} model call(s) from a test that asked for no provider"
    # The narratives are the templated ones, as where no provider is configured.
    assert set(filler._generate_iaa_ai_content()) == {"description", "purpose_mission", "impact"}


def test_a_quote_analysed_by_a_test_that_replaces_nothing_asks_no_model_whatever_the_settings_say(
        client: TestClient, configured: list[str]) -> None:
    uploaded = client.post("/api/quotes/upload",
                           files={"file": ("quote.pdf", io.BytesIO(_fake_pdf_bytes()), "application/pdf")})
    analysed = client.post(f"/api/quotes/{uploaded.json()['id']}/analyze")
    # The route's own answer for a provider that cannot start: the analysis failed, and says so.
    assert (analysed.status_code, analysed.json()["status"]) == (200, "failed")
    assert configured == []


def test_no_way_of_asking_for_the_provider_gives_a_test_a_real_one(configured: list[str]) -> None:
    from app import llm
    from app.api.routes import quotes

    for ask in (factory.get_llm_provider, factory.get_cached_llm_provider, llm.get_llm_provider,
                quotes.get_llm_provider):
        with pytest.raises(factory.LLMProviderError):
            ask()


def test_a_provider_a_test_puts_in_place_is_the_one_asked(tmp_path: Path, example_defaults: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    class Fake:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            asked.append(prompt)
            return "A narrative of the test's own."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: Fake())
    assert set(_filler(tmp_path)._generate_iaa_ai_content().values()) == {"A narrative of the test's own."}
    assert len(asked) == 3


def test_a_narrative_call_that_never_comes_back_leaves_no_thread_the_process_would_wait_for(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Python waits, when it ends, for every thread that is not a daemon: a stalled call on one never lets it end.

    The wait for one narrative is cut short here, and the call is let go at
    the end so that this test leaves nothing behind.
    """
    never, calls = threading.Event(), []

    class Stalled:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(prompt)
            if len(calls) == 1:
                never.wait(60)                      # the blocking call of the SDK, on the worker thread
            return "Narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: Stalled())
    monkeypatch.setattr(form_filler, "NARRATIVE_WAIT_SECONDS", 0.5)
    monkeypatch.setattr(form_filler, "NARRATIVE_FLOOR_SECONDS", 0)      # the wait here stands for the 75 s
    before = set(threading.enumerate())
    try:
        began = time.monotonic()
        content = _filler(tmp_path)._generate_iaa_ai_content()
        # The one that stalled is the templated narrative, and so are the form's other sections:
        # none of them is asked for, so the form waits once and not once for each.
        assert len(calls) == 1 and time.monotonic() - began < 3 * 0.5
        assert set(content) == {"description", "purpose_mission", "impact"}
        assert "Narrative." not in content.values() and all(text.strip() for text in content.values())
        deadline = time.monotonic() + 5
        while True:
            held = [t for t in threading.enumerate() if t not in before and t.is_alive() and not t.daemon]
            if not held or time.monotonic() > deadline:
                break
            time.sleep(0.05)
        assert held == [], f"Python would wait for these when it ends: {[t.name for t in held]}"
    finally:
        never.set()
        for thread in set(threading.enumerate()) - before:
            thread.join(10)


def test_a_narrative_call_that_fails_at_once_does_not_keep_the_other_sections_from_being_asked_for(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the form's wait being spent ends the asking: an error that came at once cost the form next to nothing."""
    calls: list[str] = []

    class FailsOnce:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(prompt)
            if len(calls) == 1:
                raise TimeoutError("the provider's own time limit")
            return "Narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: FailsOnce())
    content = _filler(tmp_path)._generate_iaa_ai_content()
    assert len(calls) == 3 and content["description"] != "Narrative."
    assert (content["purpose_mission"], content["impact"]) == ("Narrative.", "Narrative.")


def test_a_form_has_one_wait_for_all_its_narratives_however_each_call_ends(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A call that stalls is ended by the provider's own limit, below the wait, and so is never waited out.

    The form still waits once: the wait is one for the whole form, each
    section is waited for only as long as is left of it, and a section
    that would begin with nothing left is not asked for.
    """
    wait, own_limit = 1.0, 0.8                      # stand for the 75 s and a Gemini call's 60 s
    calls: list[float] = []

    class StalledThenEndedByItsOwnLimit:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(time.monotonic())
            # The blocking call of the SDK, on the worker thread: a call that blocks is what the form must not wait out.
            time.sleep(own_limit)  # noqa: ASYNC251
            raise TimeoutError("the provider's own time limit")

    monkeypatch.setattr(factory, "get_llm_provider", lambda: StalledThenEndedByItsOwnLimit())
    monkeypatch.setattr(form_filler, "NARRATIVE_WAIT_SECONDS", wait)
    monkeypatch.setattr(form_filler, "NARRATIVE_FLOOR_SECONDS", 0)      # the wait here stands for the 75 s
    before = set(threading.enumerate())
    try:
        began = time.monotonic()
        content = _filler(tmp_path)._generate_iaa_ai_content()
        spent = time.monotonic() - began
        # The first is asked and fails at its limit; the second is asked and waited for what is left;
        # the third is not asked. Without the one wait: three calls and three times the limit.
        assert len(calls) == 2, f"{len(calls)} calls"
        assert wait - 0.05 <= spent < wait + 0.5, f"{spent:.2f}s against a wait of {wait}s"
        assert set(content) == {"description", "purpose_mission", "impact"}
        assert all(text.strip() for text in content.values())
    finally:
        for thread in set(threading.enumerate()) - before:
            thread.join(10)


def test_no_narrative_is_asked_for_once_the_form_s_wait_is_spent(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class SpendsTheWait:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(prompt)
            # As the SDK's call does, it blocks its worker thread: the second is left blocked when the wait is spent.
            time.sleep(0.4)  # noqa: ASYNC251
            return "Narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: SpendsTheWait())
    monkeypatch.setattr(form_filler, "NARRATIVE_WAIT_SECONDS", 0.6)
    monkeypatch.setattr(form_filler, "NARRATIVE_FLOOR_SECONDS", 0)      # the wait here stands for the 75 s
    before = set(threading.enumerate())
    try:
        content = _filler(tmp_path)._generate_iaa_ai_content()
        # The first came in time and is kept; the second was waited for what was left; the third not asked.
        assert len(calls) == 2 and content["description"] == "Narrative."
        assert "Narrative." not in (content["purpose_mission"], content["impact"])
    finally:
        for thread in set(threading.enumerate()) - before:
            thread.join(10)


def test_a_narrative_is_not_asked_for_when_less_than_the_floor_is_left_of_the_form_s_wait(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A call begun with a moment left cannot come back in it: it would cost a model call and give nothing."""
    assert form_filler.NARRATIVE_FLOOR_SECONDS == 2
    calls: list[str] = []

    class TakesAWhile:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(prompt)
            await asyncio.sleep(0.4)
            return "Narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: TakesAWhile())
    monkeypatch.setattr(form_filler, "NARRATIVE_WAIT_SECONDS", 2.3)
    content = _filler(tmp_path)._generate_iaa_ai_content()
    # The first has the whole wait; the second would begin with 1.9 s left, under the floor: not asked, nor the third.
    assert len(calls) == 1 and content["description"] == "Narrative."
    assert "Narrative." not in (content["purpose_mission"], content["impact"])
    assert all(text.strip() for text in content.values())


def test_a_narrative_is_asked_for_with_exactly_the_floor_left_and_not_with_less(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    clock = iter([100.0, 100.0, 173.0, 173.0 + 1e-6])       # the wait begins; 75, then 2, then just under 2 are left

    class Fake:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(prompt)
            return "Narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: Fake())
    # The form's own clock only: the event loop and the threads of the call keep the real one.
    monkeypatch.setattr(form_filler, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    content = _filler(tmp_path)._generate_iaa_ai_content()
    assert len(calls) == 2
    assert (content["description"], content["purpose_mission"]) == ("Narrative.", "Narrative.")
    assert content["impact"] != "Narrative." and content["impact"].strip()


@pytest.mark.parametrize("left", [0.0, -0.001, -30.0], ids=["nothing", "just past", "long past"])
def test_no_narrative_is_asked_for_with_nothing_left_of_the_wait_even_without_a_floor(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch, left: float) -> None:
    """With the floor at nothing, a section that would begin with nothing left is still not asked for."""
    calls: list[str] = []
    clock = iter([100.0] + [100.0 + 75 - left] * 3)

    class Fake:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            calls.append(prompt)
            return "Narrative."

    monkeypatch.setattr(factory, "get_llm_provider", lambda: Fake())
    monkeypatch.setattr(form_filler, "NARRATIVE_FLOOR_SECONDS", 0)
    # The form's own clock only: the event loop and the threads of the call keep the real one.
    monkeypatch.setattr(form_filler, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    content = _filler(tmp_path)._generate_iaa_ai_content()
    assert calls == [] and set(content) == {"description", "purpose_mission", "impact"}
    assert "Narrative." not in content.values() and all(text.strip() for text in content.values())


def test_a_narrative_call_that_fails_leaves_no_thread_behind(tmp_path: Path, example_defaults: Path,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    class Failing:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            raise RuntimeError("the call failed")

    monkeypatch.setattr(factory, "get_llm_provider", lambda: Failing())
    before = set(threading.enumerate())
    content = _filler(tmp_path)._generate_iaa_ai_content()
    assert set(content) == {"description", "purpose_mission", "impact"}
    deadline = time.monotonic() + 5
    while (left := [t for t in threading.enumerate() if t not in before and t.is_alive()]) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert left == [], f"left behind: {[t.name for t in left]}"


# ── the wait, the cache and the names the fixture replaces ───────────────────

def test_the_narratives_of_a_form_are_waited_for_as_long_as_the_constant_says_and_no_longer(
        tmp_path: Path, example_defaults: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The wait is NARRATIVE_WAIT_SECONDS and nothing else: a Gemini call's own HTTP limit is set below it.

    It is one wait for the form: each section is waited for what is left of it.
    """
    assert form_filler.NARRATIVE_WAIT_SECONDS == 75
    waits: list[object] = []
    join = threading.Thread.join

    def joined(thread: threading.Thread, timeout: float | None = None) -> None:
        if thread.name == "iaa-narrative":
            waits.append(timeout)
        join(thread, timeout)

    class Fake:
        async def generate_content(self, prompt: str, context: dict, max_tokens: int = 1000) -> str:
            return "Narrative."

    monkeypatch.setattr(threading.Thread, "join", joined)
    monkeypatch.setattr(factory, "get_llm_provider", lambda: Fake())
    _filler(tmp_path)._generate_iaa_ai_content()
    assert len(waits) == 3 and 74 < waits[0] <= 75 and waits == sorted(waits, reverse=True) and waits[2] > 74
    monkeypatch.setattr(form_filler, "NARRATIVE_WAIT_SECONDS", 7.25)
    waits.clear()
    _filler(tmp_path)._generate_iaa_ai_content()
    assert len(waits) == 3 and 6.25 < waits[0] <= 7.25 and waits == sorted(waits, reverse=True) and waits[2] > 6.25


class _CachedBeforeTheTest:
    """Stands for a provider that an earlier test, or anything outside a test, left cached."""


@pytest.fixture(scope="module")
def a_provider_cached_before_the_test() -> object:
    """Cached before any fixture of the test itself runs: a module's fixtures are set up first.

    Put there without asking the real factory for anything: the name the
    cached function looks up is replaced for the one call, by hand, as no
    fixture of a test is in place yet.
    """
    left, asked = _CachedBeforeTheTest(), factory.get_llm_provider
    factory.get_cached_llm_provider.cache_clear()
    factory.get_llm_provider = lambda: left
    try:
        assert factory.get_cached_llm_provider() is left
    finally:
        factory.get_llm_provider = asked
    assert factory.get_cached_llm_provider.cache_info().currsize == 1
    return left


def test_a_provider_cached_before_a_test_is_forgotten_before_the_test_runs(
        a_provider_cached_before_the_test: object) -> None:
    assert factory.get_cached_llm_provider.cache_info().currsize == 0
    with pytest.raises(factory.LLMProviderError):
        factory.get_cached_llm_provider()


def _factory_names_bound_in(source: str) -> list[str]:
    """The names a module binds, at its top level, to the factory's ``get_llm_provider``."""
    import ast

    return [alias.asname or alias.name
            for node in ast.parse(source).body if isinstance(node, ast.ImportFrom)
            and node.level == 0 and node.module in ("app.llm", "app.llm.factory")
            for alias in node.names if alias.name == "get_llm_provider"]


def test_every_name_in_the_application_bound_to_the_factory_function_is_replaced_for_a_test() -> None:
    """A module that imports the function by name keeps its own binding: replacing the factory's does not reach it.

    Looked for in the source of every module under ``app``, so that one
    added later is found here before it gives a test a real provider. The
    factory's own name and a name looked up when it is called (an import
    inside a function, ``factory.get_llm_provider()``) are replaced with
    the factory's.
    """
    import importlib

    import app as application

    assert _factory_names_bound_in("from app.llm.factory import get_llm_provider as ask, LLMProviderError\n") == ["ask"]
    assert _factory_names_bound_in("from app.llm import LLMProvider, get_llm_provider\n") == ["get_llm_provider"]
    assert _factory_names_bound_in("def f():\n    from app.llm.factory import get_llm_provider\n") == []
    assert _factory_names_bound_in("from app.llm.factory import get_cached_llm_provider\n") == []

    root = Path(application.__file__).resolve().parent
    bound = []
    for path in sorted(root.rglob("*.py")):
        parts = path.relative_to(root.parent).with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        bound += [(module, name) for name in _factory_names_bound_in(path.read_text(encoding="utf-8"))]
    # The scan finds the ones known today; it is not looking at nothing.
    assert {("app.llm", "get_llm_provider"), ("app.api.routes.quotes", "get_llm_provider")} <= set(bound)
    bound.append(("app.llm.factory", "get_llm_provider"))
    for module, name in bound:
        held = getattr(importlib.import_module(module), name)
        assert (held.__module__, held.__name__) == ("tests.conftest", "refused"), (
            f"{module}.{name} is still the real factory function: tests/conftest.py (no_real_provider) must replace it")
