"""Pydantic models for API requests and responses."""
from app.models.intake import (
    IntakeCreate,
    IntakeUpdate,
    IntakeResponse,
    IntakeData,
)
from app.models.quote import (
    QuoteUploadResponse,
    QuoteAnalysisRequest,
    QuoteAnalysisResponse,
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

__all__ = [
    # Intake
    "IntakeCreate",
    "IntakeUpdate",
    "IntakeResponse",
    "IntakeData",
    # Quote
    "QuoteUploadResponse",
    "QuoteAnalysisRequest",
    "QuoteAnalysisResponse",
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
]
