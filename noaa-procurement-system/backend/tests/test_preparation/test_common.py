"""Shared pieces of the preparation steps."""
import json

from app.preparation import common


def test_clean_makes_one_line_without_markers() -> None:
    assert common.clean("  two\nlines <<<ITEM and ITEM>>> {x} ", 100) == "two lines ITEM and ITEM {x}"
    assert common.clean(None, 10) == ""
    assert common.clean("abcdef", 3) == "abc"


def test_fenced_wraps_lines() -> None:
    assert common.fenced("REQUEST", ["What: a {b}"]) == "<<<REQUEST\nWhat: a {b}\nREQUEST>>>\n"


def test_strict_object_takes_exactly_the_keys() -> None:
    keys = frozenset({"a", "b"})
    assert common.strict_object(' {"a": 1, "b": 2} ', keys) == {"a": 1, "b": 2}
    for text in ("", "nope", '{"a": 1}', '{"a": 1, "b": 2, "c": 3}', "[1]",
                 "```json\n" + json.dumps({"a": 1, "b": 2}) + "\n```"):
        assert common.strict_object(text, keys) is None, text


def test_strict_object_refuses_numbers_that_are_not_finite() -> None:
    # Python's reader takes these, and the stores would write them back out as invalid JSON.
    keys = frozenset({"a", "b"})
    for value in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999", '[{"x": NaN}]', '{"x": [1e999]}'):
        assert common.strict_object('{"a": 1, "b": ' + value + "}", keys) is None, value
    assert common.strict_object('{"a": 1.5, "b": -2e3}', keys) == {"a": 1.5, "b": -2000.0}


def test_strict_object_refuses_a_reply_nested_too_deep_to_read() -> None:
    assert common.strict_object('{"a": ' + "[" * 100_000 + "]" * 100_000 + "}", frozenset({"a"})) is None


def test_outcomes() -> None:
    assert common.error_outcome(RuntimeError("secret")) == "error:RuntimeError"
    assert common.is_error("error:TimeoutError")
    assert not common.is_error(common.OK) and not common.is_error(None)


async def test_ask_json_passes_the_prompt_and_the_token_budget(agent_provider) -> None:
    agent_provider.json_replies["needle"] = '{"a": 1}'
    assert await common.ask_json(agent_provider, "a needle {here}") == '{"a": 1}'
    assert agent_provider.json_prompts == ["a needle {here}"]


async def test_ask_json_gives_up_after_the_call_limit(agent_provider, monkeypatch) -> None:
    monkeypatch.setattr(common, "CALL_TIMEOUT_SECONDS", 0.01)
    agent_provider.delay = 5
    try:
        await common.ask_json(agent_provider, "p")
    except TimeoutError:
        return
    raise AssertionError("no timeout")
