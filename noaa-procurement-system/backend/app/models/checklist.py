"""Requirements Package Checklist models.

The checklist is Darrin's eight-item Requirements Package Checklist. Which
items apply to an intake is decided by app.package_rules; these are the shapes
the API returns and the package record stores.
"""
from typing import Literal

from pydantic import BaseModel

from app.models.text import TextBody

ChecklistSource = Literal["generated", "external"]

# "will_generate" is the preview before generation; "generated"/"missing" are
# what generation turned it into. External items are "needed" until the person
# marks them "provided".
ChecklistStatus = Literal[
    "will_generate", "generated", "missing", "not_applicable", "needed", "provided"
]


class ProvidedMark(BaseModel):
    """A person's record that an outside item has been provided."""
    note: str | None = None
    provided_at: str


class ChecklistEntry(BaseModel):
    """One checklist item as it stands for an intake or a generated package."""
    key: str
    title: str
    source: ChecklistSource
    applies: bool
    reason: str | None = None
    status: ChecklistStatus
    document_name: str | None = None
    download_url: str | None = None
    note: str | None = None
    provided_at: str | None = None


class ChecklistPreviewResponse(BaseModel):
    """The checklist for an intake before its package is generated."""
    entries: list[ChecklistEntry]


class ChecklistProvidedRequest(TextBody):
    """A person marking an outside item provided, or clearing that mark."""
    provided: bool
    note: str | None = None
