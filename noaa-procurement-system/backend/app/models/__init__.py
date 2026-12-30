"""Pydantic models for API requests and responses."""
from app.models.checklist import (
    ChecklistEntry,
    ChecklistPreviewResponse,
    ChecklistProvidedRequest,
    ProvidedMark,
)
from app.models.defaults import (
    ContactDefaults,
    Defaults,
    IaaAttachmentBDefaults,
    OfficeDefaults,
)
from app.models.intake import (
    IntakeCreate,
    IntakeData,
    IntakeListResponse,
    IntakeResponse,
    IntakeUpdate,
)
from app.models.package import (
    GeneratedDocument,
    PackageGenerateRequest,
    PackageListResponse,
    PackageResponse,
    PackageStatus,
)
from app.models.quote import (
    ExtractedQuoteBody,
    ExtractedQuoteData,
    LineItem,
    QuoteAnalysisRequest,
    QuoteAnalysisResponse,
    QuoteListResponse,
    QuoteUploadResponse,
)
from app.models.responses import (
    ErrorResponse,
    HealthResponse,
    SuccessResponse,
)

__all__ = [
    # Checklist
    "ChecklistEntry",
    "ChecklistPreviewResponse",
    "ChecklistProvidedRequest",
    "ContactDefaults",
    # Defaults
    "Defaults",
    "ErrorResponse",
    "ExtractedQuoteBody",
    "ExtractedQuoteData",
    "GeneratedDocument",
    "HealthResponse",
    "IaaAttachmentBDefaults",
    # Intake
    "IntakeCreate",
    "IntakeData",
    "IntakeListResponse",
    "IntakeResponse",
    "IntakeUpdate",
    "LineItem",
    "OfficeDefaults",
    # Package
    "PackageGenerateRequest",
    "PackageListResponse",
    "PackageResponse",
    "PackageStatus",
    "ProvidedMark",
    "QuoteAnalysisRequest",
    "QuoteAnalysisResponse",
    "QuoteListResponse",
    # Quote
    "QuoteUploadResponse",
    # Common
    "SuccessResponse",
]
