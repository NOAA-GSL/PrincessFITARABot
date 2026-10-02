"""The search prompt for one estimate line."""
from app.models.estimate import EstimateLine
from app.research.findings import MAX_SOURCES, ResearchContext

_RULES = f"""\
You are doing market research for a US government Independent Government Cost
Estimate. Use web search to find current published unit prices for the item
below from independent sources.

Prefer, in this order:
1. GSA Advantage or another GSA schedule listing
2. the manufacturer's published list price
3. commercial catalogs (for example CDW, Connection, B&H, Newegg Business)

Rules:
- Report the price for ONE unit in US dollars, never an extended price.
- Only report a price you actually found on a page for this exact item, or its
  exact part number. If you are not sure it is the same item, leave it out.
- At most {MAX_SOURCES} sources, each from a different website.
- Do not invent prices or web addresses.

Reply with only a JSON array. Each element has these keys:
  "source_name": the site or catalog name
  "url": the page where the price is shown
  "unit_price": a number
  "source_type": one of "gsa_advantage", "manufacturer_list", "commercial_catalog", "other"
  "note": one short sentence on what the price covers
If you find no reliable price, reply with [].
"""


def build_prompt(line: EstimateLine, context: ResearchContext) -> str:
    """Prompt asking for independent published unit prices for ``line``."""
    item = [f"Description: {line.description}"]
    if line.part_number:
        item.append(f"Part number: {line.part_number}")
    if line.manufacturer:
        item.append(f"Manufacturer: {line.manufacturer}")
    # Concatenated, not formatted: descriptions can contain braces.
    prompt = _RULES + "\nItem:\n" + "\n".join(item) + "\n"
    if context.vendor_name:
        prompt += (
            f"\nThe quoting vendor is {context.vendor_name}. "
            "Never use that vendor or its website as a source.\n"
        )
    return prompt
