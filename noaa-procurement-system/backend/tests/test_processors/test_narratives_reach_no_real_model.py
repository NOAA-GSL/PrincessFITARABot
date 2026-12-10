"""No test reaches a real model, and a model call that stalls holds nothing up.

The developer's ``.env`` may configure a real provider. A test that puts no
fake in its place is given none (tests/conftest.py), whichever way the code
under test asks for one: the forms then carry their templated narratives, as
they do where no provider is configured. Nothing here leaves the machine: the
provider classes are stand-ins.
"""
import io
import threading
import time
from pathlib import Path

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
    """Only a call that was waited for the whole time ends the asking: any other error cost the form nothing."""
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
