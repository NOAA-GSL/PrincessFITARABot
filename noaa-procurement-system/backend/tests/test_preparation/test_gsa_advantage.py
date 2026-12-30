"""GSA Advantage as market research: looked for with every purchase, by the requestor, not by a web search.

What a whole preparation says of it is in test_runner.py.
"""
import pytest

from app.models.estimate import EstimateLine
from app.preparation import mandatory, reading, runner
from tests.conftest import FakeAgentProvider
from tests.test_preparation.test_runner import NOT_IT

RULE = mandatory.RULES_BY_KEY["gsa_advantage"]
SENTENCE = ("GSA Advantage was not checked: a web search does not see its listings. Look the item up at "
            "https://www.gsaadvantage.gov/ and, when it is listed, give its price and the web address of its listing "
            "as where the estimated cost is from.")
LINE = EstimateLine(id="l1", description="Thermal label printer", part_number="ZD421", manufacturer="Zebra")
OFFICE = reading.Reading(**{**{key: value for key, value in NOT_IT.items()}, "is_office_supplies": True})
NOT_OFFICE = reading.Reading(**NOT_IT)


def test_the_rule_is_market_research_and_is_never_searched_for() -> None:
    assert RULE.mandatory is False and RULE.sites == () and RULE.portal is None
    assert mandatory.not_searchable_sentence(RULE) == SENTENCE
    assert len(SENTENCE) <= runner.MAX_FLAG_TEXT
    # It is the last of the rules: the sources a purchase must be made from are said first.
    assert mandatory.RULES[-1] is RULE and all(rule.mandatory for rule in mandatory.RULES[:-1])


@pytest.mark.parametrize(("read", "applies"), [(NOT_OFFICE, True), (None, True), (OFFICE, False)],
                         ids=["not office supplies", "not read", "office supplies"])
def test_it_applies_to_every_purchase_but_office_supplies(read: reading.Reading | None, applies: bool) -> None:
    # For office supplies GSA OS4 is the check of GSA Advantage, and it is said once.
    assert (RULE in mandatory.applicable_rules(read)) is applies
    assert (mandatory.RULES_BY_KEY["gsa_os4"] in mandatory.applicable_rules(read)) is (read is OFFICE)


async def test_the_check_says_it_and_makes_no_search_of_it(agent_provider: FakeAgentProvider) -> None:
    agent_provider.replies[mandatory.MANDATORY_TASK] = mandatory.NOTHING_FOUND_REPLY
    result = await mandatory.check(agent_provider, NOT_OFFICE, [LINE])
    assert SENTENCE in result.sentences and SENTENCE in result.notes
    assert "gsa_advantage" not in result.answered and "gsa_advantage" not in result.unclear
    assert not [prompt for prompt in agent_provider.prompts if "GSA" in prompt]
