"""Intake data models."""
import re
from enum import Enum
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, field_validator

from app.models.checklist import ProvidedMark
from app.models.text import TextBody


class ContractType(str, Enum):
    FFP = "FFP"  # Firm Fixed Price
    CPFF = "CPFF"  # Cost Plus Fixed Fee
    TM = "TM"  # Time and Materials


# Service or supply. A service has a period of performance; a supply has a
# delivery date. IT-or-not is the separate ``is_it_purchase`` flag.
RequirementKind = Literal["service", "supply"]


# What the package is priced from. "vendor_quote" is a deliberate, labelled
# opt-out of the independent estimate, honoured only where price research is
# manual (see app.estimates.basis).
IntakePriceBasis = Literal["independent_estimate", "vendor_quote"]


PSC_PATTERN = re.compile(r"^[A-Z0-9]{4}$")
NAICS_PATTERN = re.compile(r"^[0-9]{6}$")
MAX_SALIENT = 10
MAX_SALIENT_LENGTH = 200
# Fields an update may clear with an explicit null. Every other field treats
# null as "leave it as it is".
CLEARABLE_FIELDS = ("psc_code", "naics_code", "salient_characteristics")


def normalize_psc(value: object) -> str | None:
    """A PSC code upper-cased, or None for blank. Raises ValueError when malformed."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or not PSC_PATTERN.match(value.strip().upper()):
        raise ValueError("A PSC code is 4 letters or digits, for example 7110 or D302.")
    return value.strip().upper()


def normalize_naics(value: object) -> str | None:
    """A NAICS code, or None for blank. Raises ValueError when malformed."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or not NAICS_PATTERN.match(value.strip()):
        raise ValueError("A NAICS code is 6 digits, for example 334111.")
    return value.strip()


def normalize_salient(value: object) -> list[str] | None:
    """Trimmed, non-blank characteristics, or None. Raises ValueError when too many or too long."""
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("Salient characteristics are a list of short statements.")  # noqa: TRY004 - pydantic only turns ValueError into a 422
    items = [v.strip() for v in value if isinstance(v, str) and v.strip()]
    if len(items) > MAX_SALIENT:
        raise ValueError(f"At most {MAX_SALIENT} salient characteristics.")
    if any(len(v) > MAX_SALIENT_LENGTH for v in items):
        raise ValueError(f"Each salient characteristic is at most {MAX_SALIENT_LENGTH} characters.")
    return items or None


class IntakeCreate(TextBody):
    """Request model for creating a new intake session."""
    requisition_number: str = Field(..., description="PR/Requisition number")
    procurement_name: str = Field(..., description="Name/title of the procurement")
    contract_type: ContractType = Field(default=ContractType.FFP)
    # Omitted means "suggest one from the title" (app.classification).
    requirement_kind: RequirementKind | None = None


class IntakeUpdate(TextBody):
    """Request model for updating intake data."""
    procurement_name: str | None = None
    contract_type: ContractType | None = None
    requirement_kind: RequirementKind | None = None
    # Why the kind was suggested. None means the person chose it. An update
    # that carries requirement_kind replaces the reason with whatever the same
    # update carries (see update_intake).
    requirement_kind_reason: str | None = None

    # Contact information
    contact_name: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    office: str | None = None
    field_delegate: str | None = None

    # Wizard progress (1..5): Intake, Items, Estimate, Compliance, Generate
    current_step: int | None = Field(default=None, ge=1, le=5)

    # Quote reference
    quote_file: str | None = None
    quote_id: str | None = None

    # Period of performance
    base_year_start: str | None = None
    base_year_end: str | None = None
    option_years: int | None = Field(default=0, ge=0, le=4)
    # Some procurements (e.g. one-time hardware buys) have no period of
    # performance. When True, the start/end dates are not required and the
    # generated forms render the PoP fields as "N/A".
    no_period_of_performance: bool = False
    # NOAALink "type of requirement" categories — any of "Software",
    # "Hardware", "Services", "SMS". When empty, the form filler infers smart
    # defaults from the procurement data. A procurement may span several.
    noaalink_categories: list[str] | None = None

    # Cost information. When the intake has an estimate, estimated_value is
    # derived from it on every read (or from the quote total while opted out) and
    # any stored value is ignored.
    estimated_value: str | None = None
    price_basis: IntakePriceBasis | None = None
    delivery_schedule: str | None = None

    # IT classification (drives Section 508 + FITARA routing)
    # Per FITARA policy, support/service contracts are treated as IT for FITARA
    # even when the user marks the purchase as non-IT for Section 508.
    is_it_purchase: bool | None = None

    # Outside checklist items the person has marked provided, by item key
    # (see app.package_rules). Managed by PATCH /intake/{id}/checklist/{key}.
    checklist_provided: dict[str, ProvidedMark] | None = None

    # Sourcing (FAR Part 8). Each code has a reason: why it was suggested, or
    # None once the person set it (same rule as requirement_kind_reason).
    psc_code: str | None = None
    psc_code_reason: str | None = None
    naics_code: str | None = None
    naics_code_reason: str | None = None
    salient_characteristics: list[str] | None = None
    salient_characteristics_reason: str | None = None
    # FAR 8.002 steps only a person can do.
    checked_agency_inventory: bool | None = None
    checked_excess_property: bool | None = None

    @field_validator("psc_code", mode="before")
    @classmethod
    def _psc(cls, value: object) -> str | None:
        return normalize_psc(value)

    @field_validator("naics_code", mode="before")
    @classmethod
    def _naics(cls, value: object) -> str | None:
        return normalize_naics(value)

    @field_validator("salient_characteristics", mode="before")
    @classmethod
    def _salient(cls, value: object) -> list[str] | None:
        return normalize_salient(value)

    # Compliance
    section_508_applicable: bool | None = None
    # When section_508_applicable is False, the user must indicate why:
    # "1" = component/internal replacement part with no user controls
    # "2" = no controls that fall under Section 508 technical standards
    section_508_not_applicable_reason: str | None = None
    ict_item_name: str | None = None
    system_name: str | None = None
    faaps_number: str | None = None
    itia_number: str | None = None
    fisma_id: str | None = None

    # Time constraint
    time_constraint: str | None = None

    # Renewal/Sole source
    is_renewal: bool | None = False
    is_sole_source: bool | None = False
    sole_source_rationale_type: str | None = None

    # Generated content
    purpose: str | None = None
    background: str | None = None
    technical_specifications: str | None = None
    special_requirements: str | None = None
    basis_of_estimate: str | None = None
    sole_source_rationale: str | None = None

    # FITARA-specific fields
    existing_itia_number: str | None = None
    itia_expiration_date: str | None = None
    itia_approved_limit: str | None = None
    federal_acquisition_cert: str | None = Field(default="FAC-COR-3")
    ecpic_business_case: str | None = None
    non_it_description: str | None = None
    it_description: str | None = None
    mission_purpose: str | None = None
    life_cycle_it_total: str | None = None
    life_cycle_non_it_total: str | None = Field(default="0")
    acquisition_strategy: str | None = None
    requires_new_fisma: bool | None = Field(default=False)
    it_cost_breakdown: str | None = Field(default="100% IT")
    shared_service: str | None = Field(default="Not offered.")
    fitara_comment: str | None = None
    ird_number: str | None = None


class IntakeData(IntakeUpdate):
    """Complete intake data model."""
    # Built from stored records too, some of them older than the rule for a body's text.
    refuse_unstorable_text: ClassVar[bool] = False
    requisition_number: str
    procurement_name: str
    contract_type: ContractType = ContractType.FFP
    requirement_kind: RequirementKind = "supply"
    checklist_provided: dict[str, ProvidedMark] = Field(default_factory=dict)
    current_step: int = Field(default=1, ge=1, le=5)
    price_basis: IntakePriceBasis = "independent_estimate"
    checked_agency_inventory: bool = False
    checked_excess_property: bool = False
    # Set by the server only (never through PUT /intake/{id}, which takes IntakeUpdate).
    owner_email: str | None = None                                   # who may see it, when sign-in is on
    purchase_path: Literal["micropurchase", "over_micropurchase"] | None = None   # set by the workflow app
    return_url: str | None = None                                    # "Back to my request"
    source: str | None = None                                        # "service" when the workflow app made it


class IntakeResponse(BaseModel):
    """Response model for intake operations."""
    id: str = Field(..., description="Intake session ID")
    requisition_number: str
    procurement_name: str
    status: str = Field(default="draft", description="Status: draft, complete, generated")
    data: IntakeData
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class IntakeListResponse(BaseModel):
    """Response model for listing intakes."""
    intakes: list[IntakeResponse]
    total: int
    page: int = 1
    per_page: int = 20
