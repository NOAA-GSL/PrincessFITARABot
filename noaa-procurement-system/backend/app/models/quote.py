"""Quote data models."""
from typing import Optional, List
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    """Individual line item from a quote."""
    description: str
    quantity: int = 1
    unit_price: float
    total: float
    part_number: Optional[str] = None


class ExtractedQuoteData(BaseModel):
    """Data extracted from a vendor quote."""
    quote_number: Optional[str] = None
    vendor_name: Optional[str] = None
    product_name: Optional[str] = None
    product_description: Optional[str] = None
    quote_date: Optional[str] = None
    valid_until: Optional[str] = None
    total_amount: Optional[float] = None
    currency: str = "USD"
    line_items: List[LineItem] = Field(default_factory=list)
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    terms_and_conditions: Optional[str] = None
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    raw_text: Optional[str] = None


class QuoteUploadResponse(BaseModel):
    """Response after uploading a quote file."""
    id: str = Field(..., description="Quote ID for reference")
    filename: str
    file_size: int
    mime_type: str
    upload_path: str
    status: str = Field(default="uploaded", description="Status: uploaded, analyzing, analyzed, error")


class QuoteAnalysisRequest(BaseModel):
    """Request to analyze a quote."""
    quote_id: str
    use_llm: bool = Field(default=True, description="Use LLM for extraction (vs regex only)")


class QuoteAnalysisResponse(BaseModel):
    """Response from quote analysis."""
    quote_id: str
    status: str = Field(..., description="Status: uploaded, analyzing, completed, failed")
    extracted_data: Optional[ExtractedQuoteData] = None
    llm_provider: Optional[str] = None
    processing_time_ms: Optional[int] = None
    error_message: Optional[str] = None

    # Persistence + listing fields (added in PR 2)
    intake_id: Optional[str] = None
    filename: Optional[str] = None
    file_size: Optional[int] = None
    uploaded_at: Optional[str] = None


class QuoteListResponse(BaseModel):
    """Response for listing quotes by intake."""
    quotes: List[QuoteAnalysisResponse]
    total: int
