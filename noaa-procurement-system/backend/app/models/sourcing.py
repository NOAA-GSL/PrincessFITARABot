"""Sourcing check models. Stored per intake by app.sourcing.store."""
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.text import TextBody

SamMatch = Literal["registered", "ambiguous", "not_found"]
# What the lookup of a representation can also find: SAM holds more registrations than it sent
# ("more"), it gave no count of them to tell by ("uncounted"), it gave a count smaller than the
# number of entries it sent ("miscounted"), something it sent among them could not be read
# ("unread"), or two entries with one identifier do not say the same ("conflicting"). In none of
# them is one registration known to be the only one.
SamRepresentationMatch = Literal["registered", "ambiguous", "not_found", "more", "uncounted", "miscounted", "unread",
                                 "conflicting"]


class SamEntity(BaseModel):
    """One active SAM registration, as much as the checks need."""
    legal_name: str
    dba_name: str | None = None
    uei: str
    registration_status: str | None = None
    expiration_date: str | None = None
    # NAICS codes for which SAM marks the entity a small business. Whether it
    # is small for the intake is worked out on read, so a NAICS change needs
    # no new lookup.
    small_naics: list[str] = Field(default_factory=list)


class SamFinding(BaseModel):
    match: SamMatch
    # One for "registered", up to three for "ambiguous", none for "not_found".
    candidates: list[SamEntity] = Field(default_factory=list)


class SamRepresentation(SamEntity):
    """A registration with what it says for Section 889, as "Prepare this purchase" reads it.

    The answers are the entity's own, given in its registration to FAR
    52.204-26: whether it provides covered telecommunications equipment or
    services, and whether it uses them. Each is None when SAM gave no
    answer that could be read. ``excluded`` is SAM's exclusion flag, None
    when that could not be read. ``website`` is the web address the
    entity gave for itself (coreData.entityInformation.entityURL), as SAM
    holds it: text that whoever registered typed, never shown as it stands
    and never read as an address before it has been put through
    app.preparation.vendor.typed_site; None when SAM gave no text for it.
    Never stored with the sourcing checks.
    """
    provides_covered_telecom: bool | None = None
    uses_covered_telecom: bool | None = None
    excluded: bool | None = None
    website: str | None = None


class SamRepresentationFinding(BaseModel):
    """As SamFinding, for a lookup that asked for the representations too.

    "registered" is given only when SAM's own count says that everything it
    holds under the name was sent, and all of it could be read. There are
    no candidates for "more", "uncounted", "miscounted", "unread" and
    "conflicting".
    """
    match: SamRepresentationMatch
    candidates: list[SamRepresentation] = Field(default_factory=list)


CheckKey = Literal["sam_manufacturer", "sam_vendor"]
CheckStatus = Literal["idle", "running", "done", "failed", "skipped"]
DecisionKind = Literal["sam_pick", "noted"]

# A check still "running" this long after its run last touched it belongs to a
# run that died (a restarted replica). It may be started again.
STALE_SECONDS = 300


class Decision(BaseModel):
    """What the person decided about a finding. Dropped with the finding."""
    kind: DecisionKind
    # For sam_pick: the chosen registration, or None for "none of these".
    uei: str | None = None
    comment: str | None = None
    decided_at: str


class CheckResult(BaseModel):
    status: CheckStatus = "idle"
    run_id: str | None = None
    started_at: str | None = None
    checked_at: str | None = None
    # Why a check failed or was skipped, as a sentence.
    note: str | None = None
    sam: SamFinding | None = None
    decision: Decision | None = None

    def is_stale(self) -> bool:
        if self.status != "running":
            return False
        if not self.started_at:
            # A running check we cannot time may be started again.
            return True
        try:
            started = datetime.fromisoformat(self.started_at)
        except ValueError:
            # A running check we cannot time may be started again.
            return True
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        return (datetime.now(UTC) - started).total_seconds() > STALE_SECONDS


class SourcingEntry(BaseModel):
    """What is checked for one estimate line, or for a service's quoting vendor."""
    id: str
    subject: Literal["line", "vendor"]
    line_id: str | None = None
    vendor_name: str | None = None
    # [description, part number, manufacturer] for a line; [vendor, "", ""]
    # for a vendor. Results belong to this item: when it changes they reset.
    item: list[str]
    checks: dict[CheckKey, CheckResult] = Field(default_factory=dict)


class Sourcing(BaseModel):
    intake_id: str
    entries: list[SourcingEntry] = Field(default_factory=list)
    created_at: str
    updated_at: str
    # Counted under the store's lock; clients order responses by it.
    revision: int = 0


class SourcingResponse(Sourcing):
    warnings: list[str] = Field(default_factory=list)
    sam_configured: bool = False
    suggestion_pending: bool = False
    intake_updated_at: str | None = None


class SourcingRunRequest(TextBody):
    entry_ids: list[str] | None = None
    force: bool = False


class DecisionRequest(TextBody):
    kind: DecisionKind
    uei: str | None = None
    comment: str | None = None
