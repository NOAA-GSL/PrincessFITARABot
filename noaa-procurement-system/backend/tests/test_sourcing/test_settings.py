"""SAM settings and the test isolation fixtures."""
from app.config import Settings
from app.sourcing import sam, suggest


def test_sam_api_key_defaults_to_none(monkeypatch):
    monkeypatch.delenv("SAM_API_KEY", raising=False)
    assert Settings(_env_file=None).SAM_API_KEY is None


def test_tests_never_get_a_real_sam_client():
    assert sam.get_client() is None


def test_tests_never_get_a_real_suggestion_provider():
    assert suggest.get_provider() is None
