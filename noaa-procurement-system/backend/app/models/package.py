"""Package data models."""
from typing import Optional, List
from pydantic import BaseModel, Field
from enum import Enum


class PackageStatus(str, Enum):
    PENDING = "pending"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"
    VALIDATED = "validated"


class GeneratedDocument(BaseModel):
    """Information about a generated document."""
    name: str
    filename: str
    file_type: str  # xlsx, docx, pdf, md
    file_size: int
    download_url: str
    generated_at: str


class PackageGenerateRequest(BaseModel):
    """Request to generate a procurement package."""
    intake_id: str = Field(..., description="Intake session ID")
    include_sole_source: bool = Field(default=True, description="Include Brand/Sole Source form")
    convert_to_pdf: bool = Field(default=True, description="Convert Word docs to PDF")


class PackageResponse(BaseModel):
    """Response for a single package."""
    id: str = Field(..., description="Package ID")
    intake_id: str
    requisition_number: str
    procurement_name: str
    status: PackageStatus
    documents: List[GeneratedDocument] = Field(default_factory=list)
    validation_passed: Optional[bool] = None
    validation_issues: List[str] = Field(default_factory=list)
    validation_warnings: List[str] = Field(default_factory=list)
    created_at: str
    completed_at: Optional[str] = None
    download_url: Optional[str] = None  # ZIP download URL
    # Summary fields populated by the list endpoint from the linked intake's quote
    vendor_name: Optional[str] = None
    total_amount: Optional[float] = None


class PackageListResponse(BaseModel):
    """Response for listing packages."""
    packages: List[PackageResponse]
    total: int
    page: int = 1
    per_page: int = 20
