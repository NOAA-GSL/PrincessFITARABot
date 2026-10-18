"""SAM.gov Entity API client."""
from app.config import get_settings


def get_client():
    """The SAM client, or None when no API key is configured."""
    key = get_settings().SAM_API_KEY
    if not key:
        return None  # noqa: RET501 (stub; Task 4 adds a real return)
    raise NotImplementedError("Task 4")
