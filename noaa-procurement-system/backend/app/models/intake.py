"""Intake data models."""
from datetime import date
from typing import Optional, List
from pydantic import BaseModel, Field
from enum import Enum


class ContractType(str, Enum):
    FFP = "FFP"  # Firm Fixed Price
    CPFF = "CPFF"  # Cost Plus Fixed Fee
    TM = "TM"  # Time and Materials


class RequirementType(str, Enum):
    IT = "IT"
    SERVICES = "Services"
    SUPPLIES = "Supplies"


class IntakeCreate(BaseModel):
    """Request model for creating a new intake session."""
    requisition_number: str = Field(..., description="PR/Requisition number")
    procurement_name: str = Field(..., description="Name/title of the procurement")
    contract_type: ContractType = Field(default=ContractType.FFP)
    requirement_type: RequirementType = Field(default=RequirementType.IT)


class IntakeUpdate(BaseModel):
    """Request model for updating intake data."""
    procurement_name: Optional[str] = None
    contract_type: Optional[ContractType] = None
    requirement_type: Optional[RequirementType] = None

    # Contact information
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None
    office: Optional[str] = None
    field_delegate: Optional[str] = None

    # Wizard progress (1..4)
    current_step: Optional[int] = Field(default=None, ge=1, le=4)

    # Quote reference
    quote_file: Optional[str] = None
    quote_id: Optional[str] = None

    # Period of performance
    base_year_start: Optional[str] = None
    base_year_end: Optional[str] = None
    option_years: Optional[int] = Field(default=0, ge=0, le=4)
    # Some procurements (e.g. one-time hardware buys) have no period of
    # performance. When True, the start/end dates are not required and the
    # generated forms render the PoP fields as "N/A".
    no_period_of_performance: bool = False
    # NOAALink "type of requirement" categories — any of "Software",
    # "Hardware", "Services", "SMS". When empty, the form filler infers smart
    # defaults from the procurement data. A procurement may span several.
    noaalink_categories: Optional[List[str]] = None

    # Cost information
    estimated_value: Optional[str] = None
    delivery_schedule: Optional[str] = None

    # IT classification (drives Section 508 + FITARA routing)
    # Per FITARA policy, support/service contracts are treated as IT for FITARA
    # even when the user marks the purchase as non-IT for Section 508.
    is_it_purchase: Optional[bool] = None

    # Compliance
    section_508_applicable: Optional[bool] = None
    # When section_508_applicable is False, the user must indicate why:
    # "1" = component/internal replacement part with no user controls
    # "2" = no controls that fall under Section 508 technical standards
    section_508_not_applicable_reason: Optional[str] = None
    ict_item_name: Optional[str] = None
    system_name: Optional[str] = None
    faaps_number: Optional[str] = None
    itia_number: Optional[str] = None
    fisma_id: Optional[str] = None

    # Time constraint
    time_constraint: Optional[str] = None

    # Renewal/Sole source
    is_renewal: Optional[bool] = False
    is_sole_source: Optional[bool] = False
    sole_source_rationale_type: Optional[str] = None

    # Generated content
    purpose: Optional[str] = None
    background: Optional[str] = None
    technical_specifications: Optional[str] = None
    special_requirements: Optional[str] = None
    basis_of_estimate: Optional[str] = None
    sole_source_rationale: Optional[str] = None

    # FITARA-specific fields
    existing_itia_number: Optional[str] = None
    itia_expiration_date: Optional[str] = None
    itia_approved_limit: Optional[str] = None
    federal_acquisition_cert: Optional[str] = Field(default="FAC-COR-3")
    ecpic_business_case: Optional[str] = None
    non_it_description: Optional[str] = None
    it_description: Optional[str] = None
    mission_purpose: Optional[str] = None
    life_cycle_it_total: Optional[str] = None
    life_cycle_non_it_total: Optional[str] = Field(default="0")
    acquisition_strategy: Optional[str] = None
    requires_new_fisma: Optional[bool] = Field(default=False)
    it_cost_breakdown: Optional[str] = Field(default="100% IT")
    shared_service: Optional[str] = Field(default="Not offered.")
    fitara_comment: Optional[str] = None
    ird_number: Optional[str] = None


class IntakeData(IntakeUpdate):
    """Complete intake data model."""
    requisition_number: str
    procurement_name: str
    contract_type: ContractType = ContractType.FFP
    requirement_type: RequirementType = RequirementType.IT
    current_step: int = Field(default=1, ge=1, le=4)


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
    intakes: List[IntakeResponse]
    total: int
    page: int = 1
    per_page: int = 20
