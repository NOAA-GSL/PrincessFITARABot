"""Deterministic service/supply suggestion. The frontend mirror in
frontend/src/lib/classify.ts is tested against the same table."""
import pytest

from app.classification import suggest_requirement_kind

TABLE = [
    # title, product_description, line descriptions, period_start, period_end, kind, reason
    ("Rack servers", None, [], None, None, "supply", "No service period or service terms found."),
    ("Adobe Acrobat license renewal", None, [], None, None, "service", "Found 'license' in the title."),
    ("Supportive seating", None, [], None, None, "supply", "No service period or service terms found."),
    ("Monitors", "Annual maintenance plan", [], None, None, "service", "Found 'maintenance' in the quote."),
    ("Monitors", None, ["Dell U2723QE", "3-year Pro Support"], None, None, "service", "Found 'support' in the quote."),
    ("Monitors", None, [], "06/01/2026", "05/31/2027", "service", "The quote gives a service period 06/01/2026 to 05/31/2027."),
    ("Monitors", None, [], "06/01/2026", None, "supply", "No service period or service terms found."),
    ("SaaS platform", None, [], None, None, "service", "Found 'saas' in the title."),
    ("Janitorial services", None, [], None, None, "service", "Found 'services' in the title."),
    ("", None, [], None, None, "supply", "No service period or service terms found."),
    ("Dell ProSupport Plus", None, [], None, None, "supply", "No service period or service terms found."),
    (None, None, [], None, None, "supply", "No service period or service terms found."),
]


@pytest.mark.parametrize("title,desc,lines,start,end,kind,reason", TABLE)
def test_suggestion_table(title, desc, lines, start, end, kind, reason) -> None:
    assert suggest_requirement_kind(title, desc, lines, start, end) == (kind, reason)


def test_title_is_checked_before_the_quote() -> None:
    kind, reason = suggest_requirement_kind("Hosting contract", "Rack server", ["maintenance"], None, None)
    assert (kind, reason) == ("service", "Found 'hosting' in the title.")
