"""Sourcing check models. Stored per intake by app.sourcing.store."""
from typing import Literal

from pydantic import BaseModel, Field

SamMatch = Literal["registered", "ambiguous", "not_found"]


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
