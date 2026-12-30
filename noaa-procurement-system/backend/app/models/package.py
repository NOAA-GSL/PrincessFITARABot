"""Package data models."""
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from app.models.checklist import ChecklistEntry
from app.models.text import TextBody

# What a package's documents were priced from. "partly_vendor_quote": some
# lines took the quote's price because research found no independent one.
PackagePriceBasis = Literal["independent_estimate", "vendor_quote", "partly_vendor_quote"]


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


class PackageGenerateRequest(TextBody):
    """Request to generate a procurement package."""
    intake_id: str = Field(..., description="Intake session ID")
    convert_to_pdf: bool = Field(default=True, description="Convert Word docs to PDF")


class PackageResponse(BaseModel):
    """Response for a single package."""
    id: str = Field(..., description="Package ID")
    intake_id: str
    requisition_number: str
    procurement_name: str
    status: PackageStatus
    documents: list[GeneratedDocument] = Field(default_factory=list)
    validation_passed: bool | None = None
    validation_issues: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)
    created_at: str
    completed_at: str | None = None
    download_url: str | None = None  # ZIP download URL
    # Summary fields populated by the list endpoint from the linked intake's quote
    vendor_name: str | None = None
    total_amount: float | None = None
    # What the documents were priced from. Packages generated before the
    # estimate opt-out existed have none recorded.
    price_basis: PackagePriceBasis | None = None
    # Requirements Package Checklist as it stood at generation, with the
    # intake's ticks for outside items merged on read. Packages generated
    # before the checklist existed have none.
    checklist: list[ChecklistEntry] | None = None
    # True when the package was generated again and that did not work: what is
    # shown is the earlier package, kept as it was. Cleared by the next
    # generation that succeeds.
    last_attempt_failed: bool = False
    last_attempt_at: str | None = None
    # True while a package that is ready is being generated again: what is
    # shown is still the earlier package, until the new one takes its place.
    regenerating: bool = False


class PackageListResponse(BaseModel):
    """Response for listing packages."""
    packages: list[PackageResponse]
    total: int
    page: int = 1
    per_page: int = 20
