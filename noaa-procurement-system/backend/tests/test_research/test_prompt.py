"""Tests for the per-line research prompt."""
from app.models.estimate import EstimateLine
from app.research.findings import ResearchContext
from app.research.prompt import build_prompt


def test_prompt_names_the_item_and_the_rules() -> None:
    line = EstimateLine(
        id="l1", description="Rack server 2U", part_number="RS-900",
        manufacturer="Acme Systems", quantity=4,
    )
    prompt = build_prompt(line, ResearchContext(vendor_name="Reseller Co"))
    assert "Rack server 2U" in prompt
    assert "RS-900" in prompt
    assert "Acme Systems" in prompt
    assert "Reseller Co" in prompt
    assert "GSA Advantage" in prompt
    assert "JSON array" in prompt
    assert "[]" in prompt
    # The quantity must not invite an extended price.
    assert "unit price" in prompt.lower()


def test_prompt_leaves_out_what_is_unknown() -> None:
    line = EstimateLine(id="l1", description="Patch cable")
    prompt = build_prompt(line, ResearchContext())
    assert "Part number" not in prompt
    assert "Manufacturer" not in prompt
    assert "quoting vendor" not in prompt.lower()


def test_braces_in_a_description_do_not_break_the_prompt() -> None:
    line = EstimateLine(id="l1", description="Cable {blue} 3m")
    assert "Cable {blue} 3m" in build_prompt(line, ResearchContext())
