"""Suggesting PSC, NAICS and salient characteristics."""
import json

from app.llm.factory import LLMProviderError
from app.models.intake import IntakeData, normalize_naics, normalize_psc, normalize_salient
from app.sourcing import suggest

REPLY = json.dumps({
    "psc_code": "7025", "psc_reason": "UPS units are ADP input/output equipment.",
    "naics_code": "335999", "naics_reason": "Power conversion equipment manufacturing.",
    "salient_characteristics": ["1500 VA capacity", "Rack mountable 2U", "Pure sine wave output"],
    "salient_reason": "From the quote's line items.",
})


class FakeProvider:
    def __init__(self, reply=REPLY):
        self.reply = reply
        self.calls = []
        self.max_tokens = []

    async def generate_content(self, template, context, max_tokens=1000):
        self.calls.append(template.format(**context))
        self.max_tokens.append(max_tokens)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


# The autouse fixture in conftest replaces suggest.get_provider, so keep the real function to test it.
real_get_provider = suggest.get_provider

INTAKE = {"procurement_name": "UPS for the server room", "requirement_kind": "supply"}
LINES = [{"description": "Smart-UPS 1500 {rack}", "part_number": "SMT1500RM2U", "manufacturer": "APC"}]


def test_prompt_fences_quote_text_as_data():
    prompt = suggest.build_prompt(INTAKE, "Uninterruptible power", LINES)
    assert "<<<ITEMS" in prompt and "ITEMS>>>" in prompt
    assert "Smart-UPS 1500 {rack}" in prompt and "UPS for the server room" in prompt


def test_parse_reply_keeps_valid_values():
    s = suggest.parse_reply("```json\n" + REPLY + "\n```")
    assert (s.psc_code, s.naics_code) == ("7025", "335999")
    assert s.salient_characteristics == ["1500 VA capacity", "Rack mountable 2U", "Pure sine wave output"]
    assert s.psc_reason.startswith("UPS units")


def test_parse_reply_drops_malformed_codes_and_extra_characteristics():
    s = suggest.parse_reply(json.dumps({
        "psc_code": "70255", "naics_code": "33A999",
        "salient_characteristics": [f"c{i}" for i in range(9)] + ["", 5],
    }))
    assert s.psc_code is None and s.naics_code is None
    assert s.salient_characteristics == [f"c{i}" for i in range(6)]


def test_parse_reply_of_garbage_is_empty():
    s = suggest.parse_reply("I cannot help with that")
    assert s.psc_code is None and s.naics_code is None and s.salient_characteristics is None


async def test_suggest_calls_the_provider():
    provider = FakeProvider()
    s = await suggest.suggest(provider, INTAKE, "desc", LINES)
    assert s.naics_code == "335999" and len(provider.calls) == 1


async def test_suggest_failure_is_none():
    assert await suggest.suggest(FakeProvider(RuntimeError("down")), INTAKE, None, LINES) is None


def test_apply_fills_empty_and_suggested_fields_only():
    s = suggest.parse_reply(REPLY)
    data = {"psc_code": "7110", "psc_code_reason": None,            # the person's: kept
            "naics_code": "334111", "naics_code_reason": "Earlier.",  # suggested: replaced
            "salient_characteristics": None}                         # empty: filled
    assert suggest.apply_suggestion(data, s) is True
    assert data["psc_code"] == "7110" and data["psc_code_reason"] is None
    assert data["naics_code"] == "335999" and data["naics_code_reason"].startswith("Power")
    assert data["salient_characteristics"][0] == "1500 VA capacity"
    assert data["salient_characteristics_reason"] == "From the quote's line items."


def test_apply_never_writes_an_empty_suggestion():
    data = {"psc_code": "7025", "psc_code_reason": "Earlier."}
    assert suggest.apply_suggestion(data, suggest.parse_reply("{}")) is False
    assert data["psc_code"] == "7025"


def test_a_missing_reason_gets_a_default():
    s = suggest.parse_reply(json.dumps({"psc_code": "7025"}))
    data = {}
    suggest.apply_suggestion(data, s)
    assert data["psc_code_reason"] == suggest.DEFAULT_REASON


def test_parse_reply_handles_fence_variants():
    for wrapped in ("```JSON\n" + REPLY + "\n```", "\n  ```json\n" + REPLY + "\n```\n", "Here:\n```\n" + REPLY + "\n```"):
        assert suggest.parse_reply(wrapped).psc_code == "7025"


def test_parse_reply_keeps_salient_within_intake_rules():
    s = suggest.parse_reply(json.dumps({"salient_characteristics": ["  " + "x" * 500 + "  ", "ok"]}))
    assert all(len(v) <= 200 for v in s.salient_characteristics)


def test_applied_values_pass_intake_validation():
    s = suggest.parse_reply(json.dumps({
        "psc_code": " d302 ", "naics_code": "335999",
        "salient_characteristics": ["y" * 400] * 9,
    }))
    data = {}
    suggest.apply_suggestion(data, s)
    assert normalize_psc(data["psc_code"]) == data["psc_code"] == "D302"
    assert normalize_naics(data["naics_code"]) == data["naics_code"]
    assert normalize_salient(data["salient_characteristics"]) == data["salient_characteristics"]
    fields = IntakeData.model_fields
    keep = {k: v for k, v in data.items() if k in fields}
    assert keep.keys() == data.keys()


def test_parse_reply_accepts_integer_codes_but_not_bools():
    s = suggest.parse_reply('{"psc_code": 7025, "naics_code": 335999}')
    assert (s.psc_code, s.naics_code) == ("7025", "335999")
    s = suggest.parse_reply('{"psc_code": true, "naics_code": false}')
    assert s.psc_code is None and s.naics_code is None


def test_parse_reply_finds_json_inside_prose():
    s = suggest.parse_reply('Sure! {"psc_code":"7025"} Hope that helps.')
    assert s.psc_code == "7025"
    assert suggest.parse_reply("{ not json }").psc_code is None


async def test_suggest_failure_logs_only_the_error_type(caplog):
    await suggest.suggest(FakeProvider(RuntimeError("echoed Smart-UPS quote")), INTAKE, None, LINES)
    assert "RuntimeError" in caplog.text and "Smart-UPS" not in caplog.text


async def test_suggest_uses_the_large_token_budget():
    provider = FakeProvider()
    await suggest.suggest(provider, INTAKE, None, LINES)
    assert provider.max_tokens == [suggest.SUGGESTION_MAX_TOKENS] and suggest.SUGGESTION_MAX_TOKENS >= 8000


async def test_unreadable_reply_logs_its_length_only(caplog):
    reply = '```json\n{\n  "psc_code": "6130", "psc_reason": "Smart-UPS is an'
    s = await suggest.suggest(FakeProvider(reply), INTAKE, None, LINES)
    assert s.psc_code is None
    assert f"({len(reply)} characters)" in caplog.text and "Smart-UPS" not in caplog.text


async def test_readable_or_empty_reply_logs_no_warning(caplog):
    await suggest.suggest(FakeProvider(), INTAKE, None, LINES)
    await suggest.suggest(FakeProvider(""), INTAKE, None, LINES)
    assert "could not be read" not in caplog.text


async def test_a_slow_call_times_out_and_logs_only_the_error_type(monkeypatch, caplog):
    import asyncio

    class Slow(FakeProvider):
        async def generate_content(self, template, context, max_tokens=1000):
            await asyncio.sleep(5)
            return REPLY

    monkeypatch.setattr(suggest, "SUGGESTION_CALL_TIMEOUT_SECONDS", 0.01)
    assert await suggest.suggest(Slow(), INTAKE, None, LINES) is None
    assert "TimeoutError" in caplog.text and "Smart-UPS" not in caplog.text


def test_the_call_times_out_before_the_pending_marker_expires():
    from app.sourcing import service

    assert 0 < suggest.SUGGESTION_CALL_TIMEOUT_SECONDS < service.SUGGESTION_TIMEOUT_SECONDS


def test_a_provider_that_cannot_start_is_logged_by_the_type_of_its_error(monkeypatch, caplog):
    def cannot_start():
        raise LLMProviderError("Failed to initialize gemini for project secret-project-zqxj")

    monkeypatch.setattr(suggest, "get_cached_llm_provider", cannot_start)
    assert real_get_provider() is None
    assert "LLM provider unavailable, no sourcing suggestions (LLMProviderError)" in caplog.text
    assert "zqxj" not in caplog.text
