"""Pydantic models for API requests and responses."""
from app.models.intake import (
    IntakeCreate,
    IntakeUpdate,
    IntakeResponse,
    IntakeData,
    IntakeListResponse,
)
from app.models.quote import (
    QuoteUploadResponse,
    QuoteAnalysisRequest,
    QuoteAnalysisResponse,
    QuoteListResponse,
    ExtractedQuoteData,
    LineItem,
)
from app.models.package import (
    PackageGenerateRequest,
    PackageResponse,
    PackageListResponse,
    PackageStatus,
    GeneratedDocument,
)
from app.models.responses import (
    SuccessResponse,
    ErrorResponse,
    HealthResponse,
)
from app.models.defaults import (
    Defaults,
    OfficeDefaults,
    ContactDefaults,
    IaaAttachmentBDefaults,
)

__all__ = [
    # Intake
    "IntakeCreate",
    "IntakeUpdate",
    "IntakeResponse",
    "IntakeData",
    "IntakeListResponse",
    # Quote
    "QuoteUploadResponse",
    "QuoteAnalysisRequest",
    "QuoteAnalysisResponse",
    "QuoteListResponse",
    "ExtractedQuoteData",
    "LineItem",
    # Package
    "PackageGenerateRequest",
    "PackageResponse",
    "PackageListResponse",
    "PackageStatus",
    "GeneratedDocument",
    # Common
    "SuccessResponse",
    "ErrorResponse",
    "HealthResponse",
    # Defaults
    "Defaults",
    "OfficeDefaults",
    "ContactDefaults",
    "IaaAttachmentBDefaults",
]
