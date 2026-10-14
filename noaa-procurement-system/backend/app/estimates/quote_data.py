"""Safe access to a stored quote's extracted data.

Quote IDs arrive in request bodies and in intake records that clients can
edit, so they are validated before being used in a file path.
"""
import json
import re
from pathlib import Path
from typing import Any

# Quote IDs are generated server-side (a short hex slice of a UUID). Anything
# with a path separator or dot cannot be one.
_QUOTE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def load_quote_extracted(output_dir: Path, quote_id: str | None) -> dict[str, Any] | None:
    """Return a quote's extracted data.

    Returns None when the ID is not a valid quote ID, the quote does not exist,
    it has not been analysed yet, or its file is unreadable.
    """
    if not isinstance(quote_id, str) or not _QUOTE_ID.fullmatch(quote_id):
        return None
    quote_file = Path(output_dir) / "quote-analysis" / f"{quote_id}.json"
    try:
        data = json.loads(quote_file.read_text())
    except (OSError, ValueError):
        # Missing, a directory, unreadable bytes or not JSON alike.
        return None
    extracted = data.get("extracted_data") if isinstance(data, dict) else None
    return extracted if isinstance(extracted, dict) else None
