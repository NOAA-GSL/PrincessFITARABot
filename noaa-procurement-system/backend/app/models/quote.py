"""Quote data models."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.models.text import TextBody


class LineItem(BaseModel):
    """Individual line item from a quote."""
    description: str
    quantity: int = 1
    unit_price: float
    total: float
    part_number: str | None = None
    # Who makes the item, when the quote says (a brand or manufacturer
    # column, or the start of the description). Used for the SAM check.
    manufacturer: str | None = None

    @field_validator("manufacturer", mode="before")
    @classmethod
    def _normalize_manufacturer(cls, value: object) -> str | None:
        # From a model reply: anything but a non-blank string is dropped.
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None


class ExtractedQuoteData(BaseModel):
    """Data extracted from a vendor quote."""
    quote_number: str | None = None
    vendor_name: str | None = None
    product_name: str | None = None
    product_description: str | None = None
    quote_date: str | None = None
    valid_until: str | None = None
    total_amount: float | None = None
    currency: str = "USD"
    line_items: list[LineItem] = Field(default_factory=list)
    period_start: str | None = None
    period_end: str | None = None
    # The model's own service-or-supply call and a one-sentence reason. Used
    # as the first suggestion for the intake's requirement_kind.
    requirement_kind: Literal["service", "supply"] | None = None
    requirement_kind_reason: str | None = None
    terms_and_conditions: str | None = None
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    raw_text: str | None = None

    @field_validator("requirement_kind", mode="before")
    @classmethod
    def _normalize_requirement_kind(cls, value: object) -> str | None:
        # The value comes from a model reply. Anything that is not exactly one
        # of the two kinds becomes None rather than failing the whole analysis.
        if isinstance(value, str) and value.strip().lower() in ("service", "supply"):
            return value.strip().lower()
        return None

    @field_validator("requirement_kind_reason", mode="before")
    @classmethod
    def _normalize_requirement_kind_reason(cls, value: object) -> str | None:
        # Same protection as above: a non-string reason is dropped, not raised.
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None


class ExtractedQuoteBody(ExtractedQuoteData, TextBody):
    """Extracted data as a person sends it after editing (PUT /quotes/{id})."""


class QuoteUploadResponse(BaseModel):
    """Response after uploading a quote file."""
    id: str = Field(..., description="Quote ID for reference")
    filename: str
    file_size: int
    mime_type: str
    upload_path: str
    status: str = Field(default="uploaded", description="Status: uploaded, analyzing, analyzed, error")


class QuoteAnalysisRequest(TextBody):
    """Request to analyze a quote."""
    quote_id: str
    use_llm: bool = Field(default=True, description="Use LLM for extraction (vs regex only)")


class QuoteAnalysisResponse(BaseModel):
    """Response from quote analysis."""
    quote_id: str
    status: str = Field(..., description="Status: uploaded, analyzing, completed, failed")
    extracted_data: ExtractedQuoteData | None = None
    llm_provider: str | None = None
    processing_time_ms: int | None = None
    error_message: str | None = None

    # Persistence + listing fields (added in PR 2)
    intake_id: str | None = None
    filename: str | None = None
    file_size: int | None = None
    uploaded_at: str | None = None


class QuoteListResponse(BaseModel):
    """Response for listing quotes by intake."""
    quotes: list[QuoteAnalysisResponse]
    total: int
