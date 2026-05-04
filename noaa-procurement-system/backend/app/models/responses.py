"""Common response models."""
from typing import Optional, Any, Dict
from pydantic import BaseModel, Field


class SuccessResponse(BaseModel):
    """Generic success response."""
    success: bool = True
    message: str = "Operation completed successfully"
    data: Optional[Dict[str, Any]] = None


class ErrorResponse(BaseModel):
    """Generic error response."""
    success: bool = False
    error: str
    detail: Optional[str] = None
    code: Optional[str] = None


class HealthResponse(BaseModel):
    """Health check response."""
    status: str = Field(..., description="healthy, degraded, unhealthy")
    version: str
    environment: str
    checks: Dict[str, bool] = Field(default_factory=dict)
    llm_provider: str = Field(default="gemini", description="anthropic | gemini | ollama")
