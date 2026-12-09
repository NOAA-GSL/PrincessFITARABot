"""Pydantic models for defaults.json."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.text import TextBody

_PHONE_RE = re.compile(r"^\d{3}-\d{3}-\d{4}$")
YesNo = Literal["Yes", "No"]
SolicitationProcedures = Literal["SIMPLIFIED ACQUISITION", "FAR PART 12", "FAR PART 15"]


class OfficeDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., min_length=1)
    abbreviation: str = Field(default="")
    line_office: str = Field(..., min_length=1)
    fisma_id: str = Field(..., min_length=1)


class ContactDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., min_length=1)
    title: str = Field(default="")
    phone: str
    email: EmailStr

    @field_validator("phone")
    @classmethod
    def _phone_format(cls, v: str) -> str:
        if not _PHONE_RE.match(v):
            raise ValueError("phone must be XXX-XXX-XXXX")
        return v


class IaaAttachmentBDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    poc_name: str = Field(..., min_length=1)
    poc_email: EmailStr
    ppa_title: str = Field(..., min_length=1)
    fy25_carryover: YesNo
    bil_ira_funds: YesNo
    solicitation_procedures: SolicitationProcedures
    protech_nmits: YesNo
    statutory_requirement: str = Field(..., min_length=1)
    maintain_improve_operations: str = Field(..., min_length=1)


class ItiaDefaults(BaseModel):
    model_config = ConfigDict(extra="ignore")
    default_number: str = Field(..., min_length=1)
    threshold_usd: int = Field(..., ge=0)


class Defaults(TextBody):
    """Editable subset of defaults.json. Unknown top-level keys (e.g. `deployment`)
    are preserved by the writer in the route layer — they are not part of this model."""
    model_config = ConfigDict(extra="ignore")
    office: OfficeDefaults
    contacts: dict[str, ContactDefaults]
    iaa_attachment_b: IaaAttachmentBDefaults
    itia: ItiaDefaults

    @field_validator("contacts")
    @classmethod
    def _required_contact_keys(cls, v: dict[str, ContactDefaults]) -> dict[str, ContactDefaults]:
        required = {"task_manager", "requisitioner", "other_poc", "isso", "itso"}
        missing = required - set(v.keys())
        if missing:
            raise ValueError(f"contacts is missing required keys: {sorted(missing)}")
        return v
