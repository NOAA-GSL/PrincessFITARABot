"""Shared pytest fixtures."""
import asyncio
import re
import shutil
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm.base import SearchCitation, SearchResult, SearchSupport
from app.main import app


@pytest.fixture(autouse=True)
def manual_research_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run in manual research mode unless they ask for ``agent_mode``.

    Without this the mode would depend on whichever LLM provider the local
    ``.env`` happens to configure. Redirect lookups are switched off as well so
    no test reaches the network. SAM lookups and sourcing suggestions are off too.
    """
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "manual")
    monkeypatch.setattr("app.research.findings.resolve_redirect", lambda uri: None)
    # Sourcing: no SAM key and no LLM unless a test supplies fakes.
    monkeypatch.setattr("app.sourcing.sam.get_client", lambda: None)
    # ...and no expiry date for a SAM key, whatever the local ``.env`` says: a test sets its own.
    monkeypatch.setattr(get_settings(), "SAM_API_KEY_EXPIRES", None)
    monkeypatch.setattr("app.sourcing.suggest.get_provider", lambda: None)
    # Preparations: no real provider unless a test asks for ``preparing``.
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: None)


@pytest.fixture(autouse=True)
def no_real_provider(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """No test is given a real LLM provider, whatever the local ``.env`` configures.

    Every way the application asks for one ends here, as a provider that
    cannot start: the factory itself (which the form filler and the cached
    provider ask), and the name the quote analysis imported. A test that
    wants a provider puts a fake in place of the one it means, after this.
    The cached provider is forgotten before and after, so that no test is
    handed another's.
    """
    from app.llm import factory

    def refused(*args: object, **kwargs: object) -> None:
        raise factory.LLMProviderError("tests are given no real LLM provider: put a fake in its place")

    monkeypatch.setattr("app.llm.factory.get_llm_provider", refused)
    monkeypatch.setattr("app.llm.get_llm_provider", refused)
    monkeypatch.setattr("app.api.routes.quotes.get_llm_provider", refused)
    factory.get_cached_llm_provider.cache_clear()
    yield
    factory.get_cached_llm_provider.cache_clear()


@pytest.fixture(autouse=True)
def preparation_threads(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """Whatever a preparation left on its own worker threads has ended before the next test begins.

    Asks for ``monkeypatch`` so that it ends before the settings a test
    changed are put back: forms still being made end in the test's own
    temporary directory. A test that leaves forms held up lets them go itself.
    Ending them is how the application stops, after which no forms are
    begun: each test begins as the application does when it has started.
    """
    from app.preparation import runner

    runner.start()
    yield
    runner.shut_down()
    runner.start()


@pytest.fixture(autouse=True)
def single_user_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests start with the shared-deployment settings unset, whatever the environment says.

    The developer's shell or ``.env`` may set them (a real IDENTITY_HEADER makes
    every request without that header a 401). A test that wants sign-in or the
    service API on sets them itself, on the same settings object.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "IDENTITY_HEADER", None)
    monkeypatch.setattr(settings, "ADMIN_EMAILS", [])
    monkeypatch.setattr(settings, "SERVICE_API_TOKEN", None)
    monkeypatch.setattr(settings, "RETURN_URL_PREFIX", None)
    monkeypatch.setattr(settings, "SERVICE_REFERENCE_PREFIX", None)


@pytest.fixture
def example_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Point the defaults loader at a temporary copy of ``defaults.example.json``.

    For tests whose expectations depend on a defaults value: the developer's own
    ``defaults.json`` is neither read nor written. Yields the temporary ``defaults.json``.
    """
    from app import defaults as defaults_module

    src = Path(__file__).resolve().parents[3] / "defaults.example.json"
    repo = tmp_path / "defaults-repo"
    repo.mkdir()
    shutil.copy(src, repo / "defaults.example.json")
    shutil.copy(src, repo / "defaults.json")
    monkeypatch.setattr(defaults_module, "_repo_root", lambda: repo)
    defaults_module.invalidate_cache()
    yield repo / "defaults.json"
    defaults_module.invalidate_cache()


@pytest.fixture
def temp_output_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Override the OUTPUT_DIR and UPLOAD_DIR settings to temp dirs for the duration of one test."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    (output_dir / "sessions").mkdir()
    (output_dir / "packages").mkdir()
    (output_dir / "uploads").mkdir()
    (output_dir / "quote-analysis").mkdir()

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    settings = get_settings()
    monkeypatch.setattr(settings, "OUTPUT_DIR", str(output_dir))
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    yield output_dir
    shutil.rmtree(output_dir, ignore_errors=True)
    shutil.rmtree(upload_dir, ignore_errors=True)


@pytest.fixture
def client(temp_output_dir: Path) -> TestClient:
    """FastAPI TestClient that uses the temp output dir."""
    return TestClient(app)


class FakeSearchProvider:
    """Stands in for an LLM provider that can search.

    ``replies`` maps a piece of the prompt (a line's description is enough) to
    the reply for it. A reply that is an exception is raised.
    """
    supports_search = True

    def __init__(self) -> None:
        self.replies: dict[str, SearchResult | Exception] = {}
        self.prompts: list[str] = []
        # The HTTP limit each search was given, in step with prompts (None: the provider's own).
        self.http_timeouts: list[float | None] = []

    async def search(self, prompt: str, *, http_timeout_seconds: float | None = None) -> SearchResult:
        self.prompts.append(prompt)
        self.http_timeouts.append(http_timeout_seconds)
        for needle, reply in self.replies.items():
            if needle in prompt:
                if isinstance(reply, Exception):
                    raise reply
                return reply
        # As a search that ran and found nothing: the service reports its
        # query, which names the mandatory source it was asked to check.
        asked = re.search(r"^Mandatory source to check: ([^,\n]+),", prompt, re.MULTILINE)
        query = f"{asked.group(1)} price" if asked else "a search"
        return SearchResult(text="No reliable price found.", search_queries=[query])


def grounded_reply(*sources: tuple[str, str, float]) -> SearchResult:
    """A search reply with one price sentence per (site name, domain, unit price), each tied to its site."""
    sentences = [f"{name} lists it at ${price:.2f} per unit." for name, _, price in sources]
    return SearchResult(
        text="\n".join(sentences),
        citations=[SearchCitation(domain=domain) for _, domain, _ in sources],
        supports=[SearchSupport(text=s, citation_indices=[i]) for i, s in enumerate(sentences)],
    )


@pytest.fixture
def fake_provider() -> FakeSearchProvider:
    return FakeSearchProvider()


class FakeAgentProvider(FakeSearchProvider):
    """A provider that searches and answers JSON-only calls, for "Prepare this purchase".

    ``json_replies`` maps a piece of the prompt (a step's task line is enough)
    to the reply; a reply that is an exception is raised. A list of replies
    is given one per call, in order, and its last one repeats. A prompt
    nothing matches gets an empty reply, which every step treats as no answer.
    ``delay`` makes every JSON call wait that many seconds first.
    """
    provider_name = "fake"
    model_name = "fake-model"

    def __init__(self) -> None:
        super().__init__()
        self.json_replies: dict[str, str | Exception | list[str | Exception]] = {}
        self.json_prompts: list[str] = []
        # The token budget of each JSON call, in step with json_prompts.
        self.json_max_tokens: list[int] = []
        self._json_calls: dict[str, int] = {}
        self.delay: float = 0

    async def generate_json(self, prompt: str, max_tokens: int = 8000) -> str:
        self.json_prompts.append(prompt)
        self.json_max_tokens.append(max_tokens)
        if self.delay:
            await asyncio.sleep(self.delay)
        for needle, reply in self.json_replies.items():
            if needle in prompt:
                if isinstance(reply, list):
                    if not reply:
                        return ""
                    # The list itself is left as the test wrote it.
                    turn = self._json_calls.get(needle, 0)
                    self._json_calls[needle] = turn + 1
                    reply = reply[min(turn, len(reply) - 1)]
                if isinstance(reply, Exception):
                    raise reply
                return reply
        return ""

    def all_prompts(self) -> list[str]:
        """Every prompt this provider was given, JSON calls first, then searches."""
        return self.json_prompts + self.prompts


@pytest.fixture
def agent_provider() -> FakeAgentProvider:
    return FakeAgentProvider()


@pytest.fixture
def preparing(monkeypatch: pytest.MonkeyPatch, agent_provider: FakeAgentProvider) -> FakeAgentProvider:
    """Preparations run with the fake agent provider."""
    monkeypatch.setattr("app.preparation.runner.get_provider", lambda: agent_provider)
    return agent_provider


@pytest.fixture
def agent_mode(
    monkeypatch: pytest.MonkeyPatch, fake_provider: FakeSearchProvider
) -> FakeSearchProvider:
    """Run the test with agent research on, backed by the fake provider."""
    monkeypatch.setattr("app.research.mode.effective_research_mode", lambda: "agent")
    monkeypatch.setattr(
        "app.api.routes.estimates.get_cached_llm_provider", lambda: fake_provider
    )
    return fake_provider


@dataclass
class FillerSpy:
    """What the fake filler was asked to do, and how it should misbehave."""
    calls: list[str] = field(default_factory=list)
    skip: set[str] = field(default_factory=set)                              # methods that return None
    before: dict[str, Callable[[], None]] = field(default_factory=dict)      # run first; may raise
    intake_data: dict[str, Any] = field(default_factory=dict)


@pytest.fixture
def fake_filler(monkeypatch: pytest.MonkeyPatch) -> FillerSpy:
    """A form filler that writes a tiny file for every method it is asked for and
    records which ones were called. Only methods the real filler has exist."""
    from app.processors.form_filler import NOAAFormFiller as RealFiller

    spy = FillerSpy()

    class FakeFiller:
        def __init__(self, intake_data: dict[str, Any], output_dir: Path, **_: Any) -> None:
            self.output_dir = output_dir
            spy.intake_data = intake_data

        def __getattr__(self, name: str) -> Any:
            if not hasattr(RealFiller, name):
                raise AttributeError(name)

            def fill(*args: Any, **kwargs: Any):
                spy.calls.append(name)
                if name in spy.before:
                    spy.before[name]()
                if name in spy.skip:
                    return None
                path = self.output_dir / f"{name}.pdf"
                path.write_bytes(b"%PDF-1.4 fake")
                return path
            return fill

    monkeypatch.setattr("app.processors.form_filler.NOAAFormFiller", FakeFiller)
    return spy
