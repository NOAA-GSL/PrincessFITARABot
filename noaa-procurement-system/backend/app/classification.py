"""Suggest whether a procurement is a service or a supply.

Deterministic fallback used when the quote extraction did not classify the
procurement, and at intake creation when only the title is known. Mirrored in
frontend/src/lib/classify.ts; keep the two in step. Word boundaries are ASCII so
results match the JavaScript mirror, whose word boundary is ASCII-only.
"""
import re
from collections.abc import Iterable

SERVICE_WORDS: tuple[str, ...] = (
    "license", "licence", "licenses", "subscription", "subscriptions", "support", "maintenance", "renewal",
    "labor", "labour", "hosting", "warranty", "training", "consulting",
    "services", "saas",
)

_WORD_PATTERNS = {w: re.compile(rf"\b{re.escape(w)}\b", re.IGNORECASE | re.ASCII) for w in SERVICE_WORDS}

NO_SIGNAL_REASON = "No service period or service terms found."


def _looks_like_date(value: str | None) -> bool:
    # A period value counts only if it holds a digit ("N/A" and "TBD" do not).
    # The TypeScript mirror does the same with /\d/.
    return bool(value) and any(ch in "0123456789" for ch in value)


def suggest_requirement_kind(
    title: str | None,
    product_description: str | None = None,
    line_item_descriptions: Iterable[str | None] = (),
    period_start: str | None = None,
    period_end: str | None = None,
) -> tuple[str, str]:
    """Return ``(kind, reason)`` with kind ``"service"`` or ``"supply"``.

    Rules, in order: both period dates present means service; a service word
    in the title, then the product description, then the line items means
    service; otherwise supply.
    """
    if _looks_like_date(period_start) and _looks_like_date(period_end):
        return "service", f"The quote gives a service period {period_start} to {period_end}."

    texts: list[tuple[str, str | None]] = [("title", title), ("quote", product_description)]
    texts.extend(("quote", d) for d in line_item_descriptions)
    for label, text in texts:
        if not text:
            continue
        for word in SERVICE_WORDS:
            if _WORD_PATTERNS[word].search(text):
                return "service", f"Found '{word}' in the {label}."
    return "supply", NO_SIGNAL_REASON
